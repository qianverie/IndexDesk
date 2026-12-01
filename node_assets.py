"""Read declared local media paths from a Node application's entry module and its local imports."""
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
import json
import ntpath
import os

from tree_sitter import Parser, Query, QueryCursor

from media_preview import can_read, media_kind
from work_titles import display_titles
from source_projects import SOURCE_NOISE, marker_text
from web_assets import MEDIA_FIELDS, SCRIPT_LANGUAGE, WEB_NOISE


NOISE = SOURCE_NOISE | WEB_NOISE | {"vendor","vendors","tests","test","__tests__","verification","backups","backup","reference","dist","thirdparty","fixtures"}
FIELDS = MEDIA_FIELDS | {"icon","video","audio","sound","texture","background"}
FUNCTIONS = {"function_declaration","function_expression","arrow_function","method_definition","generator_function_declaration","generator_function"}
SCOPES = FUNCTIONS | {"program","statement_block","catch_clause","for_statement","for_in_statement","switch_body","class_body"}
BUILTIN = object()
UNKNOWN = object()
QUERY = Query(SCRIPT_LANGUAGE, """
    (variable_declarator) @variable
    [(function_declaration) (function_expression) (arrow_function) (method_definition)
     (generator_function_declaration) (generator_function)] @function
    (catch_clause) @catch
    (import_statement) @import
    (call_expression) @call
    (new_expression) @new
    (assignment_expression) @assignment
""")


def field(node, name):
    return node.child_by_field_name(name)


def text(node):
    return node.text.decode("utf8") if node is not None else ""


def string(node):
    if node is None or node.type!="string" or any(c.type not in {"string_fragment","escape_sequence"} for c in node.named_children):
        return None
    parts=[]
    for child in node.named_children:
        s=text(child)
        if child.type=="escape_sequence":
            if s not in ("\\\\","\\'","\\\"","\\/"):return None
            s=s[1:]
        parts.append(s)
    return "".join(parts)


def scopes(node):
    while node is not None:
        if node.type in SCOPES:yield node
        node=node.parent


def names(pattern):
    if pattern is None:return
    if pattern.type=="identifier":
        yield text(pattern),None
    elif pattern.type=="object_pattern":
        for p in pattern.named_children:
            if p.type=="shorthand_property_identifier_pattern":yield text(p),text(p)
            elif p.type=="pair_pattern" and field(p,"value").type=="identifier":
                yield text(field(p,"value")),text(field(p,"key"))


def declared_names(pattern):
    """Shadow outer bindings even when the local pattern cannot be evaluated."""
    if pattern is None:return
    if pattern.type in {"identifier","shorthand_property_identifier_pattern"}:
        yield text(pattern)
    elif pattern.type in {"assignment_pattern","object_assignment_pattern"}:
        yield from declared_names(field(pattern,"left"))
    elif pattern.type=="pair_pattern":
        yield from declared_names(field(pattern,"value"))
    elif pattern.type in {"array_pattern","object_pattern","rest_pattern"}:
        for child in pattern.named_children:yield from declared_names(child)


@dataclass(frozen=True)
class Import:
    spec: str
    member: str = ""


