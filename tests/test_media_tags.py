from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import os
import sqlite3
import struct
import sys
import unittest
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from project_media_tags import Container,FIELD_LIMIT,associations,clues,mp4_fields,png_fields,read_clues,sync_media_tags
from projects import Projects,change_clock,distinctive,name_key

def png(title):
    def chunk(kind,value):
        return struct.pack(">I",len(value))+kind+value+struct.pack(">I",zlib.crc32(kind+value))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))+
            chunk(b"tEXt",b"Title\0"+title)+chunk(b"IDAT",zlib.compress(bytes(4)))+chunk(b"IEND",b""))

class MediaTagsTest(unittest.TestCase):
    def test_bounded_local_fields(self):
        data=png(b"Ocean Atlas")
        self.assertEqual(clues(png_fields(Container(BytesIO(data),len(data)))),[["标题","Ocean Atlas"]])
        damaged=data.replace(b"Ocean",b"Badly")
        self.assertFalse(clues(png_fields(Container(BytesIO(damaged),len(damaged)))))
        content=b"Title\0\0"+zlib.compress(b"x"*(FIELD_LIMIT*20))
        kind=b"zTXt"
        huge=data[:33]+struct.pack(">I",len(content))+kind+content+struct.pack(">I",zlib.crc32(kind+content))+data[-12:]
        self.assertFalse(clues(png_fields(Container(BytesIO(huge),len(huge)))))
        for broken in (b"\0\0\0\4moov",b"\0\0\0\1moov"+bytes(8),b"\0\0\0\x50moov"):
            with self.assertRaises(ValueError):list(mp4_fields(Container(BytesIO(broken),len(broken))))
        self.assertFalse(associations(clues([("comment","其他项目：Ocean Atlas")]),{"ocean atlas":"id"}))
        self.assertFalse(associations(clues([("title","Ocean Atlas Backup")]),{"ocean atlas":"id"}))

    def test_fresh_evidence_and_manual_decisions(self):
        with TemporaryDirectory() as root:
            root=Path(root);source=root/"001.png"
            source.write_bytes(png(b"Ocean Atlas"))
            store=Projects(SimpleNamespace(data=root));store.initialize()
            with closing(sqlite3.connect(":memory:")) as raw, closing(store.connect()) as db:
                raw.execute("CREATE TABLE files(path,extension,area,size,modified,path_fold)")
                raw.execute("INSERT INTO files VALUES (?,?,?,?,?,?)",(str(source),"png","test",source.stat().st_size,"same",str(source).lower()))
                with db:
                    db.execute("INSERT INTO project_meta VALUES ('snapshot','first')")
                    for key,title in [("a","Ocean Atlas"),("b","Lunar Books")]:
                        db.execute("INSERT INTO project VALUES (?,?,?,?,'')",(key,title,"候选项目",str(root/(title+".rpp"))))
                def scan(force=True):
                    return sync_media_tags(raw,db,lambda *_:True,lambda t:distinctive(name_key(t)),change_clock,force)
                self.assertTrue(scan())
                first=store.pending_review();key=first["key"]
                self.assertEqual(first["project_id"],"a")
                self.assertFalse(store.for_files([source]))
                store.review("a",key,"deferred")
                before=source.stat()
                source.write_bytes(png(b"Lunar Books"))
                os.utime(source,ns=(before.st_atime_ns,before.st_mtime_ns))
                self.assertEqual(source.stat().st_size,before.st_size)
                with self.assertRaisesRegex(ValueError,"已变化"):store.review("a",key,"confirmed")
                self.assertTrue(scan())
                self.assertEqual(store.review_queue()["deferred"],0)
                self.assertEqual(store.pending_review()["project_id"],"b")
                token=store.review("b",key,"excluded")
                self.assertIsNone(store.pending_review())
                store.undo_review(token)
                token=store.review("b",key,"confirmed")
                self.assertEqual(store.for_files([source])[key]["id"],"b")
                self.assertIsNone(store.pending_review())
                store.undo_review(token)
                self.assertEqual(store.pending_review()["key"],key)
                with patch("project_media_tags.read_clues",side_effect=AssertionError("unchanged scan opened a file")):
                    self.assertFalse(scan(False))
                # A project sharing a title makes the old single result ambiguous.
                with db:db.execute("INSERT INTO project VALUES ('c','Lunar Books','手动项目','','')")
                self.assertTrue(scan(False))
                self.assertIsNone(store.pending_review())
                with db:db.execute("DELETE FROM project WHERE id='c'")
                self.assertTrue(scan(False))
                store.review("b",key,"confirmed")
                raw.execute("DELETE FROM files")
                self.assertTrue(scan())
                self.assertEqual(db.execute("SELECT count(*) FROM media_tag_cache").fetchone()[0],0)
                self.assertEqual(store.for_files([source])[key]["id"],"b")

    def test_interrupted_scan_keeps_results_and_resumes(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            store=Projects(SimpleNamespace(data=root));store.initialize()
            with closing(store.connect()) as db, closing(sqlite3.connect(":memory:")) as raw:
                with db:
                    db.execute("INSERT INTO project VALUES ('a','Atlas Beam','手动项目','','')")
                    db.execute("INSERT INTO project_meta VALUES ('snapshot','indexed')")
                raw.execute("CREATE TABLE files(path,extension,area,size,modified)")
                for i in range(260):
                    p=root/f"{i:03}.png"
                    data=png(b"Atlas Beam" if i in (0,259) else b"no match")
                    p.write_bytes(data)
                    raw.execute("INSERT INTO files VALUES (?,?,?,?,?)",(str(p),"png","用户",len(data),"same"))
                def scan(notify=None):
                    return sync_media_tags(raw,db,lambda *_:True,lambda _:True,change_clock,False,notify)
                def stop_after_first(count,changed):
                    if count and changed:raise InterruptedError()
                with self.assertRaises(InterruptedError):scan(stop_after_first)
                self.assertEqual(store.review_queue()["ready"],1)
                self.assertEqual(db.execute("SELECT count(*) FROM media_tag_cache").fetchone()[0],256)
                with patch("project_media_tags.read_clues",wraps=read_clues) as reader:
                    self.assertTrue(scan())
                    self.assertEqual(reader.call_count,4)
                self.assertEqual(store.review_queue()["ready"],2)

if __name__=="__main__":
    unittest.main()
