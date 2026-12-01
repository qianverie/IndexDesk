from contextlib import closing
import hashlib
import ntpath
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET

from test_workflow_sources import indexed
from kdenlive_media import FULL_LIMIT, clip_records, editor_hash


def write_project(path, clips, root=None):
    doc = ET.Element("mlt", {"producer": "main_bin", "root": str(root or path.parent)})
    media = ET.SubElement(doc, "playlist", {"id": "main_bin"})
    for i, (fields, used) in enumerate(clips):
        node = ET.SubElement(doc, "chain", {"id": str(i)})
        for name, value in fields.items():
            ET.SubElement(node, "property", {"name": name}).text = str(value)
        if used:
            ET.SubElement(media, "entry", {"producer": str(i)})
    ET.ElementTree(doc).write(path, encoding="utf-8", xml_declaration=True)


def clip(name, data):
    signature = data if len(data) <= FULL_LIMIT else data[:1_000_000]+data[-1_000_000:]
    return {"resource": name, "mlt_service": "avformat", "kdenlive:file_size": len(data),
            "kdenlive:file_hash": hashlib.md5(signature).hexdigest()}


class EditorMediaTest(unittest.TestCase):
    def test_bin_records_and_proxy_source(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)/"编辑.kdenlive"
            source = clip("proxy.mov", b"picture")
            source.update({"kdenlive:proxy":"proxy.mov","kdenlive:originalurl":"原片/001.mp4"})
            write_project(project, [(source,True),(clip("未采用.mp4",b"unused"),False),
                (dict(source,mlt_service="color"),True),(clip("https://server/001.mp4",b"a"),True),
                (clip(r"\\server\share\a.mp4",b"b"),True),(clip("C:/视频/002.mp4",b"c"),True)])
            self.assertEqual({r[0] for r in clip_records(str(project))},{"原片/001.mp4","C:/视频/002.mp4"})
            project.write_bytes(b"<!DOCTYPE mlt><mlt/>")
            self.assertEqual(clip_records(str(project)),[])

    def test_content_recovery_review_and_changes(self):
        with tempfile.TemporaryDirectory(dir=Path.home()/"Documents") as temp:
            base = Path(temp)
            root = base/"资料"
            work = root/"剪辑"; incoming = root/"收到"
            work.mkdir(parents=True); incoming.mkdir()
            project = work/"临海预告.kdenlive"
            one = incoming/"0001.mp4"; two=incoming/"0002.mp4"; wrong=incoming/"0003.mp4"
            one.write_bytes(b"a"*123); two.write_bytes(b"b"*123); wrong.write_bytes(b"x"*123)
            valid=work/"声音.wav";valid.write_bytes(b"sound")
            overwritten=work/"旧片.mp4";overwritten.write_bytes(b"z"*123)
            large=incoming/"0004.mp4"; large.write_bytes(b"L"*(FULL_LIMIT+32))
            colliding=large.read_bytes()[:1_000_000]+b"x"*32+large.read_bytes()[-1_000_000:]
            records=[(clip("旧片.mp4",one.read_bytes()),True),(clip("别处/2.mp4",two.read_bytes()),True),
                     (clip("声音.wav",valid.read_bytes()),True),(clip("长片.mp4",colliding),True)]
            write_project(project,records)
            store=indexed(base,root)
            pid=next(p["id"] for p in store.list() if p["title"]=="临海预告")
            def rows():
                with closing(store.connect()) as db:
                    return {(Path(p).name,role,present) for p,role,present in db.execute(
                        "SELECT path,role,present FROM member WHERE project_id=?",(pid,))}
            members=rows()
            for name in (one.name,two.name):self.assertIn((name,"suggested",1),members)
            self.assertIn((valid.name,"reference",1),members)
            self.assertIn((overwritten.name,"reference",0),members)
            self.assertNotIn((wrong.name,"suggested",1),members)
            self.assertNotIn((large.name,"suggested",1),members)
            self.assertEqual(editor_hash(str(large),len(colliding)),records[-1][0]["kdenlive:file_hash"])
            self.assertIn(pid,[p["id"] for p in store.search(one.name)])
            two.write_bytes(wrong.read_bytes())
            with self.assertRaisesRegex(ValueError,"已变化"):store.decide(pid,ntpath.normcase(two),"confirmed")
            write_project(project,records[1:])
            with self.assertRaisesRegex(ValueError,"已变化"):store.decide(pid,ntpath.normcase(one),"confirmed")
            write_project(project,records)
            store.decide(pid,ntpath.normcase(one),"confirmed")
            store.scan(force=True)
            self.assertIn((one.name,"manual",1),rows())
            self.assertNotIn((two.name,"suggested",1),rows())

    def test_relatives_use_saved_root_and_large_previously_seen_original(self):
        with tempfile.TemporaryDirectory(dir=Path.home()/"Documents") as temp:
            base=Path(temp);root=base/"资料";root.mkdir()
            folder=root/"旧目录";folder.mkdir()
            source=folder/"clip.mpg";source.write_bytes(b"k"*(FULL_LIMIT+100))
            data=source.read_bytes()
            project=root/"航拍复核.kdenlive";write_project(project,[(clip("clip.mpg",data),True)],folder)
            store=indexed(base,root)
            pid=next(p["id"] for p in store.list() if p["title"]=="航拍复核")
            new=root/"0019.mpg";source.rename(new)
            with closing(store.catalog.connect()) as db,db:
                db.execute("UPDATE files SET path=?,name=? WHERE path=?",(str(new),new.name,str(source)))
            store.scan(force=True)
            store.scan(force=True)
            with closing(store.connect()) as db:
                self.assertIsNotNone(db.execute("SELECT 1 FROM member WHERE project_id=? AND key=? AND role='recovered'",
                    (pid,ntpath.normcase(new))).fetchone())
            replacement=clip("clip.mpg",b"r"*len(data))
            write_project(project,[(replacement,True)],folder)
            with self.assertRaisesRegex(ValueError,"已变化"):
                store.decide(pid,ntpath.normcase(new),"confirmed")
            store.scan(force=True)
            with closing(store.connect()) as db:
                self.assertIsNone(db.execute("SELECT 1 FROM member WHERE project_id=? AND key=? AND role='recovered'",
                    (pid,ntpath.normcase(new))).fetchone())