class Module:
    def __init__(self, path, data, esm):
        self.path=path
        self.esm=esm
        self.budget=200_000
        self.tree=Parser(SCRIPT_LANGUAGE).parse(data)
        if self.tree.root_node.has_error:raise ValueError("incomplete module")
        captures=QueryCursor(QUERY).captures(self.tree.root_node)
        self.calls=captures.get("call",[])
        self.urls=captures.get("new",[])
        self.bindings={}
        self.functions={}
        self.local_functions={}
        self.exports={}
        root=self.tree.root_node
        for decl in captures.get("variable",[]):
            owner=next(scopes(decl))
            if decl.parent.type=="variable_declaration":
                owner=next(s for s in scopes(decl) if s.type in FUNCTIONS or s.type=="program")
            value=field(decl,"value") if decl.parent.children[0].type=="const" else None
            pattern=field(decl,"name")
            supported=dict(names(pattern))
            for name in declared_names(pattern):self.bind(owner,name,value if name in supported else None,supported.get(name))
            if value and value.type in FUNCTIONS and pattern.type=="identifier":
                self.local_functions[owner.id,text(pattern)]=value
                if owner==root:self.functions[text(pattern)]=value
        for fn in captures.get("function",[]):
            name=text(field(fn,"name"))
            if name and fn.type=="function_declaration":
                owner=next(scopes(fn.parent))
                self.bind(owner,name,None)
                self.local_functions[owner.id,name]=fn
                if owner==root:self.functions[name]=fn
            for param in self.params(fn):
                for var in declared_names(param):self.bind(fn,var,None)
        for catch in captures.get("catch",[]):
            for name in declared_names(field(catch,"parameter")):self.bind(catch,name,None)
        export_assignments=[expr for expr in captures.get("assignment",[]) if text(field(expr,"left"))=="module.exports"]
        for expr in export_assignments if len(export_assignments)==1 else ():
            left,right=field(expr,"left"),field(expr,"right")
            if expr.parent.parent!=root or text(left)!="module.exports" or right.type!="object":continue
            for entry in right.named_children:
                if entry.type=="shorthand_property_identifier":self.exports[text(entry)]=text(entry)
                elif entry.type=="pair" and field(entry,"value").type=="identifier":
                    self.exports[text(field(entry,"key"))]=text(field(entry,"value"))
        self.imports=[]
        for decl in captures.get("import",[]):
            spec=string(field(decl,"source"))
            if spec is None:continue
            self.imports.append(spec)
            for clause in decl.named_children:
                if clause.type!="import_clause":continue
                for entry in clause.named_children:
                    if entry.type=="identifier":self.bind(root,text(entry),Import(spec))
                    elif entry.type=="namespace_import":self.bind(root,text(entry.named_children[-1]),Import(spec))
                    elif entry.type=="named_imports":
                        for part in entry.named_children:
                            if part.type=="import_specifier":
                                original=text(field(part,"name"))
                                self.bind(root,text(field(part,"alias")) or original,Import(spec,original))
        self.operations=defaultdict(list)
        function_ids={fn.id for fn in self.local_functions.values()}
        for op in (*self.calls,*self.urls):
            owner=next((s.id for s in scopes(op) if s.id in function_ids or s.type in {"method_definition","function_declaration"}),None)
            self.operations[owner].append(op)

    def callback(self,node):
        if node is None or node.type!="identifier":return None
        name=text(node)
        for owner in scopes(node):
            binding=owner.id,name
            if binding in self.bindings:return self.local_functions.get(binding)
        return None

    def bind(self, owner, name, value, prop=None):
        key=(owner.id,name)
        self.bindings[key]=(value,prop) if key not in self.bindings else (None,None)

    @staticmethod
    def params(fn):
        group=field(fn,"parameters")
        single=field(fn,"parameter")
        return group.named_children if group else [single] if single else []

    def identifier(self,node,ctx,depth):
        name=text(node)
        for scope in scopes(node):
            key=scope.id,name
            if key in ctx:return ctx[key]
            if key not in self.bindings:continue
            value,prop=self.bindings[key]
            if isinstance(value,Import):return value
            if value is None or value.start_byte>=node.start_byte and scope.type!="program":return UNKNOWN
            resolved=self.value(value,ctx,depth+1)
            if not prop:return resolved
            if isinstance(resolved,Import):return Import(resolved.spec,prop)
            if isinstance(resolved,dict):return resolved.get(prop,UNKNOWN)
            return UNKNOWN
        if name=="__dirname" and not self.esm:return self.path.parent
        if name=="require" and not self.esm:return BUILTIN
        return UNKNOWN

    def value(self,node,ctx,depth=0):
        if node is None or depth>16 or node.has_error or self.budget<=0:return UNKNOWN
        self.budget-=1
        val=lambda n:self.value(n,ctx,depth+1)
        typ=node.type
        if typ=="identifier":return self.identifier(node,ctx,depth)
        if typ=="string":return string(node)
        if typ=="parenthesized_expression" and node.named_child_count==1:return val(node.named_children[0])
        if typ=="member_expression":
            if self.esm and text(field(node,"object"))=="import.meta" and text(field(node,"property"))=="dirname":return self.path.parent
            obj,prop=val(field(node,"object")),text(field(node,"property"))
            if isinstance(obj,dict):return obj.get(prop,UNKNOWN)
            if isinstance(obj,Import) and (not obj.member or obj.spec in {"node:path","path"} and obj.member=="win32"):return Import(obj.spec,prop)
        if typ=="binary_expression" and text(field(node,"operator"))=="+":
            a,b=val(field(node,"left")),val(field(node,"right"))
            if isinstance(b,str) and isinstance(a,(str,Path)) and len(str(a))+len(b)<4096:
                return Path(str(a)+b) if isinstance(a,Path) else a+b
        if typ=="object" and node.named_child_count<=128:
            obj={}
            for pair in node.named_children:
                if pair.type=="spread_element":
                    spread=val(pair.named_children[0]) if pair.named_child_count else UNKNOWN
                    if not isinstance(spread,dict) or UNKNOWN in spread:
                        obj.clear()
                        obj[UNKNOWN]=True
                    if isinstance(spread,dict):obj.update(spread)
                elif pair.type=="pair":
                    k=field(pair,"key")
                    if k.type in {"property_identifier","string"}:obj[string(k) or text(k)]=val(field(pair,"value"))
                    else:
                        obj.clear()
                        obj[UNKNOWN]=True
                elif pair.type=="shorthand_property_identifier":
                    obj[text(pair)]=self.identifier(pair,ctx,depth)
            return obj
        if typ=="array" and node.named_child_count<=512:return [val(c) for c in node.named_children]
        if typ=="call_expression":
            fun=val(field(node,"function"))
            args=field(node,"arguments").named_children
            if fun is BUILTIN and len(args)==1:
                spec=string(args[0])
                if spec:return Import(spec)
            if isinstance(fun,Import) and fun.spec in {"path","node:path"} and fun.member in {"join","resolve"} and args:
                base=val(args[0]);parts=[val(a) for a in args[1:]]
                if isinstance(base,Path) and all(isinstance(p,str) and not ntpath.splitdrive(p)[0] and not ntpath.isabs(p) and "\x00" not in p for p in parts):
                    return Path(ntpath.normpath(ntpath.join(str(base),*parts)))
        if typ=="new_expression" and self.esm and text(field(node,"constructor"))=="URL" and all((scope.id,"URL") not in self.bindings for scope in scopes(node)):
            args=field(node,"arguments")
            if args and len(args.named_children)==2:
                rel,base=args.named_children
                spec=string(rel)
                if spec and spec.startswith(("./","../")) and not any(c in spec for c in ("?","#","%","\x00")) and text(base)=="import.meta.url":
                    return Path(ntpath.normpath(self.path.parent/spec))
        return UNKNOWN


