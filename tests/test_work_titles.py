"""Match the declared work, the original file and its owner across changes to a catalog."""
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
import ntpath
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from library import Library,LibraryFilter,SCHEMA_VERSION
from projects import MODEL_BUFFER, Projects
from web_assets import web_declarations


class WorkTitles(unittest.TestCase):
    def test_filename_evidence_ties_and_sort_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            home=Path(directory)
            catalog=SimpleNamespace(data=home)
            store=Projects(catalog)
            store.initialize()
            lib=Library(catalog)
            paths={label:str(home/label/"scene.png") for label in
                   ("manual","reference","confirmed","dependency","excluded","missing","guessed","loose")}
            # A better lexical match outranks a project filename with a longer suffix.
            paths["long"]=str(home/"project"/"scene-extra.png")
            with closing(lib.connect()) as db,db:
                db.execute("INSERT INTO library_meta VALUES('schema',?)",(SCHEMA_VERSION,))
                db.execute("CREATE TABLE entries(key PRIMARY KEY,name,kind,category,extension,path,target,preview,area,size,modified,searchable)")
                for size,path in enumerate(paths.values(),1):
                    db.execute("INSERT INTO entries VALUES(?,?,'文件','图片','png',?,'','','',?,?,?)",
                               ("file:"+ntpath.normcase(path),Path(path).name,path,size,str(2050+size),ntpath.normcase(path)))
            with closing(store.connect()) as db,db:
                for pid in ("A","B"):
                    db.execute("INSERT INTO project VALUES(?,?,?,?,'')",(pid,"项目"+pid,"代码项目",str(home/pid)))
                for which,role,reason,present in (
                        ("manual","manual","",1),("reference","reference","图片",1),("long","reference","图片",1),
                        ("confirmed","duplicate","同内容",1),("dependency","reference",MODEL_BUFFER,1),
                        ("excluded","reference","图片",1),("missing","reference","图片",0),
                        ("guessed","suggested","同目录",1)):
                    path=paths[which]
                    db.execute("INSERT INTO member VALUES(?,?,?,?,?,?,?)",("A",ntpath.normcase(path),path,role,reason,"source",present))
                key=ntpath.normcase(paths["reference"])
                db.execute("INSERT INTO member VALUES('B',?,?,'reference','图片','source',1)",(key,paths["reference"]))
                db.executemany("INSERT INTO decision VALUES('A',?,?)",
                               [(ntpath.normcase(paths[k]),v) for k,v in (("excluded","excluded"),("confirmed","confirmed"))])
            regular=LibraryFilter(text="scene",relevance=True,type_first=True)
            def ranked(filters):
                return [e.path for e in lib.page(filters,0,60)[2]]
            results=ranked(regular)
            self.assertEqual(set(results[:3]),{paths[k] for k in ("manual","reference","confirmed")})
            self.assertEqual(results[-1],paths["long"])
            data=regular.with_project_matches(home)
            self.assertEqual(dict(data.project_files)["file:"+key],("项目A","项目B"))
            self.assertEqual(ranked(LibraryFilter(text="scene",order="从大到小")),list(reversed(paths.values())))
            self.assertEqual(ranked(LibraryFilter(text='"'+paths["guessed"]+'"',relevance=True,type_first=True)),[paths["guessed"]])
            # A fresh filter must pick up either owner's decision without a rescan.
            store.decide("A",key,"excluded")
            self.assertEqual(dict(regular.with_project_matches(home).project_files)["file:"+key],("项目B",))
            store.decide("B",key,"excluded")
            self.assertNotIn("file:"+key,dict(regular.with_project_matches(home).project_files))
            store.decide("A",key,"")
            self.assertIn(paths["reference"],ranked(regular)[:3])

    def test_only_names_on_the_same_literal_record(self):
        script="""const scenes=[
        {title:'夜航',author:'旅人',src:'a.png'},{name:'日出',src:'b.png'},
        {title:'旧',...other,src:'c.png'},{title:'未用',src:getPath()},
        {title:'旧',title:getName(),src:'d.png'},
        {titles:{zh:'雨站',en:'Rain',credits:'作者'},poster:'cover.png'},
        {title:'另一个标题',src:'a.png'}];"""
        self.assertEqual(web_declarations("js",script)["titles"],{
            "a.png":["另一个标题","夜航"],"b.png":["日出"],"cover.png":["Rain","雨站"]})
        inline="<script>"+script+"</script><script>const a=[{name:'初雪',image:'a.png'}]</script>"
        self.assertEqual(set(web_declarations("html",inline)["titles"]["a.png"]),{"另一个标题","夜航","初雪"})

    def test_changed_removed_shared_or_excluded(self):
        with tempfile.TemporaryDirectory(dir=Path.home()/"Documents") as directory:
            base=Path(directory)
            def put(rel, data):
                p=base/rel
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text(data,"utf8")
                return p
            owners=("Alpha","Beta")
            labels="星夜漫游"
            members=[]
            for name in owners:
                put(name+"/.git/HEAD","ref: refs/heads/main")
                put(name+"/index.html","<script src='catalog.js'></script>")
                put(name+"/catalog.js","const a=[{name:'星夜漫游',src:'01.webp'}]")
                members.append(put(name+"/01.webp",name))
            originals=[p.read_bytes() for p in members]
            catalog=SimpleNamespace(data=base,connect=lambda:sqlite3.connect(base/"catalog.sqlite3"))
            files=[p for p in base.rglob("*") if p.is_file()]
            with closing(catalog.connect()) as db,db:
                db.execute("CREATE TABLE meta(key PRIMARY KEY,value)")
                db.execute("INSERT INTO meta VALUES('time','first')")
                db.execute("CREATE TABLE files(path PRIMARY KEY,name,extension,area,modified,size)")
                db.executemany("INSERT INTO files VALUES(?,?,?,'个人目录','2026-11-30',?)",
                               [(str(p),p.name,p.suffix[1:],p.stat().st_size) for p in files])
            store=Projects(catalog)
            store.scan()
            lib=Library(catalog)
            with closing(lib.connect()) as db,db:
                db.execute("INSERT INTO library_meta VALUES('schema',?)",(SCHEMA_VERSION,))
                db.execute("CREATE TABLE entries(key PRIMARY KEY,name,kind,category,extension,path,target,preview,area,size,modified,searchable)")
                db.executemany("INSERT INTO entries VALUES(?,?,'文件','图片','webp',?,'','','个人目录',1,'',?)",
                               [("file:"+ntpath.normcase(p),p.name,str(p),str(p).lower()) for p in members])
                db.execute("CREATE VIRTUAL TABLE search_trigrams USING fts5(searchable,tokenize='trigram')")
                db.execute("INSERT INTO search_trigrams(rowid,searchable) SELECT rowid,searchable FROM entries")
            def found(query,**filters):
                opts=LibraryFilter(text=query,relevance=True,type_first=True,**filters)
                return {Path(e.path) for e in lib.page(opts,0,60)[2]}
            self.assertEqual(found(labels),set(members))
            self.assertEqual(found("星夜"),set(members))
            self.assertEqual(found("Alpha "+labels),{members[0]})
            for opts in ({"extension":"mp4"},{"hidden":("图片",)},{"kind":"应用"}):
                self.assertFalse(found(labels,**opts))
            first=next(p for p in store.search(labels) if p["title"]=="Alpha")
            key=first["matchedFile"]["key"]
            store.decide(first["id"],key,"excluded")
            self.assertEqual(found(labels),{members[1]})
            store.decide(first["id"],key,"")
            put("Alpha/catalog.js","const a=[{name:'白昼启程',src:'01.webp'}]")
            put("Beta/index.html","<h1>星夜漫游</h1>")
            store.scan(True)
            self.assertFalse(found(labels))
            self.assertFalse(store.search(labels))
            self.assertEqual(found("白昼启程"),{members[0]})
            self.assertEqual([p.read_bytes() for p in members],originals)


if __name__=="__main__":
    unittest.main()
