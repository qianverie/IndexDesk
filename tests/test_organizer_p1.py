"""P1 organizer RPC checks using a disposable profile and a local stand-in for Shell."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from catalog import Catalog
from desktop import Desktop
from library import Library
from organizer_fs import locked_rename


class OrganizerP1(unittest.TestCase):
    def setUp(self):
        # AppData is deliberately ineligible as an inbox.
        tmp = TemporaryDirectory(prefix="IndexDesk-P1-", dir=Path.home() / "Documents")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.inbox = self.base / "inbox"
        self.bin = self.base / "shell-fixture"
        self.inbox.mkdir()
        self.bin.mkdir()
        self.catalog = Catalog(self.base / "profile")
        self.desktop = self.reopen()
        self.config = self.desktop.organizer_config()
        self.config.update(inboxes=[str(self.inbox)], archive=str(self.base / "archive"))
        self.desktop.organizer_config(self.config)
        self.enterContext(patch("organizer.recycle", side_effect=self.recycle))
        self.enterContext(patch("organizer.restore_bin", side_effect=self.restore))

    def reopen(self):
        return Desktop(self.catalog, Library(self.catalog), None)

    def recycle(self, path, *, verify):
        verify()
        staged = Path(path)
        self.assertEqual(staged.parent, self.inbox)
        staged.rename(self.bin / staged.name)

    def restore(self, staged):
        self.assertEqual(staged.parent, self.inbox)
        (self.bin / staged.name).rename(staged)

    def file(self, name, days=0):
        path = self.inbox / name
        path.write_bytes(name.encode())
        when = (datetime.now(timezone.utc) - timedelta(days=days)).timestamp()
        os.utime(path, (when, when))
        return path

    def proposal(self, action):
        return next(g for g in self.desktop.organizer_scan()["proposals"] if g["action"] == action)

    def apply(self, group):
        ids = [r["id"] for r in self.desktop.organizer_detail(group["id"])]
        return self.desktop.organizer_apply(group["id"], ids)

    def project(self):
        root = self.base / "studio"
        root.mkdir()
        anchor = root / "studio.blend"
        anchor.write_bytes(b"project")
        pid = self.desktop._projects.create_and_attach("Studio", str(root), str(anchor))
        return root, pid

    def test_desk_monthly_recycle_scope_applies_only_to_confirmed_group(self):
        for month in (3,4):
            path = self.file(f"tool-{month}.msi")
            when = datetime(2023,month,15).timestamp()
            os.utime(path,(when,when))
        fresh = self.file("fresh.exe")
        self.desktop.organizer_config({**self.config,"customInbox":str(self.inbox),"layout":"month"})
        groups = self.desktop.organizer_workspace("custom")["proposals"]
        march, april, recent = groups
        self.assertTrue(all(g["action"]=="archive" for g in groups))
        selected = {g["id"]:[g["items"][0]["id"]] for g in groups}
        with self.assertRaises(ValueError):
            self.desktop.organizer_execute(selected,[recent["id"]])
        del selected[recent["id"]]
        result = self.desktop.organizer_execute(selected,[march["id"]])
        self.assertEqual(result["done"],2,result)
        self.assertEqual([p.read_bytes() for p in self.bin.iterdir()],[b"tool-3.msi"])
        self.assertEqual((Path(april["dest"])/"tool-4.msi").read_bytes(),b"tool-4.msi")
        self.assertTrue(fresh.exists())
        self.assertEqual(self.desktop.organizer_undo(result["id"])["undone"],2)

    def test_desk_ambiguous_project_ids_fall_back_for_hints_and_titles(self):
        _, first = self.project()
        second_root = self.base/"other"
        second_root.mkdir()
        anchor = second_root/"other.blend"
        anchor.touch()
        projects = self.desktop._projects
        second = projects.create_and_attach("Studio",str(second_root),str(anchor))
        self.assertNotEqual(first,second)
        hint = self.file("unlabelled.png")
        title = self.file("Studio-cover.jpg")
        self.desktop.organizer_config({**self.config,"customInbox":str(self.inbox)})
        with closing(projects.connect()) as db:
            with db:
                for pid in (first,second):
                    db.execute("INSERT INTO member VALUES(?,?,?,'folder','fixture','',1)",
                               (pid,os.path.normcase(str(hint)),str(hint)))
            for spelling in ("Studio","STUDIO"):
                with self.subTest(spelling=spelling):
                    with db:
                        db.execute("UPDATE project SET title=? WHERE id=?",(spelling,second))
                    group, = self.desktop.organizer_workspace("custom")["proposals"]
                    self.assertEqual(group["route"],"图片")
                    self.assertEqual({r["name"] for r in group["items"]},{title.name,hint.name})
            with db:
                db.execute("DELETE FROM member WHERE project_id=? AND key=?",(second,os.path.normcase(str(hint))))
            # Only one ID claims the hint, but the two active IDs still share a destination.
            group, = self.desktop.organizer_workspace("custom")["proposals"]
            self.assertEqual(group["route"],"图片")
            cfg = self.desktop.organizer_config()
            second_route = str(Path(cfg["archive"])/"项目"/"STUDIO")
            self.desktop.organizer_config({**cfg,"destinations":{second_route:str(self.base/"other archive")}})
            groups = self.desktop.organizer_workspace("custom")["proposals"]
            self.assertEqual({r["name"]:g["route"] for g in groups for r in g["items"]},
                             {title.name:"图片", hint.name:str(Path("项目")/"Studio")})

    def test_distinct_project_names_with_equivalent_destination_overrides(self):
        self.project()
        root = self.base/"Aurora"
        root.mkdir()
        anchor = root/"aurora.blend"
        anchor.touch()
        self.desktop._projects.create_and_attach("Aurora",str(root),str(anchor))
        archive = Path(self.config["archive"])
        overrides = {str(archive/"项目"/title):str(self.base/target)
                     for title,target in (("Studio","Shared"),("Aurora","SHARED"))}
        self.desktop.organizer_config({**self.config,"customInbox":str(self.inbox),"destinations":overrides})
        for name in ("Studio.png","Aurora.txt"):
            self.file(name)
        groups = self.desktop.organizer_workspace("custom")["proposals"]
        self.assertEqual({g["route"] for g in groups},{"图片","文档"})
        result = self.desktop.organizer_execute({g["id"]:[r["id"] for r in g["items"]] for g in groups})
        self.assertEqual((result["done"],result["issues"]),(2,[]))
        self.assertEqual((archive/"图片"/"Studio.png").read_bytes(),b"Studio.png")
        self.assertEqual((archive/"文档"/"Aurora.txt").read_bytes(),b"Aurora.txt")
        self.assertFalse((self.base/"Shared").exists())

    def test_restored_project_invalidates_preview_before_any_file_is_moved(self):
        _, north_id = self.project()
        projects = self.desktop._projects
        south_root = self.base/"south project"
        south_root.mkdir()
        anchor = south_root/"south.blend"
        anchor.touch()
        south_id = projects.create_and_attach("STUDIO",str(south_root),str(anchor))
        self.assertNotEqual(north_id,south_id)
        self.desktop.organizer_config({**self.config,"customInbox":str(self.inbox)})

        def candidate(name, pid):
            path = self.file(name)
            with closing(projects.connect()) as db, db:
                db.execute("INSERT INTO member VALUES(?,?,?,'folder','fixture','',1)",
                           (pid,os.path.normcase(str(path)),str(path)))
            return path

        projects.display_action(north_id,"archive")
        south = candidate("south.png",south_id)
        group, = self.desktop.organizer_workspace("custom")["proposals"]
        self.assertEqual(group["items"][0]["project_id"],south_id)
        first = self.desktop.organizer_execute({group["id"]:[group["items"][0]["id"]]})
        self.assertEqual(first["done"],1,first)
        shared = Path(self.config["archive"])/"项目"/"Studio"
        self.assertEqual((shared/south.name).read_bytes(),b"south.png")

        projects.display_action(south_id,"archive")
        projects.display_action(north_id,"restore")
        north = candidate("north.png",north_id)
        note = self.file("notes.txt")
        groups = self.desktop.organizer_workspace("custom")["proposals"]
        project, = [g for g in groups if g["category"]=="项目"]
        self.assertEqual((project["items"][0]["project_id"],Path(project["dest"])),(north_id,shared))
        selection = {g["id"]:[r["id"] for r in g["items"]] for g in groups}
        projects.display_action(south_id,"restore")
        with self.assertRaisesRegex(ValueError,"重新扫描"):
            self.desktop.organizer_execute(selection)
        self.assertEqual(north.read_bytes(),b"north.png")
        self.assertTrue(note.exists())
        self.assertEqual(list(shared.iterdir()),[shared/south.name])
        self.assertEqual([b["id"] for b in self.desktop.organizer_history()],[first["id"]])

        fresh = self.desktop.organizer_workspace("custom")["proposals"]
        self.assertEqual({g["route"] for g in fresh},{"图片","文档"})
        result = self.desktop.organizer_execute({g["id"]:[r["id"] for r in g["items"]] for g in fresh})
        self.assertEqual((result["done"],result["issues"]),(2,[]))
        self.assertEqual((Path(self.config["archive"])/"图片"/north.name).read_bytes(),b"north.png")
        self.assertEqual((shared/south.name).read_bytes(),b"south.png")

    def test_replacing_project_id_at_same_title_and_destination_requires_rescan(self):
        _, original = self.project()
        projects = self.desktop._projects
        other = self.base/"second root"
        other.mkdir()
        anchor = other/"scene.blend"
        anchor.touch()
        replacement = projects.create_and_attach("Studio",str(other),str(anchor))
        self.assertNotEqual(original,replacement)
        projects.display_action(replacement,"archive")
        path = self.file("Studio-cover.png")
        self.desktop.organizer_config({**self.config,"customInbox":str(self.inbox)})
        old, = self.desktop.organizer_workspace("custom")["proposals"]
        projects.display_action(original,"archive")
        projects.display_action(replacement,"restore")
        with self.assertRaisesRegex(ValueError,"重新扫描"):
            self.desktop.organizer_execute({old["id"]:[old["items"][0]["id"]]})
        self.assertTrue(path.exists())
        self.assertEqual(self.desktop.organizer_history(),[])
        fresh, = self.desktop.organizer_workspace("custom")["proposals"]
        self.assertEqual(fresh["dest"],old["dest"])
        self.assertEqual((old["items"][0]["project_id"],fresh["items"][0]["project_id"]),
                         (original,replacement))

    def test_default_shell_folders_and_four_installer_suffixes(self):
        folders = {"Desktop": self.base / "desktop", "Personal": self.base / "docs",
                   "{374DE290-123F-4565-9164-39C4925E467B}": self.base / "downloads"}
        for folder in folders.values():
            folder.mkdir()
        catalog = Catalog(self.base / "default-profile")
        with patch("organizer_rules.shell_folder", side_effect=lambda name, fallback: folders[name]):
            desktop = Desktop(catalog, Library(catalog), None)
            cfg = desktop.organizer_config()
            desktop_dir, downloads = map(Path, cfg["inboxes"])
            self.assertEqual((desktop_dir, downloads), (self.base / "desktop", self.base / "downloads"))
            for i, suffix in enumerate(("EXE", "msi", "msix", "msixbundle")):
                file = self.file(f"old.{suffix}", 8)
                file.rename((desktop_dir if i % 2 else downloads) / file.name)
            self.file("fresh.exe", 1).rename(downloads / "fresh.exe")
            snapshot = desktop.organizer_scan()
            self.assertEqual([(g["action"], g["count"]) for g in snapshot["proposals"]],
                             [("installer", 2), ("installer", 2)])
            self.assertEqual(snapshot["waiting"], 1)
            self.assertFalse(snapshot["history"])

    def test_installer_config_preview_and_restart_undo_without_archive(self):
        default = [self.file("tool.EXE", 8), self.file("release.msi", 8)]
        fresh = self.file("today.exe", 1)
        custom = [self.file("a.setup", 4), self.file("b.SETUP", 5)]
        group = self.proposal("installer")
        self.assertEqual(self.config["installerDays"], 7)
        self.assertEqual({r["name"] for r in group["preview"]}, {p.name for p in default})
        self.desktop.organizer_config({**self.config, "installerDays": 3, "installerExtensions": [".Setup"]})
        group = self.proposal("installer")
        self.assertEqual({r["name"] for r in group["preview"]}, {p.name for p in custom})
        with self.assertRaises(ValueError):
            self.desktop.organizer_apply(group["id"], [])
        self.assertFalse(self.desktop.organizer_scan()["history"])
        batch = self.apply(group)
        self.assertEqual(batch["done"], 2, batch)
        self.assertEqual(len(list(self.bin.iterdir())), 2)
        with closing(self.desktop._organizer.connect()) as db:
            ops = [json.loads(r[0]) for r in db.execute("SELECT record FROM operation WHERE batch=?", (batch["id"],))]
        self.assertEqual(len(ops), 2)
        self.assertTrue(all("final" not in op and op["dest"] == "" for op in ops))
        self.assertFalse(Path(self.config["archive"]).exists())
        Path(self.config["archive"]).write_bytes(b"unavailable as a directory")
        reopened = self.reopen()
        home = reopened.organizer_scan()
        self.assertEqual(home["proposals"], [])
        self.assertTrue(home["notices"])
        self.assertEqual(home["history"][0]["id"], batch["id"])
        reopened._organizer.rules.write_text("{", encoding="utf8")
        broken = reopened.organizer_scan()
        self.assertTrue(broken["notices"])
        self.assertFalse(broken["proposals"])
        self.assertTrue(broken["history"][0]["undoable"])
        self.assertEqual(reopened.organizer_undo(batch["id"])["undone"], 2)
        for path in [*custom, *default, fresh]:
            self.assertEqual(path.read_bytes(), path.name.encode())

    def test_asset_default_concurrent_collision_and_retry_after_undo_conflict(self):
        root, _ = self.project()
        first, second = self.file("Studio-A.png"), self.file("Studio-B.png")
        group = self.proposal("asset")
        destination = root / "_assets"
        self.assertEqual(Path(group["dest"]), destination)
        self.assertFalse(destination.exists())

        def publish(src, target, sig):
            if target == destination / first.name:
                target.write_bytes(b"arrived after preview")
            locked_rename(src, target, sig)

        with patch("organizer.locked_rename", side_effect=publish):
            batch = self.apply(group)
        self.assertEqual(batch["done"], 2, batch)
        first.write_bytes(b"new inbox file")
        undone = self.reopen().organizer_undo(batch["id"])
        self.assertEqual(undone["undone"], 1, undone)
        self.assertEqual(first.read_bytes(), b"new inbox file")
        self.assertEqual((destination / "Studio-A (1).png").read_bytes(), first.name.encode())
        first.rename(self.inbox / "new-name.png")
        self.assertEqual(self.desktop.organizer_undo(batch["id"])["undone"], 2)
        self.assertEqual((destination / first.name).read_bytes(), b"arrived after preview")
        self.assertEqual([p.read_bytes() for p in (first, second)], [p.name.encode() for p in (first, second)])

    def test_both_actions_recheck_project_exclusion_after_preview(self):
        root, pid = self.project()
        projects = self.desktop._projects
        for action, name in [("asset","unlabelled.png"), ("installer","tool.exe")]:
            with self.subTest(action=action):
                path = self.file(name, 8)
                key = os.path.normcase(str(path))
                with closing(projects.connect()) as db, db:
                    db.execute("INSERT INTO member VALUES(?,?,?,'folder','fixture','',1)", (pid, key, str(path)))
                group = self.proposal(action)
                projects.decide(pid, key, "excluded")
                batch = self.apply(group)
                self.assertEqual(batch["done"], 0, batch)
                self.assertTrue(batch["issues"])
                self.assertTrue(path.exists())
                self.assertEqual(list(self.bin.iterdir()), [])
                self.assertFalse((root / "_assets").exists())

    def test_asset_rechecks_junction_installed_after_preview(self):
        import _winapi

        root, _ = self.project()
        self.desktop.organizer_config({**self.config, "assetDirectory": "Materials"})
        image = self.file("Studio-A.png")
        group = self.proposal("asset")
        target = root / "Materials"
        outside = self.base / "outside"
        outside.mkdir()
        _winapi.CreateJunction(str(outside), str(target))
        self.addCleanup(target.rmdir)
        result = self.apply(group)
        self.assertEqual(result["done"], 0, result)
        self.assertTrue(result["issues"])
        self.assertTrue(image.exists())
        self.assertEqual(list(outside.iterdir()), [])

    def test_asset_rechecks_existing_manual_project_destination(self):
        root, _ = self.project()
        target = root / "_assets"
        target.mkdir()
        image = self.file("Studio-A.png")
        group = self.proposal("asset")
        target.rename(root / "original-assets")
        target.mkdir()
        result = self.apply(group)
        self.assertEqual(result["done"], 0, result)
        self.assertTrue(result["issues"])
        self.assertTrue(image.exists())
        self.assertEqual(list(target.iterdir()), [])

    def test_manual_shared_roots_and_conflicting_project_ids(self):
        root, pid = self.project()
        image = self.file("Studio-A.png")
        projects = self.desktop._projects
        for directory in (self.inbox, Path(root.anchor), root):
            with self.subTest(directory=directory), self.assertRaises(ValueError):
                projects.create_and_attach("Second", str(directory), str(image))
        with patch("projects.shell_folder", side_effect=lambda key, fallback, **kw: root if key=="Desktop" else fallback):
            with self.assertRaises(ValueError):
                projects.create_and_attach("Studio", str(root), str(image))
            self.assertNotIn("asset", {g["action"] for g in self.desktop.organizer_scan()["proposals"]})
        group = self.proposal("asset")
        with closing(projects.connect()) as db, db:
            db.execute("INSERT INTO project SELECT 'legacy-other','Other',kind,anchor,modified FROM project WHERE id=?", (pid,))
        self.assertEqual(self.apply(group)["done"], 0)
        self.assertNotIn("asset", {g["action"] for g in self.desktop.organizer_scan()["proposals"]})
        self.assertTrue(image.exists())
        self.assertFalse((root / "_assets").exists())

    def test_external_creation_after_missing_preview(self):
        root, _ = self.project()
        image = self.file("Studio-A.png")
        group = self.proposal("asset")
        target = root / "_assets"
        target.mkdir()
        self.assertEqual(self.apply(group)["done"], 0)
        self.assertTrue(image.exists())
        self.assertEqual(list(target.iterdir()), [])

    def test_created_asset_directory_is_bound_for_later_batch_items(self):
        root, _ = self.project()
        first, second = [self.file(name) for name in ("Studio-A.png","Studio-B.png")]
        group = self.proposal("asset")
        target = root / "_assets"
        organizer = self.desktop._organizer
        execute = organizer.execute
        def replace_between_items(op, config):
            if Path(op["path"]) == second:
                target.rename(root / "relocated")
                target.mkdir()
            execute(op, config)
        with patch.object(organizer, "execute", side_effect=replace_between_items):
            batch = self.apply(group)
        self.assertEqual(batch["done"], 1, batch)
        self.assertTrue(second.exists())
        self.assertTrue((root / "relocated" / first.name).exists())
        self.assertEqual(list(target.iterdir()), [])
        with closing(organizer.connect()) as db:
            ops = [json.loads(r[0]) for r in db.execute("SELECT record FROM operation WHERE batch=?", (batch["id"],))]
            self.assertTrue(all(op["assetDirectoryMissing"] for op in ops))
            self.assertEqual(db.execute("SELECT identity FROM asset_directory WHERE batch=?", (batch["id"],)).fetchone()[0],
                             ops[0]["assetDirectoryId"])

    def test_directory_disposition_preserves_replacement_and_occupied(self):
        from cleanup import metadata_handle
        from organizer_win32 import remove_empty_directory
        root, _ = self.project()
        image = self.file("Studio-A.png")
        target = root / "_assets"
        for mode in ("replace", "content", "open"):
            with self.subTest(mode=mode):
                batch = self.apply(self.proposal("asset"))
                self.assertEqual(batch["done"], 1, batch)
                def intervene(path, expected):
                    if mode == "replace":
                        path.rename(root / "former")
                        path.mkdir()
                    elif mode == "content":
                        (path / "mine.txt").write_bytes(b"user")
                    else:
                        with metadata_handle(path,directory=True,reserve_name=True,add_member=1):
                            return remove_empty_directory(path, expected)
                    return remove_empty_directory(path, expected)
                with patch("organizer.remove_empty_directory", side_effect=intervene):
                    result = self.reopen().organizer_undo(batch["id"])
                self.assertFalse(result["undoable"], result)
                self.assertTrue(image.exists())
                self.assertTrue(target.is_dir())
                if mode == "content":
                    self.assertEqual((target / "mine.txt").read_bytes(), b"user")
                    (target / "mine.txt").unlink()
                target.rmdir()

    def test_undo_rechecks_asset_directory_created_by_batch(self):
        root, _ = self.project()
        image = self.file("Studio-A.png")
        batch = self.apply(self.proposal("asset"))
        self.assertEqual(batch["done"], 1, batch)
        target = root / "_assets"
        original = target.rename(root / "relocated-assets")
        target.mkdir()
        (original / image.name).rename(target / image.name)
        blocked = self.desktop.organizer_undo(batch["id"])
        self.assertEqual(blocked["undone"], 0, blocked)
        self.assertTrue(blocked["issues"])
        self.assertFalse(image.exists())
        (target / image.name).rename(original / image.name)
        target.rmdir()
        original.rename(target)
        self.assertEqual(self.desktop.organizer_undo(batch["id"])["undone"], 1)
        self.assertEqual(image.read_bytes(), image.name.encode())

    def test_organizer_controls_restore_both_batches(self):
        # Optional browser dependency for this isolated component/desktop RPC route.
        try:
            from playwright.sync_api import expect, sync_playwright
        except ImportError:
            self.skipTest("requires Playwright and Microsoft Edge")
        self.project()
        assets = [self.file("Studio-A.png"), self.file("Studio-B.png")]
        installers = [self.file("tool.exe", 8), self.file("addon.msi", 8)]
        self.desktop.organizer_config({**self.config, "customInbox":str(self.inbox)})
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True, args=["--headless=new","--disable-gpu"])
            page = browser.new_page()
            page.set_content('<main><header class="top"></header><section data-organizer hidden></section></main>')
            for name in ("organizer_workspace","organizer_targets","organizer_config","organizer_execute","organizer_undo","organizer_history"):
                page.expose_function(name, getattr(self.desktop, name))
            page.expose_function("organizer_choose_folder", lambda:str(self.inbox))
            page.evaluate("window.organizer_thumbnail = async () => null")
            script = Path(__file__).resolve().parents[1] / "interface" / "organizer.js"
            page.add_script_tag(path=str(script))
            with patch("organizer_rules.shell_folder",side_effect=lambda key,default:self.base/default.name):
                page.evaluate("""() => window.mountInboxOrganizer(document.querySelector('main'),
                    {api:()=>window,icon:()=>'',safe:String},()=>{},()=>{}).show(true)""")
                page.get_by_role("button",name="自定义目录").click()
                for category, paths in [("安装包", installers), ("Studio", assets)]:
                    page.get_by_role("button", name=category, exact=False).click()
                    if category=="安装包":
                        page.get_by_role("button",name="切换为回收站").click()
                        expect(page.locator(".dest-code")).to_have_text("Windows 回收站")
                    other = "Studio" if category=="安装包" else "安装包"
                    page.get_by_label("勾选整组 "+other).uncheck()
                    page.get_by_label("勾选整组 "+category).check()
                    page.locator('[data-do="apply"]').click()
                    if category=="安装包":
                        page.get_by_role("button",name="确认回收并整理").click()
                    expect(page.get_by_role("heading",name="整理完成")).to_be_visible()
                    self.assertTrue(all(not p.exists() for p in paths))
                    if category=="Studio":
                        self.assertTrue(all((Path(self.config["archive"])/"项目"/category/p.name).exists() for p in paths))
                    page.keyboard.press("Control+z")
                    expect(page.get_by_label("勾选整组 "+category)).to_have_count(1)
                    self.assertTrue(all(p.read_bytes()==p.name.encode() for p in paths))
            browser.close()
