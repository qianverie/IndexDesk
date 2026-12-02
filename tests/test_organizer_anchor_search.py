"""Engineering-file discovery and incremental library search on disposable Windows fixtures."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from catalog import Catalog
from desktop import Desktop
from library import Entry, Library, LibraryFilter


class AnchorAndSearchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="IndexDesk-anchor-", dir=Path.home() / "Documents")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()
        self.project = self.root / "OrionScore"
        self.project.mkdir()
        self.anchor = self.project / "OrionScore.rpp"
        self.anchor.write_text('<REAPER_PROJECT 0.1 "7.0" 0\n>\n', encoding="utf8")
        self.shot = self.inbox / "OrionScore-poster.png"
        self.shot.write_bytes(b"source")
        self.destination = self.project / "_assets"
        self.catalog = Catalog(self.root / "profile")
        self.library = Library(self.catalog)
        self.desktop = Desktop(self.catalog, self.library, None)
        self.desktop.organizer_config({**self.desktop.organizer_config(), "inboxes":[str(self.inbox)],
                                      "archive":str(self.root / "archive")})
        self.enterContext(patch("organizer.recycle", side_effect=AssertionError("unexpected Shell call")))
        self.enterContext(patch("organizer.restore_bin", side_effect=AssertionError("unexpected Shell call")))
        with closing(self.catalog.connect()) as db, db:
            db.execute("INSERT INTO meta VALUES('time','fixture')")
            db.execute("CREATE TABLE files(path PRIMARY KEY,name,extension,area,modified,size,drive)")

    def discover(self, *others):
        now = datetime.now(timezone.utc).isoformat()
        with closing(self.catalog.connect()) as db, db:
            db.execute("DELETE FROM files")
            for p in (self.anchor, self.shot, *others):
                db.execute("INSERT INTO files VALUES(?,?,?,'个人目录',?,?,?)",
                           (str(p), p.name, p.suffix[1:], now, p.stat().st_size, p.drive))
        self.desktop._projects.scan(force=True)
        self.assertTrue(any(p["kind"] == "候选项目" and Path(p["anchor"]) == self.anchor
                            for p in self.desktop._projects.list()))

    def proposal(self, action):
        groups = self.desktop.organizer_scan()["proposals"]
        return next(g for g in groups if g["action"] == action)

    def apply(self, group):
        ids = [r["id"] for r in self.desktop.organizer_detail(group["id"])]
        return self.desktop.organizer_apply(group["id"], ids)

    def assert_link_only(self):
        groups = self.desktop.organizer_scan()["proposals"]
        self.assertIn("link", {g["action"] for g in groups})
        self.assertNotIn("asset", {g["action"] for g in groups})
        self.assertEqual(self.shot.read_bytes(), b"source")

    def test_dedicated_engineering_folder_and_batch_undo(self):
        second = self.inbox / "OrionScore-cover.png"
        second.write_bytes(b"second")
        self.discover(second)
        self.destination.mkdir()
        existing = self.destination / self.shot.name
        existing.write_bytes(b"existing")
        group = self.proposal("asset")
        self.assertEqual(Path(group["dest"]), self.destination)
        batch = self.apply(group)
        self.assertEqual(batch["done"], 2, batch)
        self.assertEqual((self.destination / "OrionScore-poster (1).png").read_bytes(), b"source")
        self.assertEqual(self.desktop.organizer_undo(batch["id"])["undone"], 2)
        self.assertEqual([p.read_bytes() for p in (self.shot, second, existing)], [b"source", b"second", b"existing"])
        self.assertTrue(self.anchor.exists())

    def test_shared_and_inbox_roots_stay_virtual(self):
        self.discover()
        cfg = self.desktop.organizer_config()
        self.desktop.organizer_config({**cfg, "inboxes":[str(self.inbox),str(self.project)]})
        self.assert_link_only()
        self.desktop.organizer_config(cfg)
        with patch("organizer_rules.shell_folder", side_effect=lambda name, fallback:
                   self.project if name == "Desktop" else fallback):
            self.assert_link_only()
        other = self.project / "OtherSession.rpp"
        other.write_bytes(self.anchor.read_bytes())
        self.discover(other)
        self.assert_link_only()
        other.unlink()  # Existence checks alone must not overrule the other recorded project.
        self.assert_link_only()

    def test_recheck_anchor_identity_and_destination_identity(self):
        self.discover()
        group = self.proposal("asset")
        original = self.root / "saved.rpp"
        self.anchor.rename(original)
        self.anchor.write_bytes(original.read_bytes())
        self.assertEqual(self.apply(group)["done"], 0)
        self.assertFalse(self.destination.exists())
        self.anchor.unlink()
        self.assert_link_only()
        original.rename(self.anchor)
        self.destination.mkdir()
        group = self.proposal("asset")
        self.destination.rename(self.root / "old-assets")
        self.destination.mkdir()
        self.assertEqual(self.apply(group)["done"], 0)
        self.assertTrue(self.shot.exists())
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_protected_or_unmatched_folder_stays_virtual(self):
        self.discover()
        group = self.proposal("asset")
        marker = self.project / "package.json"
        marker.write_text("{}", encoding="utf8")
        self.assertEqual(self.apply(group)["done"], 0)
        self.assert_link_only()
        marker.unlink()
        shared = self.root / "ClientIntake"
        shared.mkdir()
        self.anchor = self.anchor.rename(shared / self.anchor.name)
        self.discover()
        self.assert_link_only()

    def test_unindexed_second_engineering_file_and_reparse_target(self):
        import _winapi

        self.discover()
        group = self.proposal("asset")
        other = self.project / "other.rpp"
        other.write_bytes(b"another project")
        self.assertEqual(self.apply(group)["done"], 0)
        self.assert_link_only()
        other.unlink()
        group = self.proposal("asset")
        outside = self.root / "outside"
        outside.mkdir()
        _winapi.CreateJunction(str(outside), str(self.destination))
        self.addCleanup(self.destination.rmdir)
        self.assertEqual(self.apply(group)["done"], 0)
        self.assert_link_only()
        self.assertEqual(list(outside.iterdir()), [])

    def test_project_folder_replaced_by_junction(self):
        import _winapi

        self.discover()
        group = self.proposal("asset")
        relocated = self.project.rename(self.root / "relocated")
        _winapi.CreateJunction(str(relocated), str(self.project))
        self.addCleanup(self.project.rmdir)
        self.assertEqual(self.apply(group)["done"], 0)
        self.assert_link_only()
        self.assertFalse((relocated / "_assets").exists())

    def rebuild_library(self):
        self.discover()
        with patch("library.openable_types",return_value={"png":"图片"}), \
             patch("library.menu_snapshot",return_value=({}, "fixture")), \
             patch("library.package_registration_stamp",return_value="fixture"), \
             patch.object(self.library,"resolve_apps",return_value=[]):
            self.library.rebuild(lambda message: None)

    def search(self, term):
        filters = LibraryFilter(text=term, relevance=True, work_titles=())
        return {Path(row.path) for row in self.library.page(filters, 0, 100)[2]}

    def assert_search_follows_move_and_undo(self):
        self.assertEqual(self.search("poster"), {self.shot})
        batch = self.apply(self.proposal("asset"))
        self.assertEqual((batch["done"],batch["issues"]), (1,[]), batch)
        self.assertEqual(self.search("poster"), {self.destination / self.shot.name})
        restored = self.desktop.organizer_undo(batch["id"])
        self.assertEqual((restored["undone"],restored["issues"]), (1,[]), restored)
        self.assertEqual(self.search("poster"), {self.shot})

    def test_current_library_tracks_both_operations(self):
        self.rebuild_library()
        # A subsequent catalog refresh replaces both the content and the virtual table.
        self.rebuild_library()
        self.assert_search_follows_move_and_undo()

    def test_legacy_index_without_fts(self):
        self.rebuild_library()
        with closing(self.library.connect()) as db, db:
            db.execute("DROP TRIGGER file_search_insert")
            db.execute("DROP TRIGGER file_search_delete")
            db.execute("DROP TABLE search_trigrams")
        self.assert_search_follows_move_and_undo()

    def test_stale_legacy_fts_repaired_once(self):
        self.rebuild_library()
        with closing(self.library.connect()) as db, db:
            old = self.inbox / "obsoleteword.txt"
            ghost = Entry("file:"+str(old).lower(),old.name,"文件","文档","txt",str(old),"",str(old),"fixture",0,"")
            self.library.insert(db,[ghost.values()])
            db.execute("DROP TRIGGER file_search_insert")
            db.execute("DROP TRIGGER file_search_delete")
            db.execute("DELETE FROM entries WHERE key=?", (ghost.key,))
            lost = self.inbox / "previously-unindexed.txt"
            row = Entry("file:"+str(lost).lower(),lost.name,"文件","文档","txt",str(lost),"",str(lost),"fixture",0,"")
            self.library.insert(db,[row.values()])
            self.assertEqual(db.execute("SELECT count(*) FROM search_trigrams WHERE search_trigrams MATCH 'obsoleteword'").fetchone()[0], 1)
        self.assertEqual(self.search("unindexed"), {lost})
        statements = []
        connect = self.library.connect

        def traced():
            db = connect()
            db.set_trace_callback(statements.append)
            return db

        with patch.object(self.library,"connect",side_effect=traced):
            self.assert_search_follows_move_and_undo()
        self.assertEqual(self.search("unindexed"), {lost})
        self.assertFalse(any("'rebuild'" in sql.lower() for sql in statements))
        self.assertTrue(self.library.migrate_search_batch(limit=1))
        # Re-open between batches. Apply and undo while the committed cursor lies
        # between the changed rows, including rowid reuse on the file writes.
        self.library = Library(self.catalog)
        self.desktop._library = self.library
        self.assert_search_follows_move_and_undo()
        while self.library.migrate_search_batch(limit=1):
            self.assertEqual(self.search("unindexed"), {lost})
        with closing(self.library.connect()) as db, db:
            self.assertEqual(db.execute("SELECT count(*) FROM search_trigrams WHERE search_trigrams MATCH 'obsoleteword'").fetchone()[0], 0)
            db.execute("INSERT INTO search_trigrams(search_trigrams,rank) VALUES ('integrity-check',1)")

    def test_locked_writer_queues_completed_move_and_restarts(self):
        self.rebuild_library()
        group = self.proposal("asset")
        with closing(self.library.connect()) as lock:
            lock.execute("BEGIN IMMEDIATE")
            batch = self.apply(group)
            self.assertEqual(batch["done"], 1)
            self.assertTrue((self.destination/self.shot.name).is_file())
            with closing(sqlite3.connect(self.library.file_queue)) as queue:
                self.assertEqual(queue.execute("SELECT count(*) FROM pending").fetchone()[0],1)
        self.library = Library(self.catalog)
        stop = threading.Event()
        def finish():
            stop.set()
            return False
        with patch.object(self.library, "migrate_search_batch", side_effect=finish):
            self.library.maintain_search(stop)
        self.assertEqual(self.search("poster"), {self.destination/self.shot.name})
        with closing(sqlite3.connect(self.library.file_queue)) as queue:
            self.assertEqual(queue.execute("SELECT count(*) FROM pending").fetchone()[0],0)

    def test_interrupted_acknowledgement_never_reapplies_a_committed_job(self):
        self.rebuild_library()
        with closing(sqlite3.connect(self.library.file_queue)) as queue, queue:
            queue.execute("""CREATE TRIGGER simulate_crash BEFORE DELETE ON pending
                             BEGIN SELECT raise(ABORT,'interrupted'); END""")
        self.library.sync_file_paths([self.shot],bento=True)
        self.assertFalse(self.search("poster"))
        with closing(sqlite3.connect(self.library.file_queue)) as queue, queue:
            self.assertEqual(queue.execute("SELECT count(*) FROM pending").fetchone()[0],1)
            queue.execute("DROP TRIGGER simulate_crash")
        lib = Library(self.catalog)
        with patch.object(lib,"_apply_file_paths",side_effect=AssertionError("job already committed")):
            self.assertTrue(lib._apply_next_file_job())
            self.assertFalse(lib._apply_next_file_job())

    def test_backfill_rolls_back_partial_batch_and_tracks_shortcut_sync(self):
        self.rebuild_library()
        app = Entry("app:one","before-shortcut","应用","办公","","shell:one","","","",0,"")
        with closing(self.library.connect()) as db, db:
            db.execute("DROP TRIGGER file_search_insert")
            db.execute("DROP TRIGGER file_search_delete")
            self.library.insert(db, [app.values()])
            db.execute("""CREATE TRIGGER fail_batch BEFORE UPDATE ON library_meta WHEN new.key='fts_cursor'
                          BEGIN SELECT raise(ABORT,'interrupted'); END""")
        with self.assertRaisesRegex(sqlite3.Error,"interrupted"):
            self.library.migrate_search_batch(limit=1)
        with closing(self.library.connect()) as db, db:
            self.assertFalse(db.execute("SELECT 1 FROM library_meta WHERE key='fts_cursor'").fetchone())
            db.execute("DROP TRIGGER fail_batch")
        self.assertEqual(self.search("before-shortcut"), {Path(app.path)})
        lib = Library(self.catalog)
        self.assertTrue(lib.migrate_search_batch(limit=2))
        changed = Entry("app:one","after-shortcut","应用","办公","","shell:two","","","",0,"")
        with closing(lib.connect()) as reader:
            reader.execute("BEGIN")
            self.assertEqual(reader.execute("SELECT path FROM entries WHERE key=?", (app.key,)).fetchone()[0],app.path)
            with (patch("library.menu_snapshot",return_value=({},"updated")), patch("library.openable_types",return_value={}),
                  patch("library.package_registration_stamp",return_value="updated"),
                  patch.object(lib,"resolve_apps",return_value=[changed.values()])):
                self.assertTrue(lib.sync_shortcuts())
            self.assertEqual(self.search("after-shortcut"), {Path(changed.path)})
            self.assertFalse(lib.migrate_search_batch())
            self.assertEqual(reader.execute("SELECT path FROM entries WHERE key=?", (app.key,)).fetchone()[0],app.path)
        self.assertFalse(self.search("before-shortcut"))
        self.assertEqual(self.search("after-shortcut"), {Path(changed.path)})
        with closing(lib.connect()) as db, db:
            db.execute("INSERT INTO search_trigrams(search_trigrams,rank) VALUES ('integrity-check',1)")

    def test_legacy_bento_rename_and_recycle(self):
        self.rebuild_library()
        with closing(self.library.connect()) as db, db:
            db.execute("DROP TRIGGER file_search_delete")
            db.execute("DROP TRIGGER file_search_insert")
        def mutate(action, path, name=""):
            key = "file:" + str(path).lower()
            token = self.desktop.bento_library_mutation_access(key)
            return self.desktop.bento_shell_action(action, "library", key, None, name, token)
        target = Path(mutate("rename",self.shot,"new-keyword.png"))
        self.assertEqual(self.search("keyword"), {target})
        self.assertFalse(self.search("poster"))
        def recycle(path, *, verify, record_receipt, verify_result):
            verify()
            fake = self.root / "fixture-bin.png"
            path.rename(fake)
            record_receipt(fake)
            verify_result(fake)
        with patch("windows_shell.recycle",side_effect=recycle):
            self.assertTrue(mutate("recycle",target))
        self.assertFalse(self.search("keyword"))
        self.assertFalse(self.library.migrate_search_batch())
        with closing(self.library.connect()) as db, db:
            db.execute("INSERT INTO search_trigrams(search_trigrams,rank) VALUES ('integrity-check',1)")
