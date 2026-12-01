"""Use real media to verify source-declared ownership, missing originals and reviewed recovery."""
import csv
import hashlib
import json
import ntpath
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zlib
from contextlib import closing

from catalog import APP,Catalog,Everything,Rules
from library import Library
from projects import Projects

profile,root=map(Path,sys.argv[1:3])
phase=sys.argv[3]
studio=root/"北岸放映馆"; south=root/"南方画册"; mixed=root/"未整理"
original=studio/"素材/take001.mp4"; renamed=mixed/"VID_0198.mp4"
poster=studio/"素材/take001.png"; unrelated=mixed/"take001.mp4"
record=profile/"source-media-originals.json"
catalog=Catalog(profile)
store=Projects(catalog)
def put(p,s):
    p.parent.mkdir(parents=True,exist_ok=True);p.write_text(s,"utf8")
def png(p,rgb):
    def chunk(name,data):return struct.pack(">I",len(data))+name+data+struct.pack(">I",zlib.crc32(name+data))
    p.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",8,8,8,2,0,0,0))+
                  chunk(b"IDAT",zlib.compress((b"\0"+bytes(rgb)*8)*8))+chunk(b"IEND",b""))
def files():
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}
def index():
    listing=profile/"source-media.csv"
    with listing.open("w",encoding="utf-8-sig",newline="") as out:
        rows=csv.writer(out);rows.writerow(["Filename","Size","Date Modified"])
        for p in root.rglob("*"):
            if p.is_file():
                modified=p.stat().st_mtime_ns//100 + 116444736000000000 if phase=="rank" else 134350000000000000
                rows.writerow([str(p),p.stat().st_size,modified])
    catalog.import_listing(listing,Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
    Library(catalog).rebuild(lambda _:None)
    store.scan(True)
if phase=="seed":
    put(studio/"package.json",'{"name":"northern-screen","main":"main.cjs"}')
    put(studio/"main.cjs","const {series:show}=require('./lib/scenes');show({directory:__dirname});")
    put(studio/"lib/scenes.js","""const disk=require('path');
      const catalog=[{code:'take001',titles:{zh:'流光未央',en:'Afterglow'},author:'旅行者'}];
      function series({directory}){return catalog.map(scene=>{
        const source=disk.join(directory,'素材',scene.code);
        return {...scene,video:source+'.mp4',cover:source+'.png'};
      });}
      module.exports={series};""")
    put(south/"package.json",'{"name":"south-album","main":"app.mjs","type":"module"}')
    put(south/"app.mjs","const cover=new URL('./take001.png',import.meta.url);")
    put(south/"index.html","<script src='catalog.js'></script>")
    put(south/"catalog.js","const works=[{src:'take001.png',title:'流光未央',author:'旅行者'}];")
    original.parent.mkdir()
    subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","color=c=blue:s=64x48:r=8:d=2",
                    "-c:v","libx264","-pix_fmt","yuv420p",str(original)],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    png(poster,(0,0,180));png(south/"take001.png",(120,0,0))
    mixed.mkdir()
    same_size=bytearray(original.read_bytes());same_size[-12]^=1;unrelated.write_bytes(same_size)
    put(studio/"examples/dormant.js","new URL('./sample.png',import.meta.url)")
    png(studio/"examples/sample.png",(1,55,3))
    index()
    assert len(store.list())==2
    with closing(store.connect()) as db:
        actual={(r[0],r[1]) for r in db.execute("SELECT project_id,path FROM member WHERE evidence IN ('程序作品清单声明的媒体路径','程序源码声明的媒体路径')")}
        assert actual=={("源码|"+ntpath.normcase(owner),str(p)) for owner,p in ((studio,original),(studio,poster),(south,south/"take001.png"))},actual
    assert store.review_queue()["ready"]==0
    record.write_text(json.dumps(files(),ensure_ascii=False),"utf8")
    print("PASS owned video and artwork, separate same-name projects, unrelated equal-size video and sample excluded")
elif phase=="rank":
    demo=root/"演示素材"/"take001.png"
    demo.parent.mkdir()
    shutil.copyfile(poster,demo)
    for p,stamp in ((poster,1000000000),(south/"take001.png",1100000000),(demo,1700000000)):
        os.utime(p,(stamp,stamp))
    index()
    (profile/"ranking-sample.json").write_text(json.dumps({
        "owners":[str(poster),str(south/"take001.png")],"demo":str(demo),"hashes":files()
    },ensure_ascii=False),"utf8")
elif phase=="rank-verify":
    sample=json.loads((profile/"ranking-sample.json").read_text("utf8"))
    assert files()==sample["hashes"]
    opened=[json.loads(line) for line in (profile/"rank-opened.jsonl").read_text("utf8").splitlines()]
    assert {x["path"] for x in opened[:2]}==set(sample["owners"]) and len(opened)==4
    assert all(x["path"]==sample["demo"] for x in opened[2:])
    assert all(x["sha"]==sample["hashes"][str(Path(x["path"]).relative_to(root))] for x in opened)
    print("PASS four opened files at the Windows launch boundary, exact paths and original bytes")
elif phase=="move":
    assert files()==json.loads(record.read_text("utf8"))
    assert root.resolve() in original.resolve().parents and root.resolve() in renamed.resolve().parents
    original.rename(renamed)
    index()
    pending=store.pending_review()
    assert pending["role"]=="recovered" and pending["path"]==str(renamed) and pending["source"]==str(original),pending
    assert store.review_queue()["ready"]==1
    print("PASS renamed media proposed from its last verified content, other same-name/same-size file rejected")
elif phase=="verify":
    before=json.loads(record.read_text("utf8"))
    before[str(renamed.relative_to(root))]=before.pop(str(original.relative_to(root)))
    assert before==files()
    store.scan(True)
    assert store.review_queue()["ready"]==0
    assert ntpath.normcase(renamed) in store.for_files([str(renamed)])
    assert not store.for_files([str(unrelated),str(studio/"examples/sample.png")])
    print("PASS confirmed recovery survives reopening and forced scan; exact original contents and unrelated files retained")
