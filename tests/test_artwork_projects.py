"""Artwork revisions, mixed work folders, declared shared media and manual decisions."""
from contextlib import closing
from pathlib import Path
import json
import os
import sqlite3
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from projects import Projects


class Catalog:
    def __init__(self,data):
        self.data=data

    def connect(self):
        return sqlite3.connect(self.data/"catalog.sqlite3")


class ArtworkProjectsTest(unittest.TestCase):
    def test_saved_workflow_follows_only_the_image_actually_exported(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            base=Path(temp)
            root=base/"Studio"
            (root/"comfy").mkdir(parents=True)
            (root/"input").mkdir()
            output=root/"output"
            output.mkdir()
            (root/"folder_paths.py").touch()
            original=root/"input/A.png"
            original.write_bytes(b"first unique image")
            unused=root/"input/B.png"
            unused.write_bytes(b"second different image")
            def load(name):return {"class_type":"LoadImage","inputs":{"image":name}}
            def save(prefix,source):return {"class_type":"SaveImage","inputs":{"filename_prefix":prefix,"images":[source,0]}}
            graph={"1":load("A.png [input]"),"2":load("B.png"),"3":save("North Pier","1"),
                   "4":save("Illustrated Map","2"),"5":{"class_type":"CLIPTextEncode","inputs":{"text":"PRIVATE-SENTINEL"}}}
            def png(name,graph):
                def chunk(key,data):
                    return struct.pack(">I",len(data))+key+data+struct.pack(">I",zlib.crc32(key+data))
                image=output/name
                data=zlib.compress(json.dumps(graph).encode("utf8"))
                image.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))+
                    chunk(b"zTXt",b"prompt\0\0"+data)+chunk(b"IDAT",zlib.compress(b"\0\0\0\0"))+chunk(b"IEND",b""))
                return image
            image=png("North Pier_00001_.png",graph)
            ambiguous=png("0002.png",graph)
            single={k:v for k,v in graph.items() if k!="3"}
            renamed=png("0003.png",single)
            bad=png("0004.png",{"1":load("../../unrelated.png"),"2":save("Outside","1")})
            catalog=Catalog(base)
            with closing(catalog.connect()) as db,db:
                db.execute("CREATE TABLE files(path PRIMARY KEY,name,extension,area,modified,size)")
                db.execute("CREATE TABLE meta(key PRIMARY KEY,value)")
                db.execute("INSERT INTO meta VALUES('time','test')")
                for path in root.rglob("*"):
                    if path.is_file():db.execute("INSERT INTO files VALUES(?,?,?,'个人目录','2026-11-30',?)",
                        (str(path),path.name,path.suffix[1:],path.stat().st_size))
            store=Projects(catalog)
            store.scan()
            works={p["title"]:p["id"] for p in store.list()}
            self.assertEqual(set(works),{"North Pier","Illustrated Map"})
            established=lambda title:{Path(m["path"]) for m in store.detail(works[title]) if m["role"]=="reference"}
            self.assertEqual(established("North Pier"),{original,image})
            self.assertEqual(established("Illustrated Map"),{unused,renamed})
            for ignored in (ambiguous,bad):self.assertFalse(store.for_files([str(ignored)]))
            with closing(store.connect()) as db:
                self.assertFalse(db.execute("SELECT 1 FROM parse_cache WHERE instr(refs,'PRIVATE-SENTINEL')").fetchone())
            with patch("workflow_artwork.prompt_graph",side_effect=AssertionError("Unchanged image reparsed")):
                store.scan(force=True)
            png(image.name,{"1":load("B.png"),"3":save("North Pier","1")})
            store.scan(force=True)
            self.assertEqual(established("North Pier"),{unused,image})

    def test_mixed_art_families_and_shared_anonymous_media(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            base=Path(folder)
            files={}
            def put(relative,data=None):
                path=base/relative
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(data if data is not None else relative,"utf8")
                files[path]=True
                return path
            cover=put("Posters/Glass-Harbour.png")
            version=put("Posters/Glass-Harbour_v2.png")
            note=put("Print desk/北岸-水彩版-prompt.txt","绘制清晨的码头和灯塔，保留雾气。")
            local=put("Print desk/北岸-水彩版.png")
            other=put("Print desk/北岸之外-水彩版.png")
            anonymous=put("Delivery/0001.png")
            shared=put("Source/IMG_002.png")
            unknown=put("Delivery/0002.png")
            duplicate=put("Copies/019.png",version.read_text("utf8"))
            unrelated=put("Other client/Glass-Harbour_v2.png")
            first=put("Posters/Glass-Harbour-prompt.json",json.dumps({
                "title":"Glass-Harbour","outputs":["../Delivery/0001.png"],"references":["../Source/IMG_002.png","https://example.invalid/remote.png"]}))
            second=put("Print desk/创作记录.md","# 素材\n作品名：河口夜航\n参考图：../Source/IMG_002.png")
            put("Posters/0001.png")
            put("Posters/0001_v2.png")
            put("Posters/icon.png")
            put("Posters/icon_v2.png")
            put("src-work/package.json",'{"name":"test"}')
            put("src-work/app.js","window.label='fixture'")
            put("src-work/posters/Canal-Market.png")
            put("src-work/posters/Canal-Market_v2.png")
            catalog=Catalog(base)
            with closing(catalog.connect()) as db,db:
                db.execute("CREATE TABLE files(path PRIMARY KEY,name,extension,area,modified,size)")
                db.execute("CREATE TABLE meta(key PRIMARY KEY,value)")
                db.execute("INSERT INTO meta VALUES('time','test')")
                db.executemany("INSERT INTO files VALUES(?,?,?,'个人目录','2026-11-30',?)",[
                    (str(p),p.name,p.suffix[1:],p.stat().st_size) for p in files])
            store=Projects(catalog)
            store.scan()
            works={p["title"]:p["id"] for p in store.list() if p["kind"]=="创作项目"}
            self.assertEqual(set(works),{"Glass-Harbour","北岸","河口夜航"})
            def items(title):return {Path(m["path"]):m for m in store.detail(works[title])}
            glass=items("Glass-Harbour")
            for p in (cover,version,first,anonymous,shared):
                self.assertEqual(glass[p]["role"],"reference")
            self.assertIn(str(first),[r["source"] for r in glass[anonymous]["reasons"]])
            self.assertEqual(glass[duplicate]["role"],"duplicate")
            for p in (unknown,other,unrelated):self.assertNotIn(p,glass)
            self.assertNotIn(other,items("北岸"))
            self.assertEqual(items("北岸")[local]["role"],"reference")
            self.assertEqual(items("北岸")[note]["role"],"reference")
            self.assertEqual(items("河口夜航")[shared]["role"],"reference")
            self.assertEqual([p["title"] for p in items("河口夜航")[shared]["sharedWith"]],["Glass-Harbour"])
            self.assertEqual(items("河口夜航")[second]["role"],"reference")
            pid=works["Glass-Harbour"]
            def project_cover():return next(p["cover"] for p in store.list() if p["id"]==pid)
            self.assertIn(Path(project_cover()),{cover,version})
            store.decide(pid,os.path.normcase(project_cover()),"excluded")
            self.assertIn(Path(project_cover()),{cover,version})
            self.assertNotEqual(items("Glass-Harbour")[Path(project_cover())]["decision"],"excluded")
            store.decide(pid,os.path.normcase(shared),"excluded")
            store.decide(pid,os.path.normcase(duplicate),"confirmed")
            store.scan(force=True)
            self.assertEqual(items("Glass-Harbour")[shared]["decision"],"excluded")
            self.assertEqual(items("Glass-Harbour")[duplicate]["decision"],"confirmed")
            self.assertEqual(items("河口夜航")[shared]["role"],"reference")
            self.assertNotIn("sharedWith",items("河口夜航")[shared])
            self.assertEqual(Path(store.directory(pid)),cover.parent)
            self.assertEqual(store.search(str(anonymous))[0]["matchedFile"]["key"],os.path.normcase(anonymous))
