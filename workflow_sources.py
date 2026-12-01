"""Connect a ComfyUI image to a user-saved workflow using the graph embedded at export."""
from collections import Counter, defaultdict
import hashlib
import json
import ntpath
import os
from pathlib import Path
import re
import uuid

from manifest_projects import plain_local
from workflow_artwork import LIMIT, prompt_graph, saved_branch

KIND = "制作工作流"
PREFIX = "workflow|"
CHOICE = "已确认的制作来源"
INPUT = "工作流的保存分支使用这份输入素材"


def digest(value):
    data=json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def graph_record(doc):
    if not isinstance(doc,dict) or not isinstance(doc.get("nodes"),list) or not isinstance(doc.get("links"),list):
        return None
    nodes={}
    incoming=defaultdict(list)
    connections=[]
    if not 0<len(doc["nodes"])<=4096 or len(doc["links"])>16384:
        return None
    for node in doc["nodes"]:
        if not isinstance(node,dict) or type(node.get("id")) not in (str,int) or not isinstance(node.get("type"),str):
            return None
        key=str(node["id"])
        if not key or key in nodes:return None
        nodes[key]=node
    for link in doc["links"]:
        if isinstance(link,dict):
            link=[link.get(k) for k in ("id","origin_id","origin_slot","target_id","target_slot","type")]
        if not isinstance(link,list) or len(link)<6:return None
        _,source,out,target,slot,typ=link[:6]
        source,target=str(source),str(target)
        if source not in nodes or target not in nodes or type(out)!=int or type(slot)!=int or min(out,slot)<0:return None
        incoming[target].append(source)
        connections.append((source,out,target,slot,digest(typ)))
    if not connections:return None
    settings=[(key,node["type"],node.get("mode",0),node.get("widgets_values"),node.get("properties"))
              for key,node in sorted(nodes.items())]
    signature=digest([settings,sorted(connections),doc.get("definitions")])
    identity=None
    try:
        uid=uuid.UUID(str(doc.get("id","")))
        if uid.int:identity=str(uid)
    except ValueError:pass
    todo=[k for k,n in nodes.items() if n["type"] in ("SaveImage","SaveAnimatedWEBP","SaveAnimatedPNG","SaveAudio")]
    seen=set()
    inputs=set()
    while todo:
        key=todo.pop()
        if key in seen:continue
        seen.add(key)
        node=nodes[key]
        if node.get("mode",0)!=0:continue
        values=node.get("widgets_values")
        if node["type"] in ("LoadImage","LoadImageMask") and isinstance(values,list) and values and isinstance(values[0],str):
            inputs.add(values[0])
        todo.extend(incoming[key])
    return {"id":identity,"settings":signature,"inputs":sorted(inputs)}


def matches_execution(doc,prompt,relative):
    nodes={str(node["id"]):node for node in doc["nodes"]}
    edges=set()
    for link in doc["links"]:
        if isinstance(link,dict):
            edges.add((str(link["origin_id"]),link["origin_slot"],str(link["target_id"]),link["target_slot"]))
        else:
            edges.add((str(link[1]),link[2],str(link[3]),link[4]))
    def verify_edge(source,out,target,field):
        for key in (source,target):
            if key not in nodes or nodes[key]["type"]!=prompt[key].get("class_type"):
                return False
        ports=nodes[target].get("inputs")
        if not isinstance(ports,list):return False
        return any(isinstance(port,dict) and port.get("name")==field and (source,out,target,slot) in edges
                   for slot,port in enumerate(ports))
    return bool(saved_branch(prompt,relative,verify_edge))


def cached(path, kind, cache, updates, relative=None):
    path=Path(path)
    if not plain_local(path):return None
    key="provenance-"+kind+"|"+ntpath.normcase(path)
    def stamp():
        st=path.stat()
        return f"graph-2:{st.st_size}:{st.st_mtime_ns}:{st.st_ctime_ns}"
    try:
        before=stamp()
        if key in updates and updates[key][0]==before:return updates[key][1]
        if key in cache and cache[key]["signature"]==before:
            record=json.loads(cache[key]["refs"])
        elif kind=="document":
            with path.open("rb") as stream:raw=stream.read(LIMIT+1)
            record=graph_record(json.loads(raw)) if len(raw)<=LIMIT else None
        else:
            graph=prompt_graph(str(path),b"workflow")
            record=graph_record(graph) if graph else None
            if record:
                prompt=prompt_graph(str(path))
                if saved_branch(prompt,relative or path.name):
                    record["runMatched"]=matches_execution(graph,prompt,relative or path.name)
                else:
                    record=None
        if before!=stamp():return None
        updates[key]=before,record
        return record
    except (OSError,ValueError,TypeError,RecursionError):
        return None


def within(raw,folder,extension):
    prefix=str(folder)+ntpath.sep
    return raw.execute("""SELECT path,area,modified FROM files WHERE path COLLATE NOCASE>=?
        AND path COLLATE NOCASE<? AND extension=?""",(prefix,prefix[:-1]+"]",extension))


