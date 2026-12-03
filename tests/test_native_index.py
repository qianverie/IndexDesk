from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from catalog import Catalog
from library import Library
from native_index import default_roots, refresh_native, root_options
from overview_fixture import overview_fixture


class NativeIndexTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory(prefix="IndexDeskNativeTests-", dir=Path.home())))
        self.api, _ = self.enterContext(overview_fixture(self.base))
        self.docs = self.base / "Documents"

    def wait_for(self, function, field):
        deadline = time.monotonic() + 30
        while (job := function())[field] == "running" and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertEqual(job[field], "done", job)

    def finished(self):
        self.wait_for(self.api.job, "status")
        self.wait_for(self.api.project_status, "state")

    def select(self, *paths):
        self.api.save_index_roots([{"path": str(p), "enabled": enabled} for p, enabled in paths])
        self.finished()

    def test_migrate_apps_only_search_pages_and_recognize_project(self):
        self.api._library.rebuild(lambda _: None, apps_only=True)
        self.assertFalse(self.api.summary()["ready"])
        folder = self.docs / "Roadmap"
        folder.mkdir()
        (folder / "pyproject.toml").write_text('[project]\nname = "roadmap"')
        for n in range(138):
            (folder / f"entry{n:03}.py").touch()
        for name in ("Screenshot 1.png", "audio.mp3", "clip.mp4", "archive.zip", "tool.msi", "raw.xyz"):
            (folder / name).touch()
        with patch.object(self.api._source, "command", side_effect=AssertionError("unexpected ES request")):
            self.api.refresh("", True, True)
            self.finished()
        summary = self.api.summary()
        self.assertEqual(summary["indexMode"], "native")
        self.assertTrue(summary["ready"])
        self.assertEqual(summary["counts"]["files"], self.api.page({"kind":"文件"}, 0)["count"])
        self.assertGreater(summary["counts"]["apps"], 0)
        pages = [self.api.page({"kind":"文件", "category":"代码", "folder":str(folder), "text":"entry"}, n)
                 for n in range(3)]
        self.assertEqual(pages[0]["count"], 138)
        self.assertEqual(len({item["key"] for page in pages for item in page["items"]}), 138)
        for values,count in (({"fileType":"screenshots"},1), ({"fileType":"media"},2),
                             ({"category":"安装包"},1), ({"category":"其他"},1), ({"dateFrom":"2099-01-01"},0)):
            self.assertEqual(self.api.page({"kind":"文件", **values}, 0)["count"], count)
        project, = [p for p in self.api.list_projects() if p["title"] == "Roadmap"]
        self.assertEqual(self.api._projects.directory(project["id"]), str(folder))
        self.assertEqual(project["files"], 139)
        self.assertEqual(summary["counts"]["projects"], len(self.api.list_projects()))

    def test_explicit_roots_overlap_pruning_and_deletions(self):
        nested = self.docs / "extra"
        nested.mkdir()
        (self.docs / "included").touch()
        (nested / "child.txt").touch()
        for name in ("Windows", "Program Files (x86)", ".git", ".gemini", "__pycache__", "node_modules", ".orca"):
            child = self.docs / name
            child.mkdir()
            (child / "ignored.txt").touch()
        rows = [(self.docs, True), (nested, True), (self.docs / "Windows", True), (self.docs / "gone", True)]
        self.select(*rows)
        self.assertEqual(self.api.summary()["nativeStats"]["files"], 2)
        self.assertGreaterEqual(self.api.summary()["nativeStats"]["errors"], 1)
        self.assertEqual(len(self.api._catalog.native_search("", 0, 20, parent=self.docs)[0]), 2)
        self.select((self.docs, True), (nested, False))
        self.assertEqual(self.api.summary()["counts"]["files"], 1)
        (self.docs / "included").unlink()
        self.api.refresh("")
        self.finished()
        self.assertEqual(self.api.summary()["counts"]["files"], 0)
        self.assertTrue(self.api.summary()["ready"])
        self.assertFalse(root_options(self.api._catalog.data)["roots"][1]["enabled"])

    def test_root_defaults_and_junction_loop(self):
        project = self.base / "Projects"
        project.mkdir()
        (self.base / "Unrelated").mkdir()
        archive = self.base / "custom archive"
        import json
        (self.api._catalog.data / "organizer-rules.json").write_text(json.dumps({"archive":str(archive)}))
        paths = {Path(row["path"]) for row in default_roots(self.api._catalog.data)}
        self.assertIn(archive, paths)
        self.assertIn(project, paths)
        self.assertNotIn(self.base / "Unrelated", paths)
        junction = project / "loop"
        subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(junction), str(project)],
                       check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            (project / "only.py").touch()
            stats = refresh_native(self.api._catalog, [{"path":str(project),"enabled":True}], lambda _: None)
            self.assertEqual((stats["files"], stats["skipped"]), (1, 1))
        finally:
            junction.rmdir()

    def test_move_across_scope_updates_library_and_catalog(self):
        original = self.docs / "module.py"
        original.touch()
        self.select((self.docs, True))
        inside = self.docs / "renamed.unknown"
        original.rename(inside)
        self.api._library.sync_file_paths([original, inside], bento=True)
        row, = self.api.page({"kind":"文件"}, 0)["items"]
        self.assertEqual((row["path"], row["category"]), (str(inside), "其他"))
        outside = self.base / "Downloads" / "renamed.unknown"
        inside.rename(outside)
        self.api._library.sync_file_paths([inside, outside])
        self.assertTrue(self.api.summary()["ready"])
        self.assertEqual(self.api.summary()["counts"]["files"], 0)
        self.assertEqual(self.api._catalog.native_search("renamed", 0, 10)[0], [])
        outside.rename(inside)
        self.api._library.sync_file_paths([outside, inside])
        self.assertEqual(self.api.summary()["counts"]["files"], 1)

    def test_concurrent_refresh_and_root_change_publish_latest_selection(self):
        for folder in ("Desktop", "Documents"):
            (self.base / folder / f"{folder}.txt").touch()
        entered, resume = threading.Event(), threading.Event()
        def held_scan(*args):
            entered.set()
            if not resume.wait(10):
                raise AssertionError("blocked scan timed out")
            return refresh_native(*args)
        with patch("native_index.refresh_native", side_effect=held_scan):
            first = self.api.refresh("")
            self.assertTrue(entered.wait(10))
            with ThreadPoolExecutor(4) as pool:
                self.assertEqual({job["id"] for job in pool.map(lambda _:self.api.refresh(""), range(8))},
                                 {first["id"]})
            self.assertFalse(self.api.summary()["ready"])
            self.api.save_index_roots([{"path":str(self.docs), "enabled":True}])
            resume.set()
            self.finished()
        self.assertEqual(self.api.summary()["counts"]["files"], 1)
        self.assertEqual(self.api.summary()["nativeStats"]["roots"], [str(self.docs)])

    def test_simultaneous_new_profile_initialization(self):
        profile = self.base / "new-profile"
        start = threading.Barrier(8)
        def initialize(_):
            start.wait(timeout=10)
            return Library(Catalog(profile)).snapshot()
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(initialize, range(8))), [({}, {}, ())] * 8)
