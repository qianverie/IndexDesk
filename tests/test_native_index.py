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

    def test_unreadable_es_stays_offline_across_native_refreshes(self):
        es = self.base / "es.exe"
        es.touch()
        self.api._source.es_path = es
        is_file = Path.is_file

        def check_file(path):
            if path == es:
                raise PermissionError(13, "Access denied", str(es), 5)
            return is_file(path)

        with patch.object(Path, "is_file", check_file):
            cold = self.api.summary(check_connection=True)
            self.assertFalse(cold["everythingConnected"])
            self.assertFalse(cold["ready"])
            self.api.refresh("")
            self.finished()
            new_file = self.docs / "offline-refresh.txt"
            new_file.touch()
            query = {"kind": "文件", "text": new_file.name}
            self.assertEqual(self.api.page(query, 0)["count"], 0)
            self.api.refresh("")
            self.finished()
            summary = self.api.summary(check_connection=True)
            self.assertTrue(summary["ready"])
            self.assertEqual(summary["indexMode"], "native")
            self.assertFalse(summary["everythingConnected"])
            self.assertEqual([row["path"] for row in self.api.page(query, 0)["items"]], [str(new_file)])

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

    def test_pre_provenance_root_stays_removable_after_discovery(self):
        from native_index import save_roots
        folder = self.base / "Atlas"
        folder.mkdir()
        legacy = {"path": str(folder), "enabled": False}
        save_roots(self.api._catalog.data, [legacy])
        (folder / ".git").mkdir()
        self.assertIn(str(folder), self.api.index_settings()["defaultRoots"])
        self.assertEqual(self.api.index_settings()["roots"], [{**legacy, "manual": True}])
        discovered = next(r for r in default_roots(self.api._catalog.data) if r["path"] == str(folder))
        save_roots(self.api._catalog.data, [discovered])
        self.assertIs(self.api.index_settings()["roots"][0]["manual"], False)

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

    def test_cli_override_export_and_failure_keep_native_settings(self):
        from main import main
        from overview_fixture import make_es
        from catalog import save_source_options
        import sys
        exe = make_es(self.base)
        self.select((self.docs, True))
        data = self.api._catalog.data
        save_source_options(data, "saved", str(exe))
        files = [data / "native-roots.json", data / "source.json"]
        saved = [p.read_bytes() for p in files]
        args = ["main.py", "--refresh", "--data-dir", str(data)]
        for override, instance in [(["--es", str(exe)], "saved"), (["--instance", "work"], "work")]:
            with patch.object(sys, "argv", args + override):
                main()
            self.assertEqual(exe.with_name("exports.txt").read_text().splitlines()[-1], instance)
            self.assertEqual(self.api._catalog.metadata()["source"], instance)
        stamp = self.api._catalog.metadata()["time"]
        with patch.object(sys, "argv", args + ["--es", str(self.base / "missing.exe")]):
            with self.assertRaisesRegex(RuntimeError, "es.exe"):
                main()
        exe.with_name("offline").touch()
        with patch.object(sys, "argv", args + ["--instance", "offline"]):
            with self.assertRaisesRegex(RuntimeError, "未连接"):
                main()
        self.assertEqual(self.api._catalog.metadata()["time"], stamp)
        self.assertEqual([p.read_bytes() for p in files], saved)

    def test_rebuild_from_offline_snapshot_ui_and_cli(self):
        import sys
        from main import main
        (self.docs / "report.txt").touch()
        self.select((self.docs, True))
        stamp = self.api.summary()["fullScanTime"]
        self.docs.rename(self.base / "offline")
        self.api.refresh("", True)
        self.finished()
        with patch.object(sys, "argv", ["main.py","--rebuild-library","--data-dir",str(self.api._catalog.data)]):
            main()
        self.assertEqual(self.api.summary()["counts"]["files"], 1)
        self.assertEqual(self.api.summary()["fullScanTime"], stamp)
        from native_index import save_roots
        save_roots(self.api._catalog.data, [{"path":str(self.base / "Downloads"), "enabled":True}])
        self.api.refresh("", True)
        self.finished()
        self.assertEqual(self.api.summary()["counts"]["files"], 0)

    def test_maintenance_skips_bad_times_and_acknowledges_later_jobs(self):
        from datetime import datetime
        from contextlib import closing
        from threading import Event, Thread
        import sqlite3
        self.select((self.docs, True))
        lib = self.api._library
        for mode in ("native", "everything"):
            with closing(lib.connect()) as db, db:
                db.execute("UPDATE library_meta SET value=? WHERE key='index_mode'", (mode,))
            paths = [self.docs / (mode+str(i)+".txt") for i in range(4)]
            for path in paths:
                path.touch()
            with patch.object(lib, "_apply_next_file_job", return_value=False):
                lib.sync_file_paths(paths[:3])
                lib.sync_file_paths(paths[3:])
            stop = Event()
            with patch(("native_index" if mode=="native" else "library")+".datetime",
                       wraps=datetime) as clock:
                clock.fromtimestamp.side_effect = [ValueError(), OverflowError(), OSError(),
                                                   datetime.now().astimezone()]
                worker = Thread(target=lib.maintain_search, args=(stop,))
                worker.start()
                try:
                    deadline = time.monotonic()+5
                    with closing(sqlite3.connect(lib.file_queue)) as queue:
                        while queue.execute("SELECT count(*) FROM pending").fetchone()[0]:
                            self.assertLess(time.monotonic(), deadline)
                            time.sleep(.02)
                    self.assertTrue(worker.is_alive())
                finally:
                    stop.set()
                    worker.join(5)
            self.assertEqual(self.api.page({"kind":"文件","text":mode}, 0)["count"], 1)
            if mode == "native":
                self.assertEqual(self.api.summary()["nativeStats"]["errors"], 3)

    def test_full_scan_age_survives_outside_scope_sync(self):
        self.select((self.docs, True))
        old = self.api.summary()
        self.api._library.sync_file_paths([self.base / "outside.txt"])
        new = self.api.summary()
        self.assertEqual(new["fullScanTime"], old["fullScanTime"])
        self.assertNotEqual(new["catalogTime"], old["catalogTime"])

    def test_legacy_increment_cannot_supply_a_full_scan_date(self):
        from contextlib import closing
        self.select((self.docs, True))
        with closing(self.api._catalog.connect()) as db, db:
            db.execute("DELETE FROM meta WHERE key='full_scan_time'")
        self.api.refresh("", True)
        self.finished()
        self.assertEqual(self.api.summary()["fullScanTime"], "")
        self.api._library.sync_file_paths([self.base / "outside.txt"])
        self.assertEqual(self.api.summary()["fullScanTime"], "")

    def test_mapped_network_volume_rejected_at_save_and_scan(self):
        (self.docs / "private.txt").touch()
        with patch("native_index.ctypes.windll.kernel32.GetDriveTypeW", return_value=4):
            with self.assertRaisesRegex(ValueError, "本机磁盘"):
                self.api.save_index_roots([{"path":str(self.docs),"enabled":True}])
            stats = refresh_native(self.api._catalog, [{"path":str(self.docs),"enabled":True}], lambda _:None)
        self.assertEqual((stats["files"],stats["skipped"]), (0,1))

    def test_native_git_noise_and_parent_ownership(self):
        root = self.docs / "Atlas"
        nested = root / "client"
        nested.mkdir(parents=True)
        import tomllib
        from contextlib import closing
        manifest = nested / "pyproject.toml"
        manifest.write_text('[project]\nname="client"')
        self.assertEqual(tomllib.loads(manifest.read_text()), {"project": {"name": "client"}})
        (nested / "main.py").touch()
        for folder in [root, self.docs / "fixtures" / "demo"]:
            git = folder / ".git"
            git.mkdir(parents=True)
            (git / "HEAD").write_text("ref: refs/heads/main")
        self.select((self.docs, True))
        self.assertEqual([p["title"] for p in self.api.list_projects()], ["Atlas"])

        projects = self.api._projects
        stamp = self.api._catalog.metadata()["time"]
        with closing(projects.connect()) as db, db:
            db.execute("UPDATE project_meta SET value=? WHERE key='snapshot'", ("18:" + stamp,))
            for folder in (nested, self.docs / "fixtures" / "demo"):
                pid = "源码|" + str(folder).lower()
                db.execute("INSERT INTO project VALUES (?,?,?,?,?)",
                           (pid, folder.name, "代码项目", str(folder), stamp))
                db.execute("INSERT INTO member VALUES (?,?,?,'root',?,?,1)",
                           (pid,str(folder).lower(),str(folder),"旧快照",str(folder)))
        self.assertEqual(projects.count(), 3)
        self.api.scan_projects()
        self.finished()
        self.assertEqual([p["title"] for p in self.api.list_projects()], ["Atlas"])
        self.assertEqual(self.api._catalog.metadata()["time"], stamp)
        (root / ".git" / "HEAD").unlink()
        (root / ".git").rmdir()
        self.select((self.docs, True))
        self.assertEqual([p["title"] for p in self.api.list_projects()], ["client"])

    def test_verified_es_survives_native_refresh_refilter_and_restart(self):
        from catalog import Everything
        from desktop import Desktop
        from overview_fixture import make_es
        exe = make_es(self.base)
        self.api._picked_index_tool = str(exe)
        self.api.configure_index_source(None, str(exe), verify=True)
        self.select((self.docs, True))
        source = self.api._source
        def check(api, online, cold=False):
            summary = api.summary(check_connection=cold)
            self.assertEqual((summary["indexMode"], summary["everythingConnected"]), ("native", online))
            self.assertEqual(len(api.disk_search("absent-in-library")["items"]), int(online))
        check(self.api, True)
        self.api.refresh("", True)
        self.finished()
        check(self.api, True)
        restart = Desktop(self.api._catalog, self.api._library, Everything(source.data, source.instance, exe))
        self.addCleanup(restart._previews.shutdown)
        check(restart, True, cold=True)
        exe.with_name("offline").touch()
        check(restart, False, cold=True)
        self.api.refresh("", True)
        self.finished()
        check(self.api, False)
        self.assertFalse(exe.with_name("exports.txt").exists())

    def test_simultaneous_new_profile_initialization(self):
        profile = self.base / "new-profile"
        start = threading.Barrier(8)
        def initialize(_):
            start.wait(timeout=10)
            return Library(Catalog(profile)).snapshot()
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(initialize, range(8))), [({}, {}, ())] * 8)
