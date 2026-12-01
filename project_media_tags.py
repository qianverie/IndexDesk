"""Read local container metadata and propose exact, unambiguous project matches."""
from collections import defaultdict
import hashlib
import json
import ntpath
import os
import re
import struct
import time
import unicodedata
import zlib

from media_preview import can_read

FORMATS=("png","wav","mp4","mov","m4v","m4a")
FIELD_LIMIT=32768
SCHEMA="media-tags-1"
PROJECT_KEYS={"project","project name","projectname","项目","项目名称","所属项目"}
COMMENT_KEYS={"description","comment","comments","说明","描述"}
TITLE_KEYS={"title","标题"}
DECLARATION=re.compile(r"(?:^|[\n。.!?；;])\s*(?:所属项目|项目名称|项目|projects?(?: name)?)\s*[:：=]\s*([^\n。!?]+)",re.I)


class Container:
    """Bound metadata reads and skip image, video and audio payloads by offset."""
    def __init__(self,stream,size):
        self.stream=stream
        self.size=size
        self.bytes_left=512*1024
        self.reads_left=4096

    def read(self,offset,length):
        if not (0<=offset<=self.size and 0<=length<=min(self.size-offset,self.bytes_left)) or not self.reads_left:
            raise ValueError("metadata bounds")
        self.reads_left-=1
        self.bytes_left-=length
        self.stream.seek(offset)
        data=self.stream.read(length)
        if len(data)!=length:raise ValueError("incomplete metadata")
        return data


def inflate(data):
    decoder=zlib.decompressobj()
    plain=decoder.decompress(data,FIELD_LIMIT+1)
    return plain if decoder.eof and not decoder.unused_data and len(plain)<=FIELD_LIMIT else b""


def png_fields(file):
    if file.read(0,8)!=b"\x89PNG\r\n\x1a\n":return
    pos=8
    while pos+12<=file.size:
        size,kind=struct.unpack(">I4s",file.read(pos,8))
        end=pos+12+size
        if end>file.size:raise ValueError("incomplete PNG chunk")
        if kind==b"IEND":return
        if size<=FIELD_LIMIT and kind in (b"tEXt",b"zTXt",b"iTXt"):
            raw=file.read(pos+8,size+4)
            data=raw[:-4]
            if zlib.crc32(kind+data)==int.from_bytes(raw[-4:],"big"):
                key,sep,value=data.partition(b"\0")
                key=key.decode("latin1").casefold()
                if sep and key in TITLE_KEYS|COMMENT_KEYS|PROJECT_KEYS:
                    encoding="latin1"
                    if kind==b"zTXt":
                        value=inflate(value[1:]) if value[:1]==b"\0" else b""
                    if kind==b"iTXt":
                        flag,method=value[:1],value[1:2]
                        parts=value[2:].split(b"\0",2)
                        value=parts[-1] if len(parts)==3 and flag in (b"\0",b"\1") and method==b"\0" else b""
                        if flag==b"\1":value=inflate(value)
                        encoding="utf8"
                    if value:yield key,value.decode(encoding)
        pos=end


def riff_chunks(file,start,end):
    while start+8<=end:
        kind,size=struct.unpack("<4sI",file.read(start,8))
        body=start+8
        if body+size>end:raise ValueError("incomplete RIFF chunk")
        yield kind,body,size
        start=body+size+(size&1)


def wav_fields(file):
    kind,size,form=struct.unpack("<4sI4s",file.read(0,12))
    if kind!=b"RIFF" or form!=b"WAVE" or size+8>file.size:return
    for kind,pos,length in riff_chunks(file,12,size+8):
        if kind==b"LIST" and length>=4 and file.read(pos,4)==b"INFO":
            for name,body,n in riff_chunks(file,pos+4,pos+length):
                if name in (b"INAM",b"ICMT") and n<=FIELD_LIMIT:
                    raw=file.read(body,n).rstrip(b"\0")
                    try:text=raw.decode("utf8")
                    except UnicodeDecodeError:text=raw.decode("latin1")
                    yield ("title" if name==b"INAM" else "comment"),text


def boxes(file,start,end):
    while start+8<=end:
        size,kind=struct.unpack(">I4s",file.read(start,8))
        header=8
        if size==1:
            size=int.from_bytes(file.read(start+8,8),"big")
            header=16
        elif size==0:size=end-start
        if size<header or start+size>end:raise ValueError("invalid media box")
        yield kind,start+header,start+size
        start+=size


def mp4_fields(file):
    def metadata(start,end):
        keys={}
        lists=[]
        for kind,body,stop in boxes(file,start+4,end):
            if kind==b"ilst":lists.append((body,stop))
            if kind!=b"keys" or stop-body<8:continue
            count=int.from_bytes(file.read(body+4,4),"big")
            if count>512:raise ValueError("metadata key limit")
            for index,(namespace,pos,last) in enumerate(boxes(file,body+8,stop),1):
                if index>count:raise ValueError("metadata key count")
                if namespace==b"mdta" and last-pos<=128:
                    keys[index]=file.read(pos,last-pos).decode("utf8").casefold().removeprefix("com.apple.quicktime.")
        for first,last in lists:
            for code,body,stop in boxes(file,first,last):
                label={b"\xa9nam":"title",b"\xa9cmt":"comment",b"desc":"description"}.get(code,keys.get(int.from_bytes(code,"big")))
                if label not in TITLE_KEYS|PROJECT_KEYS|COMMENT_KEYS:continue
                for kind,pos,end in boxes(file,body,stop):
                    if kind==b"data" and 8<=end-pos<=FIELD_LIMIT:
                        payload=file.read(pos,end-pos)
                        dtype=int.from_bytes(payload[:4],"big")
                        if dtype in (1,2):yield label,payload[8:].decode("utf8" if dtype==1 else "utf-16-be")
    for kind,body,end in boxes(file,0,file.size):
        if kind!=b"moov":continue
        for name,pos,stop in boxes(file,body,end):
            if name==b"meta":yield from metadata(pos,stop)
            if name==b"udta":
                for atom,begin,last in boxes(file,pos,stop):
                    if atom==b"meta":yield from metadata(begin,last)


