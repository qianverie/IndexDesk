"""Verify local creative ownership, ambiguous records, and durable human choices."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from projects import Projects

class Catalog:
    def __init__(self,data):
        self.data=data

    def connect(self):
        return sqlite3.connect(self.data/"catalog.sqlite3")


class CreativeWorkTest(unittest.TestCase):
    def test_revision_evidence_and_human_corrections(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
            base=Path(tmp)
            catalog=Catalog(base)
            def put(name,content):
                path=base/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(content,"utf8")
                return path
            words="A thousand wings flew over the mountain\nEach silent bell carried into morning\nThe distant field glittered under frost"
            unrelated="Candles gleam along a boulevard\nThe last train brings summer into town\nWindows close above the market"
            def recording(folder,lyric):
                put(folder+"/lyrics.txt",lyric)
                put(folder+"/style.txt","Soft orchestral strings")
                return put(folder+"/session.json",'{"results":[{"duration":"3:20","song":"/song/12345678"}]}')
            base_work="Birds at Night"
            record=recording(base_work,words)
            revision=recording(base_work+"/Alternate",words+"\nOne more refrain")
            subrevision=recording(base_work+"/Alternate/Live",words+"\nAnother performance")
            other=recording(base_work+"/Unrelated session",unrelated)
            false_note=recording("Scratchpad",unrelated)
            false_note.write_text('{"status":"draft","results":[{"song":123}]}',"utf8")
            unknown=put(base_work+"/Alternate/IMG_0001.png","test image")
            excluded=put(base_work+"/Alternate/002.png","test alternate")
            clutter=put(base_work+"/Alternate/receipt.pdf","receipt")
            result=put(base_work+"/Alternate/generation result.png","distinct synthetic result")
            with closing(catalog.connect()) as db,db:
                db.execute("CREATE TABLE meta(key PRIMARY KEY,value)")
                db.execute("INSERT INTO meta VALUES('time','first')")
                db.execute("CREATE TABLE files(path PRIMARY KEY,name,extension,area,modified,size)")
                for path in base.rglob("*"):
                    if path.is_file() and path.suffix!=".sqlite3":
                        db.execute("INSERT INTO files VALUES(?,?,?,'个人目录','2026-11-30',?)",
                            (str(path),path.name,path.suffix[1:],path.stat().st_size))
            store=Projects(catalog)
            store.scan()
            known={Path(p["anchor"]):p["id"] for p in store.list()}
            self.assertEqual(set(known),{record.parent,other.parent})
            pid=known[record.parent]
            self.assertEqual(Path(store.directory(pid)),record.parent)
            items={Path(m["path"]):m for m in store.detail(pid)}
            for p in (record,revision,subrevision,result):
                self.assertEqual(items[p]["role"],"reference")
            self.assertNotIn(other,items)
            self.assertNotIn(clutter,items)
            for p in (unknown,excluded):
                self.assertEqual(items[p]["role"],"folder")
                self.assertNotIn(str(p).lower(),store.for_files([str(p)]))
            self.assertEqual(store.for_files([str(result)])[str(result).lower()]["id"],pid)
            store.decide(pid,str(unknown).lower(),"confirmed")
            store.decide(pid,str(excluded).lower(),"excluded")
            store.scan(force=True)
            self.assertEqual(store.for_files([str(unknown)])[str(unknown).lower()]["id"],pid)
            items={Path(m["path"]):m for m in store.detail(pid)}
            self.assertEqual(items[excluded]["decision"],"excluded")
            self.assertEqual(store.search(str(result))[0]["matchedFile"]["key"],str(result).lower())
            self.assertEqual(excluded.read_text("utf8"),"test alternate")

    def test_generic_transcript_in_two_formats_and_disconnected_work(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
            from creative_projects import discover_creative
            from projects import ANONYMOUS_MEDIA,index_timestamp
            base=Path(tmp)
            with sqlite3.connect(":memory:") as db:
                db.execute("CREATE TABLE files(path,name,extension,area,modified)")
                def put(folder,name,content):
                    path=base/folder/name
                    path.parent.mkdir(parents=True,exist_ok=True)
                    path.write_text(content,"utf8")
                    db.execute("INSERT INTO files VALUES(?,?,?,'个人目录','2026-11-30')",(str(path),name,path.suffix[1:]))
                    return path
                lines=["People gathered at the harbour","The weather changed overnight","A yellow kite lifted above the cliff"]
                different=["Cooking time depends on the ingredients","Wash the carrots in fresh water","Leave the soup to cool on a rack"]
                def caption(lines):
                    return "\n\n".join(f"{i}\n00:00:0{i},000 --> 00:00:0{i+1},000\n{line}" for i,line in enumerate(lines,1))
                transcript=put("Field Report","notes.txt","\n".join(lines))
                srt=put("Field Report","0001.srt",caption(lines))
                vtt=put("Field Report","0002.vtt","WEBVTT\n\n"+caption(lines).replace(",","."))
                put("Field Report","map.txt","\n".join(different))
                put("Mixed","a.txt","\n".join(lines))
                put("Mixed","b.txt","\n".join(different))
                put("Mixed","a.srt",caption(lines))
                put("Mixed","b.srt",caption(different))
                put("Unrelated export","original.txt","\n".join(lines))
                put("Unrelated export","0001.srt","1\n00:01:00,000 --> 00:02:00,000\n"+"\n".join(lines))
                projects,members=discover_creative(db,Projects._eligible,[],ANONYMOUS_MEDIA,index_timestamp)
                self.assertEqual([p[1] for p in projects],["Field Report"])
                self.assertEqual({Path(m[2]) for m in members if m[3]=="reference"},{transcript,srt,vtt})
