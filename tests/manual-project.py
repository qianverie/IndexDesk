"""Verify user-owned collections using an isolated catalog and unchanged source files."""
import csv
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import subprocess
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

if __name__=="__main__" and len(sys.argv)==1:
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from catalog import APP,Catalog,Everything,Rules
from library import Library
from projects import Projects


def prepare(profile,root,with_library=False):
    for folder,name in (("原片","未命名-004.png"),("其他目录","017.mp4")):
        path=root/folder/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes((name*16).encode())
    files=[root/"原片/未命名-004.png",root/"其他目录/017.mp4"]
    if with_library:
        files[0].write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j1msAAAAASUVORK5CYII="))
        subprocess.run(["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-y","-f","lavfi","-i",
                        "color=c=blue:s=32x32:d=0.2","-c:v","mpeg4",str(files[1])],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        (root/"其他目录/018.indexdesk-material").write_bytes(b"original unindexed asset")
    listing=profile/"fixture.csv"
    with listing.open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream);writer.writerow(["Filename","Size","Date Modified"])
        for f in files:writer.writerow([str(f),f.stat().st_size,"134350000000000000"])
    catalog=Catalog(profile)
    catalog.import_listing(listing,Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
    if with_library:Library(catalog).rebuild(lambda _:None)
    p=Projects(catalog);p.scan(force=True)
    assert not p.list()
    return p,files


def hashes(root):
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def unit():
    with TemporaryDirectory() as tmp:
        base=Path(tmp).resolve();profile=base/"profile";profile.mkdir();root=base/"media"
        p,(photo,video)=prepare(profile,root);original=hashes(root)
        create=lambda:p.create_and_attach("混合素材",str(root),str(photo))
        with ThreadPoolExecutor(max_workers=3) as pool:
            ids=list(pool.map(lambda _:create(),range(3)))
        pid=ids[0]
        assert ids==[pid]*3 and len(p.list())==1 and p.list()[0]["files"]==1
        assert p.directory(pid)==str(root)
        assert p.attach(pid,str(video))
        assert p.scan(force=True)
        again=Projects(p.catalog);again.initialize()
        assert again.search("017.mp4")[0]["id"]==pid
        assert {r["path"] for r in again.detail(pid) if r.get("manual")}=={str(photo),str(video)}
        assert again.list()[0]["kind"]=="手动项目"
        other=again.create_and_attach("混合素材","",str(photo))
        assert other!=pid and again.detach(other,os.path.normcase(str(photo)))
        assert any(row["id"]==other and row["files"]==0 for row in again.list())
        for title,directory,file in [("",str(root),str(photo)),("缺失根目录",str(root/"missing"),str(photo)),
                ("不存在的文件","",str(root/"missing.png")),("根目录是文件",str(video),str(photo))]:
            try:again.create_and_attach(title,directory,file)
            except ValueError:pass
            else:raise AssertionError("Invalid request accepted")
        assert len(again.list())==2
        with patch.object(again,"_attach_member",side_effect=RuntimeError("fixture write failure")):
            try:again.create_and_attach("中断测试","",str(photo))
            except RuntimeError:pass
        assert len(again.list())==2 and hashes(root)==original
        print("PASS empty catalog, concurrent retries, optional roots, cross-directory members, forced scan, reopen, empty collections and transactional rollback")


if __name__=="__main__":
    if len(sys.argv)==1:unit()
    else:
        profile,root=map(Path,sys.argv[1:3])
        record=profile/"manual-project-hashes.json"
        if "--verify" in sys.argv:assert hashes(root)==json.loads(record.read_text("utf8"))
        else:
            prepare(profile,root,True)
            record.write_text(json.dumps(hashes(root)),"utf8")
