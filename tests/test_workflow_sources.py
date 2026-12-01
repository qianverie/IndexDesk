"""User-saved ComfyUI graphs, exported images and competing producer claims."""
from contextlib import closing
from copy import deepcopy
import csv
import hashlib
import json
import ntpath
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import unittest
import zlib

if "--seed" not in sys.argv:
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from projects import Projects
from workflow_sources import CHOICE, PREFIX, graph_record, input_path

def graph(identity,setting):
    def node(key,kind,widgets,mode=0):
        return {"id":key,"type":kind,"widgets_values":widgets,"mode":mode,
                "inputs":[{"name":"images"}] if kind=="SaveImage" else []}
    return {"id":identity,"nodes":[node(1,"LoadImage",["guide.png"]),node(2,"SaveImage",[setting]),
        node(3,"LoadImage",["unrelated.png"]),node(4,"LoadImage",["muted.png"],2),
        node(5,"LoadImage",["absent.png"])],
        "links":[[1,1,0,2,0,"IMAGE"],[2,4,0,2,1,"IMAGE"],[3,5,0,2,2,"IMAGE"]]}

def png(path,snapshot,kind=b"iTXt",bad_crc=False,prompt=None):
    def chunk(k,data,corrupt=False):
        return struct.pack(">I",len(data))+k+data+struct.pack(">I",zlib.crc32(k+data)^int(corrupt))
    if prompt is None:
        prompt={"1":{"class_type":"LoadImage","inputs":{"image":"guide.png"}},
                "2":{"class_type":"SaveImage","inputs":{"filename_prefix":"Harbour Series","images":["1",0]}}}
    chunks=[chunk(b"IHDR",struct.pack(">IIBBBBB",4,4,8,2,0,0,0)),
            chunk(b"tEXt",b"prompt\0"+json.dumps(prompt).encode())]
    if snapshot is not None:
        raw=json.dumps(snapshot).encode()
        content={b"tEXt":raw,b"iTXt":b"\1\0\0\0"+zlib.compress(raw),b"zTXt":b"\0"+zlib.compress(raw)}[kind]
        chunks.append(chunk(kind,b"workflow\0"+content,bad_crc))
    chunks.extend((chunk(b"IDAT",zlib.compress(b"\0"*52)),chunk(b"IEND",b"")))
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+b"".join(chunks))

def seed(root):
    docs=root/"user/default/workflows"
    out=root/"output"
    for folder in (docs,out/"nested",root/"input",root/"comfy",root/"other"):folder.mkdir(parents=True)
    (root/"folder_paths.py").touch()
    a=graph("170cff3c-194d-47b6-a662-ef7d445e63fc","PRIVATE-SENTINEL")
    b=graph("97cb5d78-23dd-41f5-9582-36bb1bb8a60c","another-setting")
    write=lambda path,v:path.write_text(json.dumps(v),"utf8")
    write(docs/"Blue Studio.json",a)
    write(docs/"Amber Studio.json",b)
    write(root/"other"/"Stray.json",a)
    png(root/"input"/"guide.png",None)
    png(root/"other"/"absent.png",None)
    png(out/"Harbour Series_00001_.png",a)
    png(out/"nested"/"renamed.png",dict(a,id=None),b"zTXt")
    png(out/"conflict.png",dict(b,id=a["id"]),b"tEXt")
    png(out/"unattributed.png",None)
    png(out/"corrupt.png",a,bad_crc=True)
    png(out/"different.png",dict(graph(None,"unseen"),id=None))
    prompt={"1":{"class_type":"LoadImage","inputs":{"image":"guide.png"}},
        "2":{"class_type":"SaveImage","inputs":{"filename_prefix":"nested/Harbour","images":["1",0]}},
        "3":{"class_type":"SaveImage","inputs":{"filename_prefix":"Other","images":["1",0]}}}
    png(out/"nested"/"Harbour_00001_.png",a,prompt=prompt)
    png(out/"ambiguous-branch.png",a,prompt=prompt)
    png(out/"broken-link.png",a,prompt={"2":{"class_type":"SaveImage","inputs":{"images":["missing",0]}}})
    inconsistent={"1":{"class_type":"ImageScale","inputs":{}},
                  "2":{"class_type":"SaveImage","inputs":{"images":["1",0]}}}
    png(out/"inconsistent.png",a,prompt=inconsistent)
    return docs,out

def hashes(root):
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}

class CatalogStub:
    def __init__(self,path):self.data=path
    def connect(self):return sqlite3.connect(self.data/"catalog.sqlite3")

def indexed(base,root):
    store=Projects(CatalogStub(base))
    with closing(store.catalog.connect()) as db,db:
        db.execute("CREATE TABLE files(path PRIMARY KEY,name,extension,area,modified,size)")
        db.execute("CREATE TABLE meta(key PRIMARY KEY,value)")
        db.execute("INSERT INTO meta VALUES('time','test')")
        files=(p for p in root.rglob("*") if p.is_file())
        db.executemany("INSERT INTO files VALUES(?,?,?,'个人目录','2026-11-30',?)",
                       ((str(p),p.name,p.suffix[1:],p.stat().st_size) for p in files))
    store.scan()
    return store

