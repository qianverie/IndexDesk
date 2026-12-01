"""Compare loose pictures against known project originals. Visual evidence always needs review."""
from collections import defaultdict
from dataclasses import dataclass
import base64
import hashlib
import io
import json
import math
import ntpath
import os
from pathlib import Path
import re
import time
import warnings

from PIL import Image, ImageChops, ImageOps
from manifest_projects import plain_local
import project_video_matches as video
from project_video_timeline import indexed_reader

FORMATS=("jpg","jpeg","png","webp","bmp","tif","tiff","avif","gif")
READABLE={"JPEG","PNG","WEBP","BMP","TIFF","AVIF","GIF"}
EVIDENCE="画面与项目原图高度相似，可能经过缩放或重新压缩"
SCHEMA="picture-1"
IGNORED={"thumb","thumbs","thumbnail","thumbnails","cache","caches","gpucache","node_modules","site-packages"}
GENERATED=("微信图片","qq图片","mmexport","image","img","screenshot","截图","未命名")
MAX_BYTES=40*1024*1024


@dataclass
class Picture:
    size: tuple
    pixels: Image.Image
    coarse: bytes

    @property
    def aspect(self):
        return math.log(self.size[0]/self.size[1])


def read_picture(path,edge,identify_pixels=False):
    path=Path(path)
    if not plain_local(path):return None
    try:
        if path.stat().st_size>MAX_BYTES:return None
        with warnings.catch_warnings():
            warnings.simplefilter("error",Image.DecompressionBombWarning)
            with Image.open(path,formats=tuple(READABLE)) as image:
                w,h=image.size
                if min(w,h)<96 or w*h>40_000_000 or getattr(image,"n_frames",1)!=1:return None
                orientation=image.getexif().get(274,1)
                size=(h,w) if orientation in (5,6,7,8) else (w,h)
                identity=None
                if identify_pixels and w*h<=4_000_000:
                    with ImageOps.exif_transpose(image).convert("RGBA") as full:
                        identity=hashlib.sha256(full.tobytes()).digest()
                else:
                    image.draft("RGB",(max(768,edge),max(768,edge)))
                image.thumbnail((edge,edge),Image.Resampling.LANCZOS)
                oriented=ImageOps.exif_transpose(image)
                rgba=oriented.convert("RGBA")
                background=Image.new("RGB",rgba.size,(128,128,128))
                background.paste(rgba,mask=rgba.getchannel("A"))
                return size,background,identity
    except (OSError,ValueError,OverflowError,SyntaxError,Image.DecompressionBombError,Image.DecompressionBombWarning):
        return None


