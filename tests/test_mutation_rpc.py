"""Exercise the desktop bridge against disposable local files and cache records."""
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import os
import sys
import json
import subprocess
import time
import unittest

from catalog import Catalog
from cleanup import Cleanup, identity, metadata_handle, rename_object
import windows_shell
from organizer_fs import restore_bin
from desktop import Desktop
from library import Library


class MutationRPC(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(dir=Path.home()/"Documents",prefix="IndexDesk-mutation-")
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        catalog=Catalog(self.root/"profile")
        self.search_path=None
        source=SimpleNamespace(search=lambda *args,**kwargs:(
            [{"folder":False,"name":self.search_path.name,"path":str(self.search_path)}],False))
        self.desktop=Desktop(catalog,Library(catalog),source)
        self.local=self.root/"Local"
        self.cleanup=Cleanup(catalog.data,self.local,lambda:{},catalog)
        self.desktop._cleanup=self.cleanup

    def result(self,path):
        self.search_path=path
        return self.desktop.disk_search(path.name)["items"][0]

    def bento(self,action,item,name=""):
        return self.desktop.bento_shell_action(action,"disk",item["path"],item["access"],name,item.get("mutationAccess"))

    def test_movement_requires_identity_and_rejects_replacement(self):
        path=self.root/"sample.txt"
        path.write_bytes(b"initial")
        item=self.result(path)
        self.assertIn("mutationAccess",item)
        path.rename(path.with_name("initial.txt"))
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"替换"):
            self.bento("rename",item,"renamed.txt")
        with self.assertRaisesRegex(ValueError,"替换"):
            self.bento("recycle",item)
        self.assertEqual(path.read_bytes(),b"changed")
        fresh=self.result(path)
        with self.assertRaisesRegex(ValueError,"重新搜索"):
            self.bento("recycle",{**fresh,"mutationAccess":None})
        target=self.bento("rename",fresh,"renamed.txt")
        self.assertEqual(Path(target).read_bytes(),b"changed")
        with patch("windows_shell.recycle",side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                self.bento("recycle",self.result(Path(target)))
        self.assertEqual(Path(target).read_bytes(),b"changed")

    def test_library_prompt_captures_identity_before_confirmation(self):
        path=self.root/"library item.txt"
        path.write_bytes(b"initial")
        key="file:"+str(path).lower()
        with patch.object(self.desktop,"_item",return_value=SimpleNamespace(kind="文件",path=str(path))):
            token=self.desktop.bento_library_mutation_access(key)
            path.rename(path.with_name("original.txt"))
            path.write_bytes(b"replacement")
            with self.assertRaisesRegex(ValueError,"替换"):
                self.desktop.bento_shell_action("rename","library",key,None,"renamed.txt",token)
        self.assertEqual(path.read_bytes(),b"replacement")
        self.assertFalse(path.with_name("renamed.txt").exists())

    def test_system_appdata_project_and_forbidden_names_block_both_actions(self):
        for part in ("WiNdOwS","Program Files","APPDATA","ProgramData","$Recycle.Bin",".git","node_modules","venv",".venv"):
            root=self.root/part
            root.mkdir()
            path=root/"protected.txt"
            path.write_bytes(b"protected")
            self.assert_protected(path)
        marker=self.root/"engineering";marker.mkdir()
        (marker/"pyproject.toml").write_bytes(b"")
        inner=marker/"file.txt";inner.write_bytes(b"protected")
        self.assert_protected(inner)
        from mutation_policy import name_allowed
        self.assertFalse(name_allowed("shortcut.LnK"))
        for name in ("page.url","Desktop.INI"):
            path=self.root/name
            path.write_bytes(b"protected")
            self.assert_protected(path)
        path=self.root/"candidate.txt"
        path.write_bytes(b"safe")
        item=self.result(path)
        for name in ("new.url","new.lnk","desktop.ini","invalid.txt ","C:stream","..","NUL.txt"):
            with self.subTest(candidate=name),self.assertRaises(ValueError):
                self.bento("rename",item,name)
        self.assertEqual(path.read_bytes(),b"safe")

    def test_reparse_path_cannot_authorize_a_mutation(self):
        target_dir=self.root/"Windows"
        target_dir.mkdir()
        original=target_dir/"outside.txt"
        original.write_bytes(b"protected")
        alias=self.root/"alias"
        subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",
                        "New-Item -ItemType Junction -Path $env:INDEXDESK_QA_LINK -Target $env:INDEXDESK_QA_TARGET | Out-Null"],
                       env={**os.environ,"INDEXDESK_QA_LINK":str(alias),"INDEXDESK_QA_TARGET":str(target_dir)},
                       check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assert_protected(alias/original.name)
        self.assertEqual(original.read_bytes(),b"protected")

    def assert_protected(self,path):
        item=self.result(path)
        self.assertNotIn("mutationAccess",item)
        for action in ("rename","recycle"):
            with self.subTest(path=path,action=action),self.assertRaises(ValueError):
                self.bento(action,{**item,"mutationAccess":"0"*64},"replacement.txt")
        self.assertEqual(path.read_bytes(),b"protected")

    def shader(self):
        path=self.local/"D3DSCache/0123456789abcdef/6F75932F-7DFC-4FB0-B4B8-12DE1AC415DA.dxcache"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"shader")
        os.utime(path,(time.time()-3*86400,)*2)
        return path

    def test_cleanup_rpc_shell_failure_and_legacy_protection(self):
        original=self.shader()
        key=next(r["id"] for r in self.cleanup.scan() if r.get("id"))
        with patch("cleanup.recycle",side_effect=OSError("Shell unavailable")) as call:
            result=self.desktop.cleanup_apply([key],"clean")[0]
        self.assertFalse(result["ok"],result)
        call.assert_called_once()
        self.assertEqual(self.cleanup.held()[0]["id"],key)
        self.assertEqual(Path(self.cleanup.held()[0]["location"]).read_bytes(),b"shader")
        (original.parent/".git").mkdir()
        with self.cleanup.db() as db:
            db.execute("UPDATE vault SET location=NULL WHERE id=?",(key,))
        with patch("cleanup.recycle") as call:
            self.assertFalse(self.desktop.cleanup_apply([key],"purge")[0]["ok"])
            call.assert_not_called()
        self.assertEqual(Path(self.cleanup.held()[0]["location"]).read_bytes(),b"shader")
        self.assertEqual(self.cleanup.held()[0]["id"],key)

    def test_cleanup_unknown_result_keeps_ledger_and_name_collision_is_journaled(self):
        self.shader()
        key=next(r["id"] for r in self.cleanup.scan() if r.get("id"))
        paths=[]
        def collide(handle,target):
            with self.cleanup.db() as db:
                self.assertEqual(db.execute("SELECT location FROM vault WHERE id=?",(key,)).fetchone()[0],str(target))
            paths.append(target)
            if len(paths)==1:
                target.write_bytes(b"independent")
            return rename_object(handle,target)
        with patch("cleanup.rename_object",side_effect=collide):
            result=self.desktop.cleanup_apply([key],"move")[0]
        self.assertTrue(result["ok"],result)
        self.assertEqual([path.name for path in paths],[key,key+" (1)"])
        def unconfirmed(path,**kwargs):
            self.assertNotIn(path,paths)
            self.assertEqual(path.parent,self.cleanup.vault)
            kwargs["verify"]()
            path.rename(path.with_name("shell-unknown"))
            raise OSError("未确认回收")
        with patch("cleanup.recycle",side_effect=unconfirmed):
            result=self.desktop.cleanup_apply([key],"recycle")[0]
        self.assertFalse(result["ok"],result)
        self.assertEqual(paths[0].read_bytes(),b"independent")
        self.assertEqual(result.get("heldCount",0),0)
        self.assertEqual(result.get("unknownCount"),1)
        self.assertEqual(result.get("unknownBytes"),self.cleanup.held()[0]["allocated"])
        self.assertTrue(self.cleanup.held()[0]["unavailable"])
        self.assertEqual(paths[1].with_name("shell-unknown").read_bytes(),b"shader")


    def test_native_receipt_matches_file_and_another_receipt_is_rejected(self):
        paths=[self.root/"first.txt",self.root/"second.txt"]
        targets=[]
        for path in paths:
            path.write_bytes(b"native receipt")
        with metadata_handle(paths[0]) as handle:
            first=identity(handle)[0]
        try:
            windows_shell.recycle(paths[0],record_receipt=targets.append)
            with metadata_handle(targets[0]) as handle:
                self.assertEqual(identity(handle)[0],first)
            # Real transfer, injected wrong IShellItem display name.
            with patch("windows_shell.receipt_path",return_value=targets[0]), self.assertRaises(ValueError):
                windows_shell.recycle(paths[1],record_receipt=targets.append)
            self.assertEqual(targets,[targets[0],targets[0]])
        finally:
            for path in paths:
                if not path.exists():
                    restore_bin(path)
            self.assertTrue(all(path.read_bytes()==b"native receipt" for path in paths))

    def test_search_stage_survives_process_exit_collision_and_replacement(self):
        path=self.root/"crash.txt"
        path.write_bytes(b"staged")
        code="""import os,sys
from pathlib import Path
from catalog import Catalog
from desktop import Desktop
from library import Library
import windows_shell
p=Path(sys.argv[2])
catalog=Catalog(Path(sys.argv[1]))
desktop=Desktop(catalog,Library(catalog),None)
windows_shell.recycle=lambda *a,**k:os._exit(79)
desktop.bento_shell_action("recycle","disk",str(p),desktop._disk_access(str(p)),"",desktop._file_mutation_token(str(p)))
"""
        result=subprocess.run([sys.executable,"-B","-c",code,str(self.cleanup.data),str(path)],timeout=30)
        self.assertEqual(result.returncode,79)
        row=self.desktop._search_journal().rows()[0]
        self.assertEqual((row["phase"],row["status"]),("submitted","staged"))
        stage=Path(row["location"])
        with self.cleanup.db() as db, metadata_handle(stage) as handle:
            record=db.execute("SELECT original,stage,sig FROM search_recycle").fetchone()
            self.assertEqual(record[:2],(str(path),str(stage)))
            self.assertEqual(json.loads(record[2]),identity(handle)[0])
        path.write_bytes(b"collision")
        with self.assertRaises(OSError):
            self.desktop.bento_restore_search(row["id"])
        self.assertEqual(path.read_bytes(),b"collision")
        path.rename(path.with_name("conflicting.txt"))
        witness=stage.with_name("witness")
        stage.rename(witness)
        stage.write_bytes(b"replacement")
        with self.assertRaisesRegex(ValueError,"替换"):
            self.desktop.bento_restore_search(row["id"])
        self.assertEqual(self.desktop._search_journal().rows()[0]["status"],"unknown")
        stage.rename(stage.with_name("other"));witness.rename(stage)
        self.assertEqual(self.desktop.bento_restore_search(row["id"]),str(path))
        self.assertEqual(path.read_bytes(),b"staged")
        self.assertEqual(self.desktop._search_journal().rows(),[])

    def test_native_search_receipt_can_restore_original_name_after_restart(self):
        path=self.root/"recover me.txt"
        path.write_bytes(b"recover")
        self.assertTrue(self.bento("recycle",self.result(path)))
        reopened=Desktop(self.cleanup.catalog,Library(self.cleanup.catalog),None)
        row=reopened._search_journal().rows()[0]
        self.assertEqual((row["phase"],row["status"]),("confirmed","bin"))
        self.assertEqual(Path(row["receipt"]).read_bytes(),b"recover")
        restore_bin(Path(row["location"]))  # The same operation as Restore in the system bin.
        self.assertEqual(reopened.bento_restore_search(row["id"]),str(path))
        self.assertEqual(path.read_bytes(),b"recover")

    def test_file_export_legacy_rule_change_collision_and_protection(self):
        path=self.shader()
        key=next(r["id"] for r in self.cleanup.scan() if r.get("id"))
        self.assertTrue(self.cleanup.move([key])[0]["ok"])
        with self.cleanup.db() as db:
            db.execute("UPDATE vault SET location=NULL WHERE id=?",(key,))
        self.enterContext(patch.dict(os.environ,{"LOCALAPPDATA":str(self.local)}))
        self.enterContext(patch.object(type(self.cleanup.sources()),"match",return_value=None))
        self.assertFalse(self.cleanup.finish([key],"restore")[0]["ok"])
        dest=self.root/"export"
        dest.mkdir()
        target=dest/path.name
        def export(folder):
            with patch.object(self.desktop,"organizer_choose_folder",return_value=str(folder)):
                return self.desktop.cleanup_apply([key],"export")[0]
        self.assertFalse(export(path.parent)["ok"])
        target.write_bytes(b"collision")
        self.assertFalse(export(dest)["ok"])
        self.assertEqual(target.read_bytes(),b"collision")
        target.rename(dest/"old")
        self.assertTrue(export(dest)["ok"])
        self.assertEqual(target.read_bytes(),b"shader")
        self.assertFalse(self.cleanup.held())


    def test_search_unknown_transfer_keeps_recovery_record_across_restart(self):
        path=self.root/"uncertain.txt"
        path.write_bytes(b"original")
        unknown=self.root/"unlocated"
        def lose_result(staged,*,verify,record_receipt,verify_result):
            verify()
            staged.rename(unknown)
            raise OSError("模拟 Shell 中断")
        with patch("windows_shell.recycle",side_effect=lose_result), self.assertRaisesRegex(ValueError,"待查"):
            self.bento("recycle",self.result(path))
        reopened=Desktop(self.cleanup.catalog,Library(self.cleanup.catalog),None)
        row=reopened._search_journal().rows()[0]
        self.assertEqual((row["phase"],row["status"],row["unknownCount"]),("unconfirmed","unknown",1))
        self.assertFalse(path.exists())
        unknown.rename(Path(row["location"]))
        self.assertEqual(reopened.bento_restore_search(row["id"]),str(path))
        self.assertEqual(path.read_bytes(),b"original")

    def test_replacement_at_native_handoff_does_not_report_success(self):
        path=self.root/"switch.txt"
        saved=self.root/"safe-original"
        path.write_bytes(b"expected")
        def switch():
            path.rename(saved)
            path.write_bytes(b"replacement")
        with self.assertRaises(ValueError):
            windows_shell.recycle(path,verify=switch)
        self.assertEqual(path.read_bytes(),b"replacement")
        self.assertEqual(saved.read_bytes(),b"expected")
