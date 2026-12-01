"""Create two independent takes with the same file names and identical opening frames."""
import csv
import hashlib
import json
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from catalog import APP,Catalog,Everything,Rules
from library import Library
from projects import Projects

profile,root=map(Path,sys.argv[1:3])
project_title="霁色试映"
record=profile/"playback-originals.json"

def hashes():
    return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}

if "--verify" in sys.argv:
    assert json.loads(record.read_text("utf8"))==hashes()
    store=Projects(Catalog(profile))
    with closing(store.connect()) as db:
        confirmed={Path(p).parent.name+"/"+Path(p).name for p, in db.execute("SELECT path FROM member WHERE role='manual'")}
        assert "A/0001.mp4" in confirmed
        assert store.review_queue(True)["deferred"]==1
        assert db.execute("SELECT count(*) FROM decision WHERE value='excluded'").fetchone()[0]==1
    print("PASS original bytes and distinct confirm, defer and exclude decisions")
    sys.exit()

(root/(project_title+".rpp")).write_text('<REAPER_PROJECT 0.1 "7.0/x64" 0\n  TEMPO 100 4 4\n>\n',"utf8")
def ff(*args):
    subprocess.run(["ffmpeg","-nostdin","-v","error",*map(str,args)],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
for take,color,freq in (("A","red",330),("B","blue",660)):
    folder=root/take
    folder.mkdir()
    ff("-f","lavfi","-i","color=black:s=128x96:r=12:d=1","-f","lavfi","-i","color="+color+":s=128x96:r=12:d=2",
       "-filter_complex","[0:v][1:v]concat=n=2:v=1:a=0","-c:v","libx264","-pix_fmt","yuv420p",
       "-movflags","use_metadata_tags+faststart","-metadata","title="+project_title,folder/"0001.mp4")
    ff("-f","lavfi","-i",f"sine=frequency={freq}:duration=3","-c:a","pcm_s16le","-metadata","title="+project_title,folder/"0001.wav")
ff("-i",root/"A/0001.mp4","-c:v","ffv1",root/"Legacy.avi")
ff("-i",root/"B/0001.wav","-c:a","pcm_s24be",root/"Legacy.aiff")
(root/"Broken.mp4").write_bytes(b"invalid media")
record.write_text(json.dumps(hashes(),ensure_ascii=False),"utf8")
listing=profile/"media.csv"
with listing.open("w",encoding="utf-8-sig",newline="") as f:
    rows=csv.writer(f);rows.writerow(["Filename","Size","Date Modified"])
    for p in root.rglob("*"):
        if p.is_file():rows.writerow([str(p),p.stat().st_size,"134350000000000000"])
catalog=Catalog(profile)
catalog.import_listing(listing,Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
Library(catalog).rebuild(lambda _:None)
store=Projects(catalog);store.scan(True)
project,=store.list()
for p in ("Legacy.avi","Legacy.aiff","Broken.mp4"):store.attach(project["id"],str(root/p))
assert store.review_queue()["ready"]==4
print("PASS two same-name videos and recordings, plus legacy codecs and damaged media")