def input_path(root,value):
    match=re.fullmatch(r"(.+?)(?:\s+\[(input|output|temp)\])?",value.strip(),re.I)
    if not match:return None
    name,scope=match.groups()
    folder=root/(scope or "input").lower()
    name=ntpath.normpath(name)
    if (folder.name=="temp" or ntpath.isabs(name) or ntpath.splitdrive(name)[0] or ":" in name or "\0" in name
            or name==".." or name.startswith(".."+ntpath.sep)
            or Path(name).suffix.lower() not in (".png",".jpg",".jpeg",".webp",".gif",".tif",".tiff",".bmp",".avif")):
        return None
    path=folder/name
    # A declared missing input is useful; a junction outside the input directory is not.
    try:
        if path.resolve()!=path.absolute():return None
    except (OSError,RuntimeError):return None
    return path


def saved_documents(raw,root,eligible,cache,updates):
    docs={}
    folder=root/"user"
    for name,area,modified in within(raw,folder,"json"):
        p=Path(name)
        parts=p.relative_to(folder).parts
        if len(parts)<3 or parts[1].lower()!="workflows" or not eligible(name,area):continue
        record=cached(p,"document",cache,updates)
        if record:
            docs[PREFIX+ntpath.normcase(p)] = (p,record,modified)
    return docs


def origin_rows(path,image,docs):
    if not image:return []
    ids={pid for pid,(_,rec,_) in docs.items() if image["id"] and rec["id"]==image["id"]}
    same={pid for pid,(_,rec,_) in docs.items() if rec["settings"]==image["settings"]}
    candidates=ids|same
    if not candidates:return []
    occurrences=Counter(docs[pid][0].stem.casefold() for pid in candidates)
    def titles(group):
        names=[docs[pid][0] for pid in sorted(group)[:4]]
        label="、".join(str(name) if occurrences[name.stem.casefold()]>1 else name.stem for name in names)
        return label if len(group)<=4 else f"{label}等 {len(group)} 份"
    definite=len(candidates)==1 and ids==same and image["runMatched"]
    if definite:
        message="图片内的工作流标识、节点连接与生成设置均匹配这份已保存的工作流"
    elif ids and same and ids!=same:
        message=f"制作来源待核对。工作流标识匹配「{titles(ids)}」，节点连接与生成设置匹配「{titles(same)}」"
    elif len(candidates)>1:
        message=f"多份工作流有相同线索，可核对「{titles(candidates)}」；暂时无法唯一确定制作来源"
    elif ids==same:
        message="工作流标识和设置快照一致，但执行记录中的出图分支未能核实，制作来源待确认"
    elif same:
        message="节点连接与生成设置一致，工作流标识未吻合，需要确认制作来源"
    else:
        message="工作流标识一致，节点连接或生成设置已有变化，需要确认制作来源"
    proof=digest([image["id"],image["settings"],image["runMatched"],sorted((k,docs[k][1]["id"],docs[k][1]["settings"]) for k in candidates)])
    return [(pid,ntpath.normcase(path),str(path),"reference" if definite else "suggested",message,str(docs[pid][0]),proof)
            for pid in sorted(candidates)]


def discover_workflows(raw,eligible,cache,updates):
    projects,members,origins=[],[],[]
    for marker, in raw.execute("SELECT path FROM files WHERE name='folder_paths.py' COLLATE NOCASE"):
        root=Path(marker).parent
        if not plain_local(Path(marker)) or not (root/"comfy").is_dir():continue
        docs=saved_documents(raw,root,eligible,cache,updates)
        for pid,(p,rec,modified) in docs.items():
            projects.append((pid,p.stem,KIND,str(p),modified))
            members.append((pid,ntpath.normcase(p),str(p),"anchor","用户保存的 ComfyUI 工作流",str(p),1))
            for value in rec["inputs"]:
                source=input_path(root,value)
                if source and eligible(str(source),""):
                    members.append((pid,ntpath.normcase(source),str(source),"reference",INPUT,str(p),int(plain_local(source))))
        if not docs:continue
        for image,area,_ in within(raw,root/"output","png"):
            if eligible(image,area):
                relative=ntpath.relpath(image,root/"output")
                origins.extend(origin_rows(image,cached(image,"image",cache,updates,relative),docs))
    return projects,members,origins


def current_claim(raw,eligible,pid,path,document,proof):
    p=Path(document)
    folder=next((v for v in p.parents if v.name.lower()=="workflows" and v.parent.parent.name.lower()=="user"),None)
    if not folder:return False
    root=folder.parent.parent.parent
    if not plain_local(root/"folder_paths.py") or not Path(path).is_relative_to(root/"output"):return False
    docs=saved_documents(raw,root,eligible,{}, {})
    relative=ntpath.relpath(path,root/"output")
    return any(row[0]==pid and row[-1]==proof for row in origin_rows(path,cached(path,"image",{},{},relative),docs))
