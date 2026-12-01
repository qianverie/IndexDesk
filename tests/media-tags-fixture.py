"""Independent mixed-folder sample; runnable against the packaged interpreter."""
import csv
import hashlib
import json
import struct
import subprocess
import sys
import zlib
from contextlib import closing
from pathlib import Path

from catalog import APP,Catalog,Everything,Rules
from library import Library
from projects import Projects

profile,root=map(Path,sys.argv[1:3])
record=profile/"media-tag-files.json"
def hashes():
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}

if "--verify" in sys.argv:
    assert hashes()==json.loads(record.read_text("utf8"))
    store=Projects(Catalog(profile))
    with closing(store.connect()) as db:
        manual=list(db.execute("SELECT p.title,m.path FROM member m JOIN project p ON p.id=m.project_id WHERE role='manual'"))
        assert [(r[0],Path(r[1]).name) for r in manual]==[("North & Glass","IMG_301.png")]
        later=list(db.execute("SELECT p.title,d.key FROM deferred_review d JOIN project p ON p.id=d.project_id"))
        assert len(later)==1
        assert store.review_queue(True)["item"]["key"]==later[0][1]
    print("PASS exact original bytes, confirmation and separate deferral persisted")
    sys.exit()

answers=json.loads(Path(sys.argv[3]).read_text("utf8"))
mixed=root/"下载";mixed.mkdir()
for i,title in enumerate(answers["projects"]):
    folder=root/f"制作组{i+1}";folder.mkdir()
    (folder/(title+".rpp")).write_text('<REAPER_PROJECT 0.1 "7.0/x64" 0\n  TEMPO 112 4 4\n>\n',"utf8")

def av(name,source,arguments):
    subprocess.run(["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-f","lavfi","-i",source,
        *arguments,str(mixed/name)],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
def chunk(tag,data):
    return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
def png(number,key,text,compressed=False):
    data=b""
    if key:
        data=(chunk(b"zTXt",key.encode()+b"\0\0"+zlib.compress(text.encode("latin1"))) if compressed else
              chunk(b"iTXt",key.encode()+b"\0\1\0en\0translation\0"+zlib.compress(text.encode("utf8"))))
    raster=b"".join(b"\0"+bytes([(number+i)%256,(i*7)%255,160])*13 for i in range(17))
    (mixed/f"IMG_{number}.png").write_bytes(b"\x89PNG\r\n\x1a\n"+
        chunk(b"IHDR",struct.pack(">IIBBBBB",13,17,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(raster))+data+chunk(b"IEND",b""))
png(301,"Title","North & Glass",True)
png(302,"Project Name","海岸测绘")
av("VID_303.mp4","color=c=red:s=64x48:d=0.4",["-c:v","mpeg4","-movflags","use_metadata_tags",
    "-metadata","project=North & Glass;海岸测绘"])
av("REC_304.wav","sine=frequency=330:duration=0.2",["-metadata","title=海岸测绘","-c:a","pcm_s16le"])
png(305,"Title","星轨回声")
png(306,"Description","笔记里引用了 North & Glass 的例子。")
png(307,"Title","North & Glass 归档版")
png(308,"Comment","无关项目：海岸测绘")
png(309,"","")
record.write_text(json.dumps(hashes(),ensure_ascii=False),"utf8")
files=sorted(p for p in root.rglob("*") if p.is_file())
listing=profile/"media-tag-catalog.csv"
with listing.open("w",encoding="utf-8-sig",newline="") as f:
    out=csv.writer(f);out.writerow(["Filename","Size","Date Modified"])
    for p in files:out.writerow([str(p),p.stat().st_size,"134350000000000000"])
catalog=Catalog(profile)
catalog.import_listing(listing,Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
Library(catalog).rebuild(lambda _:None)
store=Projects(catalog);store.scan(True)
projects=store.list()
assert sorted(p["title"] for p in projects)==sorted(answers["projects"])
with closing(store.connect()) as db:
    raw=list(db.execute("SELECT m.path,p.title,m.role,m.evidence FROM member m JOIN project p ON p.id=m.project_id"))
    results={(Path(path).name,title) for path,title,role,_ in raw if Path(path).parent==mixed}
    wanted={(name,title) for name,titles in answers["suggested"].items() for title in titles}
    assert results==wanted,(results-wanted,wanted-results)
    assert all(role=="metadata" and "文件内嵌" in reason for path,_,role,reason in raw if Path(path).parent==mixed)
assert not store.for_files([str(p) for p in mixed.iterdir()])
assert store.review_queue()["ready"]==len(wanted)
assert not store.scan()
print(f"PASS {len(wanted)} justified suggestions, two independent shared-project results and {len(answers['unassigned'])} unassigned controls")