def project_media(root, manifest, eligible, nested_roots, previous, titles=None):
    root=Path(root)
    if root.is_symlink() or os.path.isjunction(root):return
    def inside(path, declared_media=False):
        try:parts=path.relative_to(root).parts
        except ValueError:return False
        # Compiled entries or an application's own helpers may live in these
        # top-level folders. Only inspect individually imported modules there.
        allowed_prefix=(parts and (parts[0].lower()=="build" if declared_media else parts[0].lower() in {"runtime","dist","build"}))
        check_parts=parts[1:] if allowed_prefix else parts
        if any(part.startswith(".") or part.lower() in NOISE or ":" in part for part in check_parts):return False
        if not eligible(str(path),""):
            # Some applications keep their authored window/tray icons in the root build folder.
            # Opt in only the specific declared media path. Keep every other exclusion.
            if not allowed_prefix or not eligible(str(root.joinpath(*check_parts)),""):return False
        cursor=root
        for part in parts:
            cursor=cursor/part
            if ntpath.normcase(cursor) in nested_roots or cursor.is_symlink() or os.path.isjunction(cursor):return False
        return True
    def module_file(base,spec):
        if not isinstance(spec,str) or len(spec)>500 or ntpath.isabs(spec) or ntpath.splitdrive(spec)[0] or "\x00" in spec:return None
        p=Path(ntpath.normpath(base/spec))
        options=[p] if p.suffix else [p.with_suffix(".js"),p.with_suffix(".cjs"),p/"index.js"]
        return next((f for f in options if f.suffix.lower() in {".js",".cjs",".mjs"} and inside(f) and f.is_file() and can_read(str(f))),None)
    try:
        package=json.loads(marker_text(str(manifest)))
        first=module_file(root,package.get("main","index.js"))
    except (AttributeError,ValueError,OSError,RecursionError):return
    if first is None:return
    modules={}
    remaining=6*1024*1024
    def load(p):
        nonlocal remaining
        if p in modules:return modules[p]
        if len(modules)>=96:return None
        modules[p]=None
        try:
            size=p.stat().st_size
            if size>min(remaining,768*1024):return None
            with p.open("rb") as stream:
                before=os.fstat(stream.fileno())
                data=stream.read(size+1)
                after=os.fstat(stream.fileno())
            if len(data)!=size or (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):return None
            data.decode("utf8")
            remaining-=size
            esm=p.suffix.lower()==".mjs" or p.suffix.lower()==".js" and package.get("type")=="module"
            modules[p]=Module(p,data,esm)
        except (OSError,ValueError,RecursionError):pass
        return modules[p]
    todo=deque([(first,None,{})])
    visited=set()
    found=set()
    def record(path,source,label,names=()):
        if not isinstance(path,Path) or not media_kind(str(path)):return
        k=(str(path),str(source))
        if not inside(path,declared_media=True):return
        present=path.is_file()
        if present and titles is not None:
            titles.update((ntpath.normcase(path),str(source),name) for name in names)
        if k not in found and (present or (ntpath.normcase(source),ntpath.normcase(path)) in previous):
            found.add(k)
            return str(path),label,str(source),int(present)
    while todo and len(visited)<320:
        source,fn,ctx=todo.popleft()
        job=source,fn.id if fn else None,tuple(sorted(ctx.items()))
        if job in visited:continue
        visited.add(job)
        module=load(source)
        if module is None:continue
        def local(spec):
            return module_file(source.parent,spec) if spec.startswith(("./","../")) else None
        if fn is None:
            for spec in module.imports:
                child=local(spec)
                if child:todo.append((child,None,{}))
        for call in module.operations[fn.id if fn else None]:
            if call.type=="new_expression":
                result=record(module.value(call,ctx),source,"程序源码声明的媒体路径")
                if result:yield result
                continue
            function=field(call,"function")
            args=field(call,"arguments").named_children
            target=module.value(function,ctx)
            for use in (function,*args):
                handler=module.callback(use)
                if handler:todo.append((source,handler,ctx))
            if target is BUILTIN and len(args)==1:
                name=string(args[0])
                child=local(name) if name else None
                if child:todo.append((child,None,{}))
            elif isinstance(target,Import):
                if target.spec in {"path","node:path"}:
                    result=record(module.value(call,ctx),source,"程序源码声明的媒体路径")
                    if result:yield result
                elif target.member:
                    child=local(target.spec)
                    imported=load(child) if child else None
                    callee=imported.functions.get(imported.exports.get(target.member)) if imported else None
                    if callee:
                        bound={}
                        if imported.params(callee) and args and args[0].type=="object":
                            props=module.value(args[0],ctx)
                            bound={(callee.id,k):props[prop] for k,prop in names(imported.params(callee)[0])
                                   if isinstance(props,dict) and isinstance(props.get(prop),Path)}
                        todo.append((child,callee,bound))
            if function.type!="member_expression" or text(field(function,"property"))!="map" or len(args)!=1:continue
            callback=args[0]
            if callback.type not in {"arrow_function","function_expression"}:continue
            params=module.params(callback)
            if not params or params[0].type!="identifier":continue
            rows=module.value(field(function,"object"),ctx)
            if not isinstance(rows,list):continue
            body=field(callback,"body")
            returned=next((s.named_children[0] for s in body.named_children if s.type=="return_statement" and s.named_child_count),None) if body.type=="statement_block" else body
            if returned and returned.type=="parenthesized_expression":returned=returned.named_children[0]
            if not returned or returned.type!="object":continue
            for row in rows:
                rowctx={**ctx,(callback.id,text(params[0])):row}
                values=module.value(returned,rowctx)
                if isinstance(values,dict):
                    for k in FIELDS & values.keys():
                        result=record(values[k],source,"程序作品清单声明的媒体路径",display_titles(values))
                        if result:yield result