class SourcesTest(unittest.TestCase):
    def test_decisions_survive_restart_and_restore_other_relations(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            base=Path(temp)
            root=base/"Studio"
            docs,out=seed(root)
            before=hashes(root)
            store=indexed(base,root)
            a=PREFIX+ntpath.normcase(docs/"Blue Studio.json")
            b=PREFIX+ntpath.normcase(docs/"Amber Studio.json")
            key=ntpath.normcase(out/"conflict.png")
            def candidates(key):
                with closing(store.connect()) as db:
                    return dict(db.execute("""SELECT project_id,role FROM member
                        WHERE key=? AND project_id GLOB 'workflow|*'""",(key,)))
            self.assertEqual({p["id"] for p in store.list() if p["kind"]=="制作工作流"},{a,b})
            self.assertEqual(candidates(key),{a:"suggested",b:"suggested"})
            self.assertEqual(candidates(ntpath.normcase(out/"nested/renamed.png")),{a:"suggested"})
            self.assertEqual(candidates(ntpath.normcase(out/"inconsistent.png")),{a:"suggested"})
            for name in ("Harbour Series_00001_.png","nested/Harbour_00001_.png"):
                self.assertEqual(candidates(ntpath.normcase(out/name)),{a:"reference"})
            for name in ("unattributed","corrupt","different","ambiguous-branch","broken-link"):
                self.assertEqual(candidates(ntpath.normcase(out/(name+".png"))),{})
            details={Path(r["path"]).name:r for r in store.detail(a)}
            self.assertEqual(details["absent.png"]["present"],0)
            self.assertTrue(details["guide.png"]["present"])
            self.assertNotIn("unrelated.png",details)
            self.assertNotIn("muted.png",details)
            self.assertIn("Amber Studio",details["conflict.png"]["evidence"])
            self.assertIn("Blue Studio",details["conflict.png"]["evidence"])
            self.assertEqual({s["id"] for s in details["conflict.png"]["workflowSources"]},{a,b})
            token=store.review(b,key,"deferred")
            store.undo_review(token)
            token=store.review(a,key,"confirmed")
            self.assertEqual(candidates(key),{a:"manual"})
            store.undo_review(token)
            self.assertEqual(candidates(key),{a:"suggested",b:"suggested"})
            store.review(b,key,"confirmed")
            store=Projects(store.catalog)
            store.scan(True)
            self.assertEqual(candidates(key),{b:"manual"})
            with self.assertRaises(ValueError):store.review(a,key,"confirmed")
            self.assertTrue(store.detach(b,key))
            self.assertEqual(candidates(key),{a:"suggested",b:"suggested"})
            with closing(store.connect()) as db:
                self.assertFalse(db.execute("SELECT 1 FROM parse_cache WHERE instr(refs,'PRIVATE-SENTINEL')").fetchone())
            self.assertEqual(hashes(root),before)
            (docs/"Blue Studio.json").write_text("{}","utf8")
            with self.assertRaisesRegex(ValueError,"来源已变化"):store.review(b,key,"confirmed")
            self.assertEqual(candidates(key),{a:"suggested",b:"suggested"})

    def test_private_nodes_and_ambiguous_graphs(self):
        from workflow_sources import origin_rows
        doc=graph("170cff3c-194d-47b6-a662-ef7d445e63fc","PRIVATE-SENTINEL")
        record=graph_record(doc)
        duplicate=deepcopy(doc)
        duplicate["nodes"].reverse()
        duplicate["nodes"][0]["pos"]=[10,20]
        self.assertEqual(record,graph_record(duplicate))
        docs={str(i):(Path(f"folder{i}/copied.json"),record,"") for i in range(2)}
        rows=origin_rows("export.png",dict(record,runMatched=True),docs)
        self.assertEqual(len(rows),2)
        self.assertTrue(all(r[3]=="suggested" for r in rows))
        for name in ("../../outside.png","C:/file.png","temp.png [temp]","a.png:copy.png"):
            self.assertIsNone(input_path(Path.cwd(),name))

if __name__=="__main__":
    if "--seed" in sys.argv:
        from catalog import APP,Catalog,Everything,Rules
        from library import Library
        profile,root=map(Path,sys.argv[2:4])
        seed(root)
        listing=profile/"workflow.csv"
        with listing.open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f)
            w.writerow(["Filename","Size","Date Modified"])
            for p in root.rglob("*"):
                if p.is_file():w.writerow([str(p),p.stat().st_size,134350000000000000])
        cat=Catalog(profile)
        cat.import_listing(listing,Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
        Library(cat).rebuild(lambda _:None)
        Projects(cat).scan(True)
        (profile/"workflow-hashes.json").write_text(json.dumps(hashes(root)),"utf8")
    else:unittest.main()
