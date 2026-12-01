"""Recognize Cubism exports and checksum-verified local deliveries."""
import json
import ntpath
from pathlib import Path
import re
import stat

from media_preview import can_read

MODEL_SUFFIX = ".model3.json"
MODEL_FILES = {
    "Moc": ("Cubism 运行模型", ".moc3"),
    "Physics": ("模型物理参数", ".physics3.json"),
    "Pose": ("模型姿势参数", ".pose3.json"),
    "DisplayInfo": ("模型参数说明", ".cdi3.json"),
    "UserData": ("模型用户数据", ".userdata3.json"),
}
MODEL_SUPPORT = {label for label,_ in MODEL_FILES.values()} | {"模型动作数据","模型表情数据"}
CHECKSUM_NAMES = ("sha256sums","sha256sums.txt","sha256sum.txt")
CHECKSUM_LINE = re.compile(r"^([0-9a-fA-F]{64}) [ *](.+)$")
LIMIT = 1024 * 1024


def plain_local(path):
    # Check ancestors first so opening a package never follows a junction or hydrates a placeholder.
    try:
        for part in (*reversed(path.parents),path):
            info=part.lstat()
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return False
        return can_read(str(path)) and stat.S_ISREG(info.st_mode)
    except (OSError, ValueError):
        return False


def manifest_text(path):
    if not plain_local(path):
        return ""
    try:
        with path.open("rb") as stream:
            data=stream.read(LIMIT+1)
        return data.decode("utf-8-sig") if len(data)<=LIMIT else ""
    except (OSError,UnicodeError):
        return ""


def relative_file(directory,value,within_package):
    if not isinstance(value,str) or not value.strip() or any(ord(c)<32 or c in ':*?"<>|' for c in value):
        return None
    if ntpath.isabs(value) or ntpath.splitdrive(value)[0]:
        return None
    target=Path(ntpath.normpath(ntpath.join(directory,value)))
    if target==directory or (within_package and not target.is_relative_to(directory)):
        return None
    if any(Path(p).is_reserved() or p.rstrip(" .")!=p for p in target.parts[1:]):
        return None
    return target


def cubism_files(document):
    if not isinstance(document,dict) or document.get("Version")!=3:
        return
    refs=document.get("FileReferences")
    if not isinstance(refs,dict) or not isinstance(refs.get("Moc"),str) or not refs["Moc"].lower().endswith(".moc3"):
        return
    for field,(label,suffix) in MODEL_FILES.items():
        value=refs.get(field)
        if isinstance(value,str) and value.lower().endswith(suffix):
            yield value,label
    textures=refs.get("Textures")
    if isinstance(textures,list):
        for value in textures:
            if isinstance(value,str) and value.lower().endswith(".png"):
                yield value,"模型贴图"
    expressions=refs.get("Expressions")
    if isinstance(expressions,list):
        for item in expressions:
            if isinstance(item,dict) and str(item.get("File","")).lower().endswith(".exp3.json"):
                yield item["File"],"模型表情数据"
    motions=refs.get("Motions")
    if isinstance(motions,dict):
        for group in motions.values():
            if not isinstance(group,list):
                continue
            for item in group:
                if not isinstance(item,dict):
                    continue
                if str(item.get("File","")).lower().endswith(".motion3.json"):
                    yield item["File"],"模型动作数据"
                if str(item.get("Sound","")).lower().endswith((".wav",".ogg",".mp3")):
                    yield item["Sound"],"动作使用的音频"


def discover_manifests(raw,eligible,checksum,existing):
    projects,members=[],[]
    targets=raw.execute("""SELECT path,modified,area FROM files WHERE
        (extension='json' AND name LIKE '%.model3.json') OR name COLLATE NOCASE IN (?,?,?)""",CHECKSUM_NAMES)
    for filename,modified,area in targets:
        if not eligible(filename,area):
            continue
        anchor=Path(filename)
        text=manifest_text(anchor)
        if not text:
            continue
        is_model=anchor.name.lower().endswith(MODEL_SUFFIX)
        key=ntpath.normcase(filename)
        pid=("cubism:" if is_model else "delivery:")+key
        rows=[]
        if is_model:
            try:
                refs=list(cubism_files(json.loads(text)))
            except (ValueError,RecursionError):
                continue
            for value,label in refs:
                path=relative_file(anchor.parent,value,False)
                if path is None:
                    continue
                area_for_file=area
                if not path.is_relative_to(anchor.parent):
                    entry=raw.execute("SELECT area FROM files WHERE path=? COLLATE NOCASE",(str(path),)).fetchone()
                    if not entry:
                        continue
                    area_for_file=entry[0]
                if eligible(str(path),area_for_file):
                    rows.append((path,"reference",label,int(plain_local(path))))
            valid=any(reason=="Cubism 运行模型" and present for _,_,reason,present in rows)
            title=anchor.name[:-len(MODEL_SUFFIX)]
            if any(p.casefold() in {"backup","backups","备份"} for p in anchor.parent.parts):
                title+="（备份）"
            kind="模型资源包"
            origin="Cubism 模型清单"
        else:
            declared={}
            for line in text.splitlines():
                match=CHECKSUM_LINE.fullmatch(line)
                if not match:
                    continue
                path=relative_file(anchor.parent,match[2],True)
                if path is not None and path!=anchor and eligible(str(path),""):
                    declared.setdefault(path,set()).add(match[1].lower())
            for path,hashes in declared.items():
                present=plain_local(path)
                role,reason="reference","交付清单已列出此文件，当前未找到或暂不可读取"
                if present:
                    if len(hashes)>1:
                        role,reason="suggested","清单对同一文件列出了不同的 SHA-256"
                    else:
                        digest=checksum(str(path))
                        if digest in hashes:
                            reason="文件内容与交付清单的 SHA-256 一致"
                        else:
                            role,reason="suggested","文件内容与交付清单不符" if digest else "暂时无法核对文件内容"
                rows.append((path,role,reason,int(present)))
            valid=any(role=="reference" and present for _,role,_,present in rows)
            title,kind,origin=anchor.parent.name,"交付包","SHA-256 文件清单"
        if not rows or (not valid and pid not in existing):
            continue
        projects.append((pid,title,kind,filename,modified))
        members.append((pid,key,filename,"anchor",origin,"",1))
        members.extend((pid,ntpath.normcase(str(path)),str(path),role,reason,filename,present)
                       for path,role,reason,present in rows)
    return projects,members
