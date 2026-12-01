"""Move a complete, identified cache generation and purge only its recorded objects."""
import ctypes as ct
import json
import os
from pathlib import Path
import struct
import zlib

from cleanup import BAD_ATTR, SKIP_ATTR, check, identity, kernel, metadata_handle, plain_stream, rename_object
from cleanup_group_sources import INDEX_HEADERS, SIMPLE_MAGIC
from ctypes import wintypes as wt

kernel.ReadFile.argtypes=[wt.HANDLE,ct.c_void_p,wt.DWORD,ct.POINTER(wt.DWORD),ct.c_void_p]
kernel.SetFilePointerEx.argtypes=[wt.HANDLE,ct.c_longlong,ct.POINTER(ct.c_longlong),wt.DWORD]


def read_bytes(handle,count):
    buffer=ct.create_string_buffer(count)
    read=wt.DWORD()
    check(kernel.ReadFile(handle,buffer,count,ct.byref(read),None))
    return buffer.raw[:read.value]


def compiled_file_matches(handle,name,size):
    """Check the local Chromium Simple format through the already verified file handle."""
    header=read_bytes(handle,24)
    if len(header)!=24:
        return False
    if name=="the-real-index":
        payload_size,checksum=struct.unpack_from("<II",header)
        if (payload_size!=size-8 or header[8:16]!=bytes.fromhex("6f79207265746e65")
                or struct.unpack_from("<I",header,16)[0]!=9):
            return False
        actual=zlib.crc32(header[8:])
        remaining=size-len(header)
        while remaining:
            chunk=read_bytes(handle,min(remaining,65536))
            if not chunk:return False
            actual=zlib.crc32(chunk,actual)
            remaining-=len(chunk)
        return actual==checksum
    if not header.startswith(SIMPLE_MAGIC):
        return False
    version,key_size=struct.unpack_from("<II",header,8)
    if name=="index":
        return size==24 and version==9
    if version!=5 or not name.endswith(("_0","_1")) or not 0<key_size<=size-48:
        return False
    check(kernel.SetFilePointerEx(handle,size-24,None,0))
    return read_bytes(handle,8)==bytes.fromhex("d8410d97456ffaf4")


def check_path(path):
    if not path.is_absolute() or ".." in path.parts or len(path.parts)<3:
        raise ValueError("缓存位置无法核实")
    if any(parent.lstat().st_file_attributes & BAD_ATTR for parent in reversed(path.parents)):
        raise ValueError("缓存路径经过链接或脱机目录")


def guard(root, source, ctx):
    if not source:
        raise ValueError("原缓存来源无法核实")
    mapping,kept,history,running=ctx
    processes={exe.casefold() for exe in (source.get("executable"),*source.get("executables",())) if exe}
    if not processes or running is None:
        raise ValueError("未能核实所属程序状态")
    if not processes.isdisjoint(running):
        raise ValueError("所属程序正在运行，请退出后再扫描")
    for paths in (mapping,kept,history):
        if any(root.is_relative_to(p) or p.is_relative_to(root) for p in paths):
            raise ValueError("目录或其中的文件已固定、关联项目、设为保留或有主动打开记录")


def validate_manifest(actual,expected,partial=False):
    for category in ("dirs","files"):
        found,wanted=actual[category],expected[category]
        if (not partial and len(found)!=len(wanted)) or any(wanted.get(path)!=value for path,value in found.items()):
            raise ValueError("缓存组有新增、缺失或已更改的成员")


def snapshot(location, original, member, root_handle, expected=None, layout=None, partial=False):
    """Enumerate actual entries and compare absolute handle paths. Never follow links."""
    dirs={}
    files={}
    pending=[(location,"")]
    seen=set()
    verified_marker=layout is None
    while pending:
        folder,relative=pending.pop()
        if not relative:
            plain_stream(root_handle,True)
            dirs[""]=identity(root_handle,directory=True)[0][0]
        with os.scandir(folder) as entries:
            for entry in entries:
                path=Path(entry.path)
                rel=str(path.relative_to(location))
                s=entry.stat(follow_symlinks=False)
                if s.st_file_attributes & SKIP_ATTR:
                    raise ValueError("含有链接、脱机或受保护属性的成员")
                directory=entry.is_dir(follow_symlinks=False)
                if expected is not None:
                    if rel not in expected["dirs" if directory else "files"]:
                        raise ValueError("隔离区中出现了未记录的成员")
                elif not member(original,original/rel,directory):
                    raise ValueError("目录包含未识别的内容，已保护整组")
                is_marker=layout and Path(rel)==Path(layout.marker)
                compiled=layout and layout.format=="compiled" and not directory
                with metadata_handle(path,exclusive=True,directory=directory,add_member=1 if is_marker or compiled else 0) as handle:
                    signature,allocated=identity(handle,directory=directory)
                    plain_stream(handle,directory)
                    if compiled:
                        if not compiled_file_matches(handle,path.name.casefold(),signature[2]):
                            raise ValueError("编译缓存包含格式无法确认的文件，已保护整组")
                    elif is_marker and not read_bytes(handle,8).startswith(INDEX_HEADERS[layout.format]):
                        raise ValueError("无法识别缓存索引格式，已保护整组")
                    if is_marker:verified_marker=True
                if signature[0] in seen:
                    raise ValueError("多个缓存成员指向同一对象")
                seen.add(signature[0])
                if directory:
                    dirs[rel]=signature[0]
                    pending.append((path,rel))
                else:
                    files[rel]=[*signature,allocated]
    if not verified_marker and not partial:
        raise ValueError("缺少配套索引，已保护整组")
    return {"dirs":dirs,"files":files}


