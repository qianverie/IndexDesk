import json
from contextlib import closing
import os
from pathlib import Path
import subprocess
from subprocess import TimeoutExpired
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from organizer import Organizer
from organizer_fs import RecycleItemMissing, locked_rename, physical, restore_bin, stamp
from organizer_rules import defaults
from projects import Projects
import organizer_win32 as win32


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

    def operations(self,batch):
        with closing(self.org.connect()) as db:
            return [json.loads(row[0]) for row in db.execute("SELECT record FROM operation WHERE batch=? ORDER BY rowid",(batch,))]

    def cross_fixture(self):
        vault = self.inbox.parent / "mock-shell"
        vault.mkdir()
        def recycle(path, *, verify):
            verify()
            Path(path).rename(vault / Path(path).name)
        self.enterContext(patch("organizer.recycle", side_effect=recycle))
        self.enterContext(patch("organizer.restore_bin", side_effect=RecycleItemMissing("fixture")))
        self.enterContext(patch("organizer.same_volume", return_value=False))

    def test_protected_ntfs_copy_and_restore_dacl_before_bytes(self):
        self.cross_fixture()
        src = self.file("restricted.txt")
        subprocess.run(["icacls", str(src), "/inheritance:r", "/grant:r", os.environ["USERNAME"] + ":F"],
                       check=True, capture_output=True)
        with win32.metadata_handle(src,add_member=win32.READ_CONTROL) as h, win32.security(h) as (_, expected, protected):
            self.assertTrue(protected)
        initial = []
        def check_creation(handle, acl):
            with win32.security(handle) as (_, digest, protected):
                self.assertTrue(protected)
                self.assertNotEqual(digest, expected)  # protected owner-only creation descriptor
            initial.append(True)
            win32.install_dacl(handle, acl)
        with patch("organizer_fs.install_dacl", side_effect=check_creation):
            batch = self.process("archive")
            self.assertEqual(batch["done"], 1, batch)
            op = self.operations(batch["id"])[0]
            with win32.metadata_handle(Path(op["final"]),add_member=win32.READ_CONTROL) as h:
                win32.verify_copy_dacl(h, expected)
            # The fallback restore cannot copy bytes to a destination without ACL support.
            with patch("organizer_fs.require_dacl_volume", side_effect=ValueError("no persistent ACLs")):
                result = Organizer(self.org.data, None, self.projects).undo(batch["id"])
            self.assertTrue(result["undoable"])
            self.assertFalse(src.exists())
            self.assertTrue(Path(op["final"]).exists())
            self.assertFalse(Organizer(self.org.data, None, self.projects).undo(batch["id"])["undoable"])
        self.assertEqual(len(initial), 2)
        self.assertEqual(src.read_bytes(), b"fixture")
        with win32.metadata_handle(src,add_member=win32.READ_CONTROL) as h:
            win32.verify_copy_dacl(h, expected)

    def test_copy_permission_failures_keep_source_and_support_retry(self):
        self.cross_fixture()
        src = self.file("copy.txt")
        for function in ("require_dacl_volume", "install_dacl", "verify_copy_dacl"):
            with self.subTest(function=function):
                with patch("organizer_fs." + function, side_effect=ValueError(function)):
                    batch = self.process("archive")
                self.assertEqual(batch["done"], 0)
                op = self.operations(batch["id"])[0]
                self.assertIn(function, op["error"])
                self.assertEqual(src.read_bytes(), b"fixture")
                tmp = Path(op["temporary"])
                if tmp.exists():
                    self.assertEqual(tmp.read_bytes(), b"")
                self.assertFalse(Organizer(self.org.data,None,self.projects).undo(batch["id"])["undoable"])
                self.assertFalse(tmp.exists())
        self.assertEqual(self.process("archive")["done"], 1)

    def test_interrupted_copy_requires_original_online_volume_even_when_temp_absent(self):
        self.cross_fixture()
        src = self.file("offline.txt")
        with patch("organizer_fs.shutil.copyfileobj", side_effect=SystemExit("interrupted")), self.assertRaises(SystemExit):
            self.process("archive")
        batch = self.org.history()[0]["id"]
        op = self.operations(batch)[0]
        tmp = Path(op["temporary"])
        detached = tmp.rename(tmp.with_name("detached"))
        for missing in (True, False):
            def volume(path):
                if path == tmp.parent:
                    if missing:
                        raise OSError("drive offline")
                    return ["replacement", op["targetVolume"][1]]
                return win32.volume_id(path)
            with patch("organizer.volume_id", side_effect=volume):
                result = Organizer(self.org.data,None,self.projects).undo(batch)
            self.assertTrue(result["undoable"])
            self.assertEqual(self.operations(batch)[0]["state"], "cleanup_pending")
            self.assertTrue(detached.exists())
        detached.rename(tmp)
        self.assertFalse(Organizer(self.org.data,None,self.projects).undo(batch)["undoable"])
        self.assertFalse(tmp.exists())
        self.assertEqual(src.read_bytes(), b"fixture")

    def test_interrupted_publish_collision_cleans_only_owned_temporary(self):
        self.cross_fixture()
        src = self.file("race-cross.txt")
        def occupy(source, target, signature, **kwargs):
            target.write_bytes(b"external")
            raise SystemExit("between intent and no-overwrite publication")
        with patch("organizer.locked_rename", side_effect=occupy), self.assertRaises(SystemExit):
            self.process("archive")
        batch = self.org.history()[0]["id"]
        op = self.operations(batch)[0]
        self.assertEqual(op["state"], "publishing")
        tmp = Path(op["temporary"])
        reopened = Organizer(self.org.data,None,self.projects)
        recycle = reopened.recycle_verified
        def stop_after_cleanup(*args, **kwargs):
            recycle(*args, **kwargs)
            raise SystemExit("before final journal write")
        with patch.object(reopened, "recycle_verified", side_effect=stop_after_cleanup), self.assertRaises(SystemExit):
            reopened.undo(batch)
        self.assertFalse(tmp.exists())
        self.assertFalse(Organizer(self.org.data,None,self.projects).undo(batch)["undoable"])
        self.assertEqual(Path(op["final"]).read_bytes(), b"external")
        self.assertEqual(src.read_bytes(), b"fixture")

    def test_installer_waiting_period_confirmation_and_batch_undo(self):
        old=[self.file("releases.exe",b"setup"),self.file("driver.msi",b"driver")]
        for path in old:
            os.utime(path,(time.time()-8*86400,)*2)
        fresh=self.file("new.msi",b"waiting")
        preview=self.org.scan()
        self.assertEqual([(g["action"],g["count"]) for g in preview["proposals"]],[("installer",2)])
        self.assertTrue(all(p.exists() for p in (*old,fresh)))
        batch=self.process("installer")
        self.assertEqual(batch["done"],2,batch)
        self.assertEqual(batch["recycledBytes"],11)
        self.assertTrue(fresh.exists())
        self.assertTrue(all(not p.exists() for p in old))
        self.assertEqual(self.org.undo(batch["id"])["undone"],2)
        self.assertEqual([p.read_bytes() for p in old],[b"setup",b"driver"])

    def test_project_assets_move_and_undo_without_overwriting(self):
        root=self.inbox.parent/"project";root.mkdir()
        anchor=root/"scene.blend";anchor.write_bytes(b"original project")
        self.projects.create_and_attach("星河工程",str(root),str(anchor))
        (root/".git").mkdir()
        asset_dir=root/"素材";asset_dir.mkdir()
        shots=[self.file("星河工程-原图.png",b"shot"),self.file("星河工程-标记.png",b"markers")]
        existing=asset_dir/shots[0].name
        existing.write_bytes(b"existing")
        with self.assertRaises(ValueError):
            self.org.configure({**self.org.config(),"assetDirectory":"../.."})
        self.org.configure({**self.org.config(),"assetDirectory":"素材"})
        batch=self.process("asset")
        self.assertEqual(batch["done"],2,batch)
        moved=asset_dir/(shots[0].stem+" (1).png")
        self.assertEqual(moved.read_bytes(),b"shot")
        self.assertEqual((asset_dir/shots[1].name).read_bytes(),b"markers")
        self.assertTrue(all(not p.exists() for p in shots))
        self.assertEqual(self.org.undo(batch["id"])["undone"],2)
        self.assertEqual([p.read_bytes() for p in shots],[b"shot",b"markers"])
        self.assertEqual(list(asset_dir.iterdir()),[existing])
        self.assertEqual(existing.read_bytes(),b"existing")
        self.assertEqual(anchor.read_bytes(),b"original project")

    def test_runtime_name_collision_records_each_candidate_before_retry(self):
        path=self.file("race.txt")
        attempts=[]
        def take_first_candidate(src,target,sig):
            with closing(self.org.connect()) as db:
                record=json.loads(db.execute("SELECT record FROM operation").fetchone()[0])
            self.assertEqual(record["final"],str(target))
            attempts.append(target)
            if len(attempts)==1:
                target.write_bytes(b"external")
            return locked_rename(src,target,sig)
        with patch("organizer.locked_rename",side_effect=take_first_candidate):
            batch=self.process("archive")
        self.assertEqual(batch["done"],1,batch)
        self.assertEqual([p.name for p in attempts],["race.txt","race (1).txt"])
        self.assertEqual([p.read_bytes() for p in attempts],[b"external",b"fixture"])
        self.assertEqual(self.org.undo(batch["id"])["undone"],1)
        self.assertEqual(path.read_bytes(),b"fixture")
        self.assertEqual(attempts[0].read_bytes(),b"external")

    def test_exclusive_temp_identity_precedes_copy_and_supports_restart(self):
        path=self.file("partial.txt")
        def stop_copy(source,output):
            with closing(self.org.connect()) as db:
                op=json.loads(db.execute("SELECT record FROM operation").fetchone()[0])
            tmp=Path(op["temporary"])
            self.assertEqual(op["temporaryId"],stamp(tmp)[:2])
            self.assertEqual(tmp.stat().st_size,0)
            output.write(source.read(3))
            raise OSError("simulated interruption")
        with patch("organizer.same_volume",return_value=False),patch("organizer_fs.shutil.copyfileobj",side_effect=stop_copy):
            batch=self.process("archive")
        tmp=Path(self.operations(batch["id"])[0]["temporary"])
        self.assertEqual(tmp.read_bytes(),b"fix")
        reopened=Organizer(self.org.data,None,self.projects)
        result=reopened.undo(batch["id"])
        self.assertEqual(result["undone"],1,result)
        self.assertFalse(tmp.exists())
        self.assertEqual(path.read_bytes(),b"fixture")

    def test_cross_volume_branch_restores_original_before_missing_archive_cleanup(self):
        path=self.file("missing destination.txt")
        Path(str(path)+":Zone.Identifier").write_bytes(b"zone sample")
        with patch("organizer.same_volume",return_value=False):
            batch=self.process("archive")
        self.assertEqual(batch["done"],1,batch)
        dest=Path(self.operations(batch["id"])[0]["final"])
        self.assertEqual(Path(str(dest)+":Zone.Identifier").read_bytes(),b"zone sample")
        offline=dest.with_name("offline-sample.txt")
        dest.rename(offline)
        first=self.org.undo(batch["id"])
        self.assertEqual(first["undone"],1,first)
        self.assertTrue(first["undoable"])
        self.assertEqual(self.operations(batch["id"])[0]["state"],"cleanup_pending")
        self.assertEqual(path.read_bytes(),b"fixture")
        self.assertEqual(Path(str(path)+":Zone.Identifier").read_bytes(),b"zone sample")
        offline.rename(dest)
        result=self.org.undo(batch["id"])
        self.assertFalse(result["undoable"],result)
        self.assertFalse(dest.exists())

    def test_restore_timeout_rechecks_staged_file_and_continues_batch(self):
        paths=[self.file(name,b"installer") for name in ("a.exe","b.exe","c.exe")]
        self.org.configure({**self.org.config(),"installerDays":0})
        batch=self.process("installer")
        self.assertEqual(batch["done"],3,batch)
        parks={Path(op["path"]):Path(op["park"]) for op in self.operations(batch["id"])}
        def timeout(parked):
            if parked!=parks[paths[2]]:
                restore_bin(parked)
            if parked!=parks[paths[0]]:
                raise TimeoutExpired("fixture",45)
        with patch("organizer.restore_bin",side_effect=timeout):
            first=self.org.undo(batch["id"])
        self.assertEqual(first["undone"],2,first)
        self.assertEqual([p.exists() for p in paths],[True,True,False])
        self.assertTrue(any("超时" in issue["detail"] for issue in first["issues"]))
        retried = self.org.undo(batch["id"])
        self.assertEqual(retried["undone"],3)
        self.assertEqual(retried["issues"], [])
        self.assertTrue(all("undoNotice" not in op for op in self.operations(batch["id"])))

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
        pid=self.projects.create_and_attach("星河项目","",str(anchor))
        # A legacy catalog may already have a manual project rooted at an inbox.
        with closing(self.projects.connect()) as db, db:
            db.execute("UPDATE project SET anchor=? WHERE id=?", (str(self.inbox), pid))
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
