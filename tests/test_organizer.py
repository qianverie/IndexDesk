import json
from contextlib import closing
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from organizer import Organizer
from organizer_fs import RecycleItemMissing, physical
from organizer_rules import defaults
from projects import Projects


class Catalog:
    def __init__(self, base):
        self.data=base


class OrganizerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path.home()/"Documents",prefix="IndexDesk-organizer-")
        self.addCleanup(self.temp.cleanup)
        base=Path(self.temp.name)
        self.inbox=base/"收件箱";self.inbox.mkdir()
        self.archive=base/"archive"
        self.projects=Projects(Catalog(base));self.projects.initialize()
        self.org=Organizer(base,None,self.projects)
        self.org.configure({**defaults(),"inboxes":[str(self.inbox)],"archive":str(self.archive),"days":0})

    def file(self,name,data=b"fixture"):
        p=self.inbox/name;p.write_bytes(data)
        return p

    def process(self,action):
        g=next(g for g in self.org.scan(action=="duplicate")["proposals"] if g["action"]==action)
        return self.org.apply(g["id"],[i["id"] for i in self.org.detail(g["id"])])

    def test_move_conflict_resume_and_exact_undo(self):
        p=self.file("下载 甲 [1],a.txt")
        month=time.strftime("%Y-%m")
        folder=self.archive/"文档"/month;folder.mkdir(parents=True)
        (folder/p.name).write_bytes(b"old")
        b=self.process("archive");self.assertEqual(b["done"],1,b)
        target=folder/(p.stem+" (1)"+p.suffix)
        self.assertFalse(p.exists());self.assertEqual(target.read_bytes(),b"fixture")
        p.write_bytes(b"new")
        self.assertTrue(self.org.undo(b["id"])["issues"])
        self.assertEqual(p.read_bytes(),b"new");self.assertTrue(target.exists())
        p.rename(p.with_name("saved.txt"))
        restart=Organizer(self.org.data,None,self.projects)
        self.assertEqual(restart.undo(b["id"])["undone"],1)
        self.assertEqual(restart.undo(b["id"])["undone"],1)
        self.assertEqual(p.read_bytes(),b"fixture")
        self.assertEqual((folder/p.name).read_bytes(),b"old")

    def test_dry_run_protection_dismiss_and_stale(self):
        old=self.file("安全.txt")
        for name in ["便携程序.exe","当前下载.crdownload","游戏.lnk","场景.blend","种子.mp4","种子.torrent"]:
            self.file(name)
        folder=self.inbox/"便携软件";folder.mkdir();(folder/"使用说明.txt").write_text("保留","utf8")
        result=self.org.scan()
        self.assertEqual(result["proposedFiles"],1,result)
        g=result["proposals"][0]
        self.org.dismiss(g["id"]);self.assertFalse(self.org.scan()["proposals"])
        self.org.dismiss();self.org.scan()
        selected=self.org.detail(g["id"])
        old.write_text("刚修改","utf8")
        b=self.org.apply(g["id"],[selected[0]["id"]])
        self.assertTrue(b["issues"]);self.assertFalse(self.archive.exists())

    def test_same_stem_reviews_keep_latest(self):
        for i in range(1,4):
            p=self.file("作品_v"+str(i)+".txt",bytes([i]));os.utime(p,(1000000+i,1000000+i))
        b=self.process("version");self.assertEqual(b["done"],2,b)
        self.assertTrue((self.inbox/"作品_v3.txt").is_file());self.assertEqual(self.org.undo(b["id"])["undone"],2)
        self.assertFalse((self.inbox/"_archive").exists())

    def test_project_link_is_virtual_and_reversible(self):
        p=self.file("星河项目-未命名.png")
        anchor=self.file("实际工程.blend")
        pid=self.projects.create_and_attach("星河项目",str(self.inbox),str(anchor))
        batch=self.process("link");self.assertEqual(batch["done"],1,batch)
        self.assertTrue(p.exists());self.assertTrue(self.projects.owners_for_files([str(p)]))
        result=self.org.scan()
        self.assertEqual(result["protected"],1)
        self.assertEqual(self.org.undo(batch["id"])["undone"],1)
        self.assertFalse(self.projects.owners_for_files([str(p)]))
        self.assertTrue(self.projects.owners_for_files([str(anchor)]))

    def test_duplicate_real_recycle_and_undo(self):
        a=self.file("a.txt");b=self.file("b.txt")
        batch=self.process("duplicate");self.assertEqual(batch["done"],1,batch)
        self.assertNotEqual(a.exists(),b.exists())
        rollback=self.org.undo(batch["id"])
        self.assertEqual(rollback["undone"],1,rollback)
        self.assertEqual(a.read_bytes(),b.read_bytes())

    def test_changed_archive_and_interrupted_journal(self):
        p=self.file("lost.txt")
        batch=self.process("archive")
        dest=next(self.archive.rglob("lost.txt"))
        dest.write_bytes(b"edited")
        self.assertTrue(self.org.undo(batch["id"])["issues"]);self.assertFalse(p.exists())
        with closing(self.org.connect()) as db, db:
            row=db.execute("SELECT id,record FROM operation WHERE batch=?",(batch["id"],)).fetchone()
            op=json.loads(row["record"]);op["state"]="publishing";op.pop("committed",None)
            db.execute("UPDATE operation SET record=? WHERE id=?",(json.dumps(op),row["id"]))
        self.assertTrue(Organizer(self.org.data).undo(batch["id"])["issues"])
        self.assertEqual(dest.read_bytes(),b"edited")

    def test_real_cross_volume_with_additional_stream(self):
        other=next((Path(x+":/") for x in "DEF" if Path(x+":/").is_dir() and Path(x+":/").stat().st_dev!=self.inbox.stat().st_dev),None)
        if not other:self.skipTest("needs a second local volume")
        with tempfile.TemporaryDirectory(dir=other,prefix="IndexDesk-organizer-fixture-") as target:
            self.org.configure({**self.org.config(),"archive":target})
            p=self.file("跨盘.txt");Path(str(p)+":Zone.Identifier").write_bytes(b"[ZoneTransfer]\r\nZoneId=3")
            batch=self.process("archive");self.assertEqual(batch["done"],1,batch)
            copy=next(Path(target).rglob(p.name))
            self.assertFalse(p.exists());self.assertEqual(copy.read_bytes(),b"fixture")
            self.assertIn(b"ZoneId=3",Path(str(copy)+":Zone.Identifier").read_bytes())
            result=self.org.undo(batch["id"]);self.assertEqual(result["undone"],1,result)
            self.assertFalse(copy.exists());self.assertEqual(p.read_bytes(),b"fixture")

    def test_indices_fallback_and_config_guards(self):
        self.file("文件 [#],测试.txt")
        class Offline:
            def inbox_files(self, root):raise RuntimeError("offline")
        self.org.source=Offline()
        self.assertEqual(self.org.scan()["sources"],["本机目录"])
        with self.assertRaises(ValueError):self.org.configure({**self.org.config(),"archive":str(self.inbox/"归档")})
        with self.assertRaises(ValueError):self.org.configure({**self.org.config(),"mapping":{"图片":".."}})

    def test_cross_volume_undo_after_bin_entry_is_missing(self):
        other=next((Path(x+":/") for x in "DEF" if Path(x+":/").is_dir() and Path(x+":/").stat().st_dev!=self.inbox.stat().st_dev),None)
        if not other:self.skipTest("needs a second local volume")
        with tempfile.TemporaryDirectory(dir=other,prefix="IndexDesk-organizer-recovery-") as target:
            self.org.configure({**self.org.config(),"archive":target})
            p=self.file("恢复.txt")
            b=self.process("archive");self.assertEqual(b["done"],1,b)
            with patch("organizer.restore_bin",side_effect=RecycleItemMissing("unavailable")):
                r=self.org.undo(b["id"])
            self.assertEqual(r["undone"],1,r);self.assertEqual(p.read_bytes(),b"fixture")
            self.assertFalse(list(Path(target).rglob(p.name)))

    def test_long_path_and_lock(self):
        from cleanup import metadata_handle
        nested=self.inbox/("根"*105)/("盒"*70)
        nested.mkdir(parents=True)
        self.org.configure({**self.org.config(),"inboxes":[str(nested)]})
        p=nested/("长"*58+".txt");physical(p).write_bytes(b"fixture")
        self.addCleanup(physical(p).unlink,missing_ok=True)
        self.assertGreater(len(str(p)),260)
        with metadata_handle(p,exclusive=True):
            b=self.process("archive")
            self.assertTrue(b["issues"]);self.assertTrue(physical(p).exists())
        b=self.process("archive");self.assertEqual(b["done"],1,b)
        self.assertEqual(self.org.undo(b["id"])["undone"],1)

    def test_same_sampling_bytes_are_insufficient(self):
        edge=b"A"*65536
        self.file("前后相同1.txt",edge+b"B"+edge)
        self.file("前后相同2.txt",edge+b"C"+edge)
        self.assertFalse(any(g["action"]=="duplicate" for g in self.org.scan(True)["proposals"]))

    def test_restart_after_rename_before_commit(self):
        p=self.file("中断.txt")
        original=self.org.save
        class Interrupted(BaseException):pass
        def cut(op,state=None):
            if state=="done":raise Interrupted()
            return original(op,state)
        with patch.object(self.org,"save",side_effect=cut),self.assertRaises(Interrupted):
            self.process("archive")
        self.assertFalse(p.exists())
        reopened=Organizer(self.org.data)
        batch=reopened.history()[0];self.assertTrue(batch["undoable"])
        self.assertEqual(reopened.undo(batch["id"])["undone"],1)
        self.assertEqual(p.read_bytes(),b"fixture")

    def test_failure_before_retiring_original(self):
        p=self.file("untouched.txt")
        a=self.file("copy.txt")
        with patch("organizer.recycle",side_effect=OSError("Shell offline")):
            batch=self.process("duplicate")
        self.assertTrue(batch["issues"])
        result=self.org.undo(batch["id"]);self.assertEqual(result["undone"],1,result)
        self.assertEqual(a.read_bytes(),p.read_bytes())