def clues(fields):
    found=[]
    for key,value in fields:
        value=unicodedata.normalize("NFKC",value).strip()
        if key in PROJECT_KEYS:values=[("项目字段",value)]
        elif key in TITLE_KEYS:values=[("标题",value)]
        else:values=[("说明中的项目字段",m[1].strip()) for m in DECLARATION.finditer(value)]
        for label,text in values:
            if 0<len(text)<=256 and not any(ord(c)<32 for c in text):
                pair=[label,text]
                if pair not in found and len(found)<32:found.append(pair)
    return found


def read_clues(path,extension,clock,cached=None):
    if not can_read(path):return None
    try:
        with open(path,"rb") as stream:
            def signature():
                info=os.fstat(stream.fileno())
                return (f"{SCHEMA}:{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{clock(stream,info)}",info.st_size)
            sig,size=signature()
            if cached and cached[0]==sig and not sig.endswith(":None"):return cached
            file=Container(stream,size)
            reader=png_fields if extension=="png" else wav_fields if extension=="wav" else mp4_fields
            try:values=clues(reader(file))
            except (ValueError,zlib.error,struct.error):values=[]
            if signature()[0]==sig:return sig,values
    except (OSError,ValueError):pass
    return None


def title_key(text):
    return " ".join(unicodedata.normalize("NFKC",text).casefold().split())


def project_names(db,distinctive):
    names=defaultdict(list)
    for pid,title in db.execute("SELECT id,title FROM project"):
        key=title_key(title)
        if distinctive(key):names[key].append(pid)
    return {name:ids[0] for name,ids in names.items() if len(ids)==1}


def associations(fields,names):
    matches={}
    for label,value in sorted(fields,key=lambda f:f[0]=="标题"):
        tokens=[value]
        if label!="标题" and title_key(value) not in names:
            tokens=re.split(r"[,、;；|]",value)
        if not all(title_key(t) in names for t in tokens):continue
        for token in tokens:
            matches.setdefault(names[title_key(token)],f"文件内嵌{label}「{value}」")
    return matches


def sync_media_tags(raw,db,eligible,distinctive,clock,force,notify=None):
    stamp=db.execute("SELECT value FROM project_meta WHERE key='snapshot'").fetchone()
    if not stamp:return False
    names=project_names(db,distinctive)
    revision=hashlib.sha256(json.dumps([SCHEMA,stamp[0],sorted(names.items())],ensure_ascii=False).encode()).hexdigest()
    previous=db.execute("SELECT value FROM project_meta WHERE key='media_tags'").fetchone()
    if previous and previous[0]==revision and not force:return False
    with db:db.execute("DELETE FROM project_meta WHERE key='media_tags'")
    if notify:notify(0,True)
    known={key:(size,modified,sig,tags) for key,size,modified,sig,tags in db.execute("SELECT * FROM media_tag_cache")}
    unseen=set(known)
    pending=[]
    previous_rows=defaultdict(set)
    for row in db.execute("SELECT * FROM member WHERE role='metadata'"):
        previous_rows[row[1]].add(tuple(row))
    added=set()
    removed=set()
    changed=False
    examined=0
    last_report=time.monotonic()
    def save_batch():
        nonlocal changed,last_report
        new_results=bool(added or removed)
        with db:
            db.executemany("INSERT OR REPLACE INTO media_tag_cache VALUES (?,?,?,?,?)",pending)
            db.executemany("DELETE FROM member WHERE project_id=? AND key=? AND role='metadata'",((r[0],r[1]) for r in removed))
            db.executemany("INSERT OR REPLACE INTO member VALUES (?,?,?,?,?,?,?)",added)
        pending.clear()
        removed.clear()
        added.clear()
        changed|=new_results
        if notify and (new_results or time.monotonic()-last_report>=1):
            notify(examined,new_results)
            last_report=time.monotonic()
    if names:
        sql=("SELECT path,extension,area,size,modified FROM files WHERE extension IN ("+
             ",".join("?" for _ in FORMATS)+") ORDER BY modified DESC,path")
        for path,extension,area,size,modified in raw.execute(sql,FORMATS):
            if not eligible(path,area):continue
            key=ntpath.normcase(path)
            old=known.get(key)
            if old and not force and old[:2]==(size,modified) and old[2].startswith(SCHEMA+":"):
                fields=json.loads(old[3]) if old[3] else []
            else:
                cached=(old[2],json.loads(old[3]) if old[3] else []) if old else None
                current=read_clues(path,extension,clock,cached)
                if current is None:continue
                sig,fields=current
                if not old or old[:3]!=(size,modified,sig):
                    pending.append((key,size,modified,sig,json.dumps(fields,ensure_ascii=False) if fields else ""))
            unseen.discard(key)
            examined+=1
            current_rows={(pid,key,path,"metadata",reason,"",1) for pid,reason in associations(fields,names).items()}
            before=previous_rows.pop(key,set())
            added.update(current_rows-before)
            removed.update(before-current_rows)
            if examined%256==0:save_batch()
    for stale in previous_rows.values():removed.update(stale)
    save_batch()
    with db:
        db.executemany("DELETE FROM media_tag_cache WHERE key=?",((k,) for k in unseen))
        db.execute("INSERT OR REPLACE INTO project_meta VALUES ('media_tags',?)",(revision,))
    return changed