def sample(path):
    decoded=read_picture(path,512)
    if not decoded:return None
    size,background,_=decoded
    pixels=background.resize((128,128),Image.Resampling.LANCZOS)
    coarse=pixels.resize((8,8),Image.Resampling.BOX).tobytes()
    # Near-blank pages and single-colour placeholders give weak visual evidence.
    tiles={tuple(c//24 for c in coarse[i:i+3]) for i in range(0,len(coarse),3)}
    if len(tiles)<8:
        luminance=pixels.convert("L")
        edges=ImageChops.difference(luminance,ImageChops.offset(luminance,1,0))
        if sum(edges.histogram()[22:])<320 or sum(v>=2 for v in edges.resize((8,8),Image.Resampling.BOX).tobytes())<8:
            return None
    return Picture(size,pixels,coarse)


def preview(path):
    decoded=read_picture(path,900,identify_pixels=True)
    if not decoded:raise ValueError("无法读取这份图片，请重新识别或检查原文件。")
    size,picture,identity=decoded
    with io.BytesIO() as out:
        picture.save(out,format="JPEG",quality=88)
        encoded=base64.b64encode(out.getvalue()).decode("ascii")
    return {"name":ntpath.basename(path),"path":path,"size":f"{size[0]} × {size[1]}","src":"data:image/jpeg;base64,"+encoded},identity


def score(left,right):
    if abs(left.aspect-right.aspect)>0.012:return None
    if sum(abs(a-b) for a,b in zip(left.coarse,right.coarse))>len(left.coarse)*5:return None
    difference=ImageChops.difference(left.pixels,right.pixels)
    hist=difference.histogram()
    total=128*128*3
    error=sum((i%256)*n for i,n in enumerate(hist))/total
    strong=sum(n for i,n in enumerate(hist) if i%256>42)/total
    local=max(difference.resize((16,16),Image.Resampling.BOX).tobytes())
    if error>5 or strong>0.006 or local>24:return None
    return (error,local)


def anonymous_candidate(path,anonymous,name_key):
    parts=Path(path).parts
    if any(part.casefold() in IGNORED for part in parts[:-1]):return False
    if Path(path).suffix.lower().lstrip(".") not in FORMATS:return False
    name=name_key(Path(path).stem)
    if anonymous.fullmatch(name):return True
    return any(re.fullmatch(prefix+r"[a-f0-9]{5,64}",name) for prefix in GENERATED)


class Originals:
    def __init__(self,sources):
        self.buckets=defaultdict(list)
        self.paths=set()
        for path,owners in sources.items():
            picture=sample(path)
            if picture:
                self.buckets[math.floor(picture.aspect*64)].append((path,owners,picture))
                self.paths.add(ntpath.normcase(path))

    def candidates(self,path):
        picture=sample(path)
        if not picture:return {}
        selected={}
        bucket=math.floor(picture.aspect*64)
        for i in range(bucket-1,bucket+2):
            for source,owners,original in self.buckets.get(i,()):
                rank=score(picture,original)
                if rank is None:continue
                for owner in owners:
                    hit=rank,source
                    if owner not in selected or hit<selected[owner]:selected[owner]=hit
        return {pid:hit[1] for pid,hit in selected.items()}


def file_stamp(path):
    try:
        info=os.stat(path)
        return f"{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"
    except OSError:
        return ""


def source_files(db,support,formats=FORMATS):
    sources=defaultdict(set)
    for pid,path,role,label in db.execute("""SELECT m.project_id,m.path,m.role,m.evidence FROM member m
        JOIN project p ON p.id=m.project_id LEFT JOIN decision d ON d.project_id=m.project_id AND d.key=m.key
        WHERE m.present=1 AND m.role IN ('reference','anchor','manual') AND d.value IS NOT 'excluded'"""):
        if Path(path).suffix[1:].lower() not in formats or label in support or label in ("已确认 · "+EVIDENCE,"已确认 · "+video.EVIDENCE,"已确认 · "+video.EDIT_EVIDENCE):continue
        sources[path].add(pid)
    return sources


def sync_pictures(raw,db,eligible,anonymous,name_key,support,force=False,notify=None,*,videos=False):
    if videos and not video.available():return False
    prefix="video_match" if videos else "picture"
    table=prefix+"_cache"
    source_meta,scan_meta=prefix+"_sources",prefix+"_scan"
    evidence=video.EVIDENCE if videos else EVIDENCE
    formats=video.FORMATS if videos else FORMATS
    stamp=db.execute("SELECT value FROM project_meta WHERE key='snapshot'").fetchone()
    if not stamp:return False
    sources=source_files(db,support,formats)
    signatures={p:file_stamp(p) if plain_local(Path(p)) else "" for p in sources}
    revision=hashlib.sha256(json.dumps(["video-4" if videos else SCHEMA,sorted((p,signatures[p],sorted(ids)) for p,ids in sources.items())],
                                       ensure_ascii=True).encode()).hexdigest()
    previous=dict(db.execute("SELECT key,value FROM project_meta WHERE key IN (?,?)",(source_meta,scan_meta)))
    if not force and previous.get(source_meta)==revision and previous.get(scan_meta)==stamp[0]:return False
    registry=video.Originals(sources,indexed_reader(db,signatures,file_stamp),video.edits.indexed_reader(db,signatures,file_stamp)) if videos else Originals(sources)
    labels=(evidence,video.EDIT_EVIDENCE if videos else evidence)
    known={tuple(row) for row in db.execute("""SELECT project_id,key FROM member WHERE present=1
        AND role IN ('duplicate','recovered','reference','anchor','manual') AND NOT (role='manual' AND evidence IN (?,?))""",
        tuple("已确认 · "+label for label in labels))}
    cache={r[0]:tuple(r)[1:] for r in db.execute(f"SELECT key,size,modified,stamp,revision,hits FROM {table}")}
    prior=defaultdict(set)
    for row in db.execute("SELECT * FROM member WHERE role='visual' AND evidence IN (?,?)",labels):
        prior[row[1]].add(tuple(row))
    unseen=set(cache)
    pending=[]
    added=set()
    removed=set()
    changed=False
    examined=0
    last_update=time.monotonic()
    if notify:notify(0,False)
    with db:db.execute("DELETE FROM project_meta WHERE key=?",(scan_meta,))

    def checkpoint():
        nonlocal changed,last_update
        with db:
            db.executemany(f"INSERT OR REPLACE INTO {table} VALUES(?,?,?,?,?,?)",pending)
            db.executemany("DELETE FROM member WHERE project_id=? AND key=? AND role='visual' AND source=?",
                           ((r[0],r[1],r[5]) for r in removed))
            db.executemany("""INSERT OR IGNORE INTO member SELECT ?,?,?,?,?,?,? WHERE EXISTS
                (SELECT 1 FROM member m JOIN project p ON p.id=m.project_id
                 LEFT JOIN decision d ON d.project_id=m.project_id AND d.key=m.key
                 WHERE m.project_id=? AND m.path=? AND m.present=1 AND m.role IN ('reference','anchor','manual')
                   AND d.value IS NOT 'excluded')""",((*r,r[0],r[5]) for r in added))
        new_results=bool(removed or added)
        changed|=new_results
        pending.clear();added.clear();removed.clear()
        if notify and (new_results or time.monotonic()-last_update>=1):
            notify(examined,new_results)
            last_update=time.monotonic()

    if registry.paths:
        placeholders=",".join("?" for _ in formats)
        for path,area,size,modified in raw.execute(f"SELECT path,area,size,modified FROM files WHERE extension IN ({placeholders})",formats):
            if not eligible(path,area):continue
            if videos:
                if any(part.casefold() in IGNORED for part in Path(path).parts[:-1]):continue
            elif not anonymous_candidate(path,anonymous,name_key):continue
            key=ntpath.normcase(path)
            if key in registry.paths:continue
            old=cache.get(key)
            if not force and old and old[:2]==(size,modified) and old[3:]==(revision,"{}"):
                hits={}
            else:
                if not plain_local(Path(path)):continue
                sig=file_stamp(path)
                if not sig:continue
                if not force and old and old[2:4]==(sig,revision):
                    hits=json.loads(old[4])
                else:
                    hits=registry.candidates(path)
                    if hits is None:continue
                    if sig!=file_stamp(path):continue
                value=(size,modified,sig,revision,json.dumps(hits,ensure_ascii=False,sort_keys=True))
                if value!=old:pending.append((key,*value))
            unseen.discard(key)
            examined+=1
            rows=set()
            for pid,hit in hits.items():
                if (pid,key) in known:continue
                if isinstance(hit,dict):label,source=video.EDIT_EVIDENCE,hit["source"]
                else:label,source=evidence,hit
                rows.add((pid,key,path,"visual",label,source,1))
            before=prior.pop(key,set())
            removed.update(before-rows);added.update(rows-before)
            if examined%(16 if videos else 128)==0 or ((added or removed) and time.monotonic()-last_update>=1):checkpoint()
    for obsolete in prior.values():removed.update(obsolete)
    checkpoint()
    with db:
        if videos:
            for name in ("video_source_timeline","video_edit_timeline"):
                obsolete=[(p,) for p, in db.execute(f"SELECT path FROM {name}") if p not in sources]
                db.executemany(f"DELETE FROM {name} WHERE path=?",obsolete)
        db.executemany(f"DELETE FROM {table} WHERE key=?",((key,) for key in unseen))
        db.executemany("INSERT OR REPLACE INTO project_meta VALUES(?,?)",
                       ((source_meta,revision),(scan_meta,stamp[0])))
    return changed


def valid_pair(path,source):
    left,right=file_stamp(path),file_stamp(source)
    original,received=sample(source),sample(path)
    return bool(original and received and score(original,received) is not None and
                left==file_stamp(path) and right==file_stamp(source))