def bytes_used(tree):
    return sum(info[3] for info in tree["files"].values())


class CacheGroups:
    def __init__(self, engine):
        self.engine=engine

    def inspect(self,root,source,ctx):
        row={"path":str(root),"name":root.name,"group":True,"kind":"protect","size":0,"opens":0,
             "last":None,"accessed":None,"kept":root in ctx[1],"projects":ctx[0].get(root,[]),
             "scope":source["scope"],"owner":source["owner"],"impact":source["impact"]}
        try:
            guard(root,source,ctx)
            check_path(root)
            rules=self.engine.sources()
            with metadata_handle(root,exclusive=True,directory=True) as handle:
                tree=snapshot(root,root,rules.group_member,handle,layout=rules.groups.cache_layout(root))
            if not tree["files"]:
                row.update(kind="empty",members=0)
                return row,None
            allocated=bytes_used(tree)
            row.update(size=sum(v[2] for v in tree["files"].values()),allocated=allocated,members=len(tree["files"]))
            if root.drive.casefold()!=self.engine.vault.drive.casefold():
                try:
                    self.engine.check_sibling(root,directory=True)
                except (ValueError,OSError):
                    row.update(kind="review",reason="此位置无法建立同卷隔离项。")
                    return row,None
            tree.update(version=1,state="ready",owner=source["owner"])
            row.update(kind="cache",reason="完整缓存组可重新生成。"+source["impact"])
            return row,tree
        except (ValueError,OSError) as error:
            winerror=getattr(error,"winerror",None)
            if isinstance(error,OSError) and winerror not in (2,3,32,33):
                self.engine.sources().coverage.location(source["scope"],source["owner"],root,
                    "核验整组文件的身份与权限").issue(root,error)
            row["reason"]={5:"Windows 拒绝了核验或移动缓存所需的权限",32:"缓存正在被使用，已保护整组",
                           33:"缓存文件被锁定，已保护整组"}.get(winerror,str(error))
            return row,None

    def move(self,key,root,expected):
        source=self.engine.sources().group_source(root)
        guard(root,source,self.engine.context())
        check_path(root)
        rules=self.engine.sources()
        with metadata_handle(root,exclusive=True,directory=True) as handle:
            current=snapshot(root,root,rules.group_member,handle,layout=rules.groups.cache_layout(root))
            validate_manifest(current,expected)
            allocated=bytes_used(current)
            guard(root,source,self.engine.context())
            target=self.engine.recorded_rename(key,root,handle,expected,allocated)
            # Windows refuses a directory rename while any descendant is open.
            # Recheck after the atomic rename to detect files created during enumeration.
            try:
                after=snapshot(target,root,None,handle,expected,layout=rules.groups.cache_layout(root))
                validate_manifest(after,expected)
            except (ValueError,OSError):
                try:
                    rename_object(handle,root)  # no replacement if the app recreated its cache
                    self.engine.forget_at_origin(key,root,handle)
                except OSError as error:
                    raise ValueError("缓存发生变化，原路径已被占用，已保留在隔离区") from error
                raise
        return allocated

    def finish(self,db,key,root,location,expected,action):
        if expected.get("version")!=1 or len(key)!=32 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("隔离记录无法核实")
        check_path(location)
        with metadata_handle(location,exclusive=True,directory=True) as root_handle:
            partial=action=="purge" and expected["state"]=="purging"
            layout=self.engine.sources().groups.cache_layout(root) if action=="purge" else None
            compiled=layout is not None and layout.format=="compiled"
            actual=snapshot(location,root,None,root_handle,expected,layout=layout if compiled else None,partial=partial)
            validate_manifest(actual,expected,partial)
            allocated=bytes_used(actual)
            if action=="restore":
                check_path(root)
                rename_object(root_handle,root)
                return allocated
            guard(root,self.engine.sources().group_source(root),self.engine.context())
            # Commit a durable intent before unlinking. On interruption only missing
            # recorded members are tolerated; replacements and additions still block.
            expected["state"]="purging"
            db.execute("UPDATE vault SET sig=?,size=? WHERE id=?",(json.dumps(expected),allocated,key))
            db.commit()
            remaining=allocated
            try:
                for relative,record in actual["files"].items():
                    path=location/relative
                    with metadata_handle(path,exclusive=True,add_member=1 if compiled else 0) as handle:
                        sig,amount=identity(handle)
                        plain_stream(handle,False)
                        if [*sig,amount]!=record:
                            raise ValueError("待清除的缓存成员已变化")
                        if compiled and not compiled_file_matches(handle,path.name.casefold(),sig[2]):
                            raise ValueError("待清除的文件格式已变化")
                        self._dispose(handle)
                    remaining-=amount
                for relative in sorted((p for p in actual["dirs"] if p),key=lambda name:len(Path(name).parts),reverse=True):
                    with metadata_handle(location/relative,exclusive=True,directory=True) as handle:
                        if identity(handle,directory=True)[0][0]!=actual["dirs"][relative]:
                            raise ValueError("待清除的缓存子目录已变化")
                        plain_stream(handle,True)
                        self._dispose(handle)  # Win32 refuses to delete nonempty directories
                plain_stream(root_handle,True)
                self._dispose(root_handle)
            except (OSError,ValueError) as error:
                db.execute("UPDATE vault SET size=? WHERE id=?",(remaining,key))
                db.commit()
                partial=ValueError("清除中断，隔离区保留了尚未处理的内容。"+str(error))
                partial.released=allocated-remaining
                raise partial from error
            return allocated

    @staticmethod
    def _dispose(handle):
        flag=ct.c_ubyte(1)
        check(kernel.SetFileInformationByHandle(handle,4,ct.byref(flag),1))
