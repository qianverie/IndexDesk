"""Two projects reference the same image. Three outside copies have identical content."""
import csv
import hashlib
import json
import struct
import sys
import zlib
from contextlib import closing
from pathlib import Path

from catalog import APP,Catalog,Everything,Rules
from library import Library
from projects import Projects

profile,root=map(Path,sys.argv[1:3])
record=profile/"group-answers.json"
catalog=Catalog(profile)
store=Projects(catalog)

def hashes():
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}

def png(red,title=""):
    def chunk(tag,data):
        return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
    meta=chunk(b"iTXt",b"Title\0\0\0\0\0"+title.encode()) if title else b""
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",8,8,8,2,0,0,0))+meta+
            chunk(b"IDAT",zlib.compress((b"\x00"+bytes([red,80,120])*8)*8,0))+chunk(b"IEND",b""))

if "--verify" in sys.argv:
    assert hashes()==json.loads(record.read_text("utf8"))
    store.scan(force=True)
    assert hashes()==json.loads(record.read_text("utf8"))
    with closing(store.connect()) as db:
        rows=list(db.execute("SELECT p.title,d.key,d.value FROM decision d JOIN project p ON p.id=d.project_id"))
        assert [(r[0],Path(r[1]).name,r[2]) for r in rows]==[("Amber Board","02.png","confirmed")]
    assert store.review_queue(scope="copies")["copies"]==3
    assert store.review_queue(True,scope="copies")["copies"]==2
    assert store.review_queue(scope="clues")["clues"]==1
    print("PASS single decision, project-specific deferred group, surviving independent clues and original hashes after forced rescan")
    sys.exit()

original=root/"originals"/"poster.png"
original.parent.mkdir();original.write_bytes(png(110))
for name in ("Amber Board","Birch Board"):
    folder=root/name;folder.mkdir()
    link="[画面](../originals/poster.png)"
    if name=="Amber Board":
        (folder/"local.png").write_bytes(original.read_bytes())
        link+="\n[备用原图](local.png)"
    (folder/(name+".md")).write_text(link,"utf8")
track=root/"制作";track.mkdir()
(track/"星光随录.rpp").write_text('<REAPER_PROJECT 0.1 "7.0/x64" 0\n  TEMPO 112 4 4\n>\n',"utf8")
for i in range(1,4):
    folder=root/"mixed"/("长目录名"*10+str(i));folder.mkdir(parents=True)
    (folder/f"{i:02}.png").write_bytes(original.read_bytes())
decoy=root/"unrelated";decoy.mkdir()
(decoy/"02.png").write_bytes(png(100))
assert len(png(100))==original.stat().st_size
(decoy/"IMG_903.png").write_bytes(png(44,"星光随录"))
record.write_text(json.dumps(hashes(),ensure_ascii=False),"utf8")
listing=profile/"copy-fixture.csv"
with listing.open("w",encoding="utf-8-sig",newline="") as out:
    writer=csv.writer(out);writer.writerow(["Filename","Size","Date Modified"])
    for p in root.rglob("*"):
        if p.is_file():writer.writerow([str(p),p.stat().st_size,"134350000000000000"])
catalog.import_listing(listing,Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
Library(catalog).rebuild(lambda _:None)
store.scan(force=True)
q=store.review_queue(scope="auto")
assert (q["clues"],q["copies"],q["groups"])==(1,6,2),q
q=store.review_queue(scope="copies")
assert len(q["copyGroup"]["originals"])==2 and not any("unrelated" in r["path"] for r in q["copyGroup"]["files"])
print("PASS two projects, three shared candidates, two source paths, one metadata clue and a different same-size decoy")
