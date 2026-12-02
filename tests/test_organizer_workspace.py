from datetime import datetime
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from organizer import Organizer
from organizer_rules import defaults, PROJECT_EXT
from projects import ENGINEERING


class WorkspaceRouting(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path.home()/"Documents")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = self.base/"Desktop"
        self.source.mkdir()
        self.archive = self.base/"Archive"
        self.enterContext(patch("organizer_rules.shell_folder", side_effect=lambda key,default:self.base/default.name))
        self.org = Organizer(self.base)
        self.org.configure({**defaults(),"archive":str(self.archive),"projectKeywords":{"春季":["花园"]}})

    def scan(self, **options):
        return self.org.scan(source_name="desktop", **options)["proposals"]

    def test_flat_defaults_and_every_category(self):
        expected = {"Screenshot 2026.png":"截图","肖像.jpg":"图片","演示.pptx":"文档","数据.csv":"文档",
                    "调研.md":"文档","源码.tar":"压缩包","程序.dmg":"安装包","拍摄.mov":"音视频",
                    "配音.wav":"音视频","图表.xyz":"其他","花园手册.pdf":"项目/春季"}
        for name in [*expected,"模型.blend","系统快捷方式.lnk"]:
            (self.source/name).touch()
        groups=self.scan()
        paths={row["name"]:Path(group["dest"]).relative_to(self.archive).as_posix()
               for group in groups for row in self.org.detail(group["id"])}
        self.assertEqual(paths,expected)
        self.assertEqual(len(groups),8)
        self.assertTrue(all(g["action"]=="archive" for g in groups))
        self.assertEqual(self.scan(days=7),[])
        self.assertFalse(self.archive.exists())
        self.assertEqual(Path(defaults()["archive"]).name,"IndexDesk整理")

    def test_month_override_subset_persistence_and_undo(self):
        names=["样片.jpg","花园.docx","保留.pdf"]
        when=datetime(2023,4,10).timestamp()
        for name in names:
            path=self.source/name
            path.write_text(name,encoding="utf8")
            os.utime(path,(when,when))
        override=self.base/"影集"
        self.org.configure({**self.org.config(),"layout":"month",
                            "destinations":{str(self.archive/"图片"/"2023-04"):str(override)}})
        self.org=Organizer(self.base)
        groups=self.scan(days=7)
        targets={g["title"]:Path(g["dest"]) for g in groups}
        self.assertEqual(targets,{"春季":self.archive/"项目"/"春季","图片":override,"文档":self.archive/"文档"/"2023-04"})
        self.assertFalse(self.archive.exists())
        self.assertFalse(override.exists())
        selection={g["id"]:[g["preview"][0]["id"]] for g in groups if g["title"]!="文档"}
        batch=self.org.apply_selection(selection)
        self.assertEqual(batch["done"],2,batch)
        self.assertEqual(list(self.source.iterdir()),[self.source/names[2]])
        restored=Organizer(self.base).undo(batch["id"])
        self.assertEqual(restored["undone"],2,restored)
        self.assertFalse(self.archive.exists())
        self.assertFalse(override.exists())
        self.assertEqual(sorted(p.name for p in self.source.iterdir()),sorted(names))

    def test_unindexed_engineering_files_protected_at_preview_and_execution(self):
        names = [f"draft.{ext.upper()}" for ext in ENGINEERING | {"csproj", "sln", "vcxproj"}]
        for name in names:
            (self.source/name).write_bytes(b"source")
        normal = self.source/"note.txt"
        normal.touch()
        for scope in ("desktop","custom"):
            self.org.configure({**self.org.config(),"customInbox":str(self.source)})
            group, = self.org.scan(source_name=scope)["proposals"]
            self.assertEqual([r["name"] for r in self.org.detail(group["id"])], [normal.name])
        # Simulate proposals from the older policy and pass their genuine IDs to execute.
        with patch("organizer.PROJECT_EXT", PROJECT_EXT - {"csproj","xcf"}):
            preview = self.scan()
        selection = {g["id"]:[row["id"] for row in self.org.detail(g["id"])] for g in preview}
        batch = self.org.apply_selection(selection)
        self.assertEqual(batch["done"],1,batch)
        self.assertEqual({Path(i["path"]).suffix.lower() for i in batch["issues"]},{".csproj",".xcf"})
        self.assertTrue(all((self.source/name).read_bytes()==b"source" for name in names))
        self.assertEqual((self.archive/"文档"/normal.name).read_bytes(), b"")

    def test_project_marker_appearing_after_preview_protects_source(self):
        path = self.source/"notes.txt"
        path.touch()
        group, = self.scan()
        (self.source/"go.mod").touch()
        with self.assertRaises(ValueError):
            self.org.apply(group["id"],[group["preview"][0]["id"]])
        self.assertTrue(path.exists())
        self.assertEqual(self.scan(),[])

    def test_pre_epoch_and_normal_files_scan_with_history(self):
        (self.source/"first.txt").touch()
        group, = self.scan()
        batch = self.org.apply(group["id"],[group["preview"][0]["id"]])
        self.org.configure({**self.org.config(),"layout":"month","days":0})
        old = self.source/"old.txt"
        old.touch()
        os.utime(old,(-43200,-43200))
        (self.source/"normal.txt").touch()
        self.assertLess(old.stat().st_mtime_ns,0)
        for options in ({"source_name":"desktop"},{}):
            snap = self.org.scan(**options)
            self.assertEqual(snap["proposedFiles"],2)
            old_group = next(g for g in snap["proposals"] if g["preview"][0]["name"]==old.name)
            self.assertEqual(Path(old_group["dest"]).name,"1969-12")
            self.assertEqual(snap["history"][0]["id"],batch["id"])
        self.assertTrue(self.org.history()[0]["undoable"])

    def test_invalid_custom_scope_keeps_preferences_and_history(self):
        (self.source/"文件.md").touch()
        group, = self.scan()
        batch = self.org.apply(group["id"], [group["preview"][0]["id"]])
        self.org.configure({**self.org.config(),"customInbox":str(self.archive/"文档")})
        snapshot = self.org.scan(source_name="custom")
        self.assertFalse(snapshot["proposals"])
        self.assertTrue(snapshot["notices"])
        self.assertEqual(snapshot["config"]["archive"], str(self.archive))
        self.assertEqual(snapshot["history"][0]["id"], batch["id"])
        self.assertEqual(self.org.undo(batch["id"])["undone"], 1)
