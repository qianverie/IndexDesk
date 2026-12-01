"""Generate three content-matched suggestions and a same-name unrelated asset."""
from pathlib import Path
import csv
import hashlib
import json
import struct
import sys
import zlib
from catalog import APP,Catalog,Everything,Rules
from library import Library
from projects import Projects

profile,folder=map(Path,sys.argv[1:3])
record=profile/"queue-fixture.json"
def hashes():
    return {str(p.relative_to(folder)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file()}

if "--verify" in sys.argv:
    assert hashes()==json.loads(record.read_text("utf8"))
    store=Projects(Catalog(profile))
    assert store.review_queue()["ready"]==0 and store.review_queue()["deferred"]==2
    with store.connect() as db:
        assert [(Path(r[0]).name,r[1]) for r in db.execute("SELECT key,value FROM decision")]==[("002.png","confirmed")]
    print("PASS original file hashes, separate deferrals and final decisions")
    sys.exit()

def png(seed):
    def chunk(kind,data):
        return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))
    pixels=b"".join(b"\x00"+bytes(((seed+i*5+j*7)%256 for i in range(24))) for j in range(8))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",8,8,8,2,0,0,0))
            +chunk(b"IDAT",zlib.compress(pixels))+chunk(b"IEND",b""))

originals=folder/"素材"
mixed=folder/"散落的下载"
other=folder/"其他下载"
for p in (originals,mixed,other):p.mkdir()
refs=[]
for i in range(1,4):
    path=originals/f"原图{i}.png"
    path.write_bytes(png(i))
    (mixed/f"{i:03}.png").write_bytes(path.read_bytes())
    refs.append(f"[图{i}](素材/{path.name})")
(other/"001.png").write_bytes(png(47))
(folder/"镜头交付样片.md").write_text("\n".join(refs),"utf8")
record.write_text(json.dumps(hashes(),ensure_ascii=False),"utf8")
listing=profile/"queue-fixture.csv"
with listing.open("w",encoding="utf-8-sig",newline="") as stream:
    csvout=csv.writer(stream)
    csvout.writerow(["Filename","Size","Date Modified"])
    for p in folder.rglob("*"):
        if p.is_file():csvout.writerow([str(p),p.stat().st_size,"134350000000000000"])
catalog=Catalog(profile)
catalog.import_listing(listing,Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
Library(catalog).rebuild(lambda _:None)
store=Projects(catalog)
store.scan(force=True)
project=next(p for p in store.list() if p["title"]=="镜头交付样片")
matches={Path(row["path"]) for row in store.detail(project["id"]) if row["role"]=="duplicate"}
assert matches==set(mixed.glob("*.png")),matches
assert store.review_queue()["ready"]==3
print("PASS independently seeded originals and three unassigned content matches; unrelated same-name image excluded")
