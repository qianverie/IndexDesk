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
        root, _ = self.project()
        assets = [self.file("Studio-A.png"), self.file("Studio-B.png")]
        installers = [self.file("tool.exe", 8), self.file("addon.msi", 8)]
        self.file("today.msi")
        self.desktop.organizer_config({**self.config, "days": 0})
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page()
            page.set_content('<main><section data-organizer hidden></section></main>')
            for name in ("organizer_scan","organizer_detail","organizer_apply","organizer_undo"):
                page.expose_function(name, getattr(self.desktop, name))
            page.evaluate("window.organizer_thumbnail = async () => null")
            script = Path(__file__).resolve().parents[1] / "interface" / "organizer.js"
            page.add_script_tag(path=str(script))
            page.evaluate("""() => window.mountInboxOrganizer(document.querySelector('main'),
                {api: () => window}, () => {}, () => {}).show(true)""")
            status = page.locator(".org-status")
            expect(status).to_contain_text("1 个仍在等待期（安装包 7 天，归档 0 天）")
            for title, confirm, paths in [("建议移入回收站", "移入回收站", installers),
                                          ("归位到 Studio", "归位所选素材", assets)]:
                card = page.locator(".org-card").filter(has=page.get_by_role("heading", name=title))
                card.get_by_role("button", name="查看并选择").click()
                dialog = page.get_by_role("dialog")
                act = dialog.get_by_role("button", name=confirm, exact=True)
                expect(act).to_be_disabled()
                self.assertTrue(all(p.exists() for p in paths))
                dialog.get_by_label("选择全部文件").check()
                act.click()
                expect(dialog).to_contain_text("2 项已处理")
                self.assertTrue(all(not p.exists() for p in paths))
                if paths is installers:
                    dialog.get_by_role("button", name="完成").click()
                    archive = Path(self.config["archive"])
                    archive.write_bytes(b"unavailable as a directory")
                    page.locator("[data-org-scan]").click()
                    expect(status).to_contain_text("整理规则暂不可用")
                    page.keyboard.press("Control+z")
                else:
                    self.assertTrue(all((root / "_assets" / p.name).is_file() for p in paths))
                    dialog.get_by_role("button", name="撤销本批").click()
                dialog.get_by_role("button", name="确认撤销").click()
                expect(dialog).to_contain_text("2 项已撤销")
                self.assertTrue(all(p.read_bytes() == p.name.encode() for p in paths))
                dialog.get_by_role("button", name="完成").click()
                if paths is installers:
                    self.assertEqual(archive.read_bytes(), b"unavailable as a directory")
                    archive.unlink()
                    page.locator("[data-org-scan]").click()
            browser.close()
