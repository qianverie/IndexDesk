import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from overview_fixture import make_es, overview_fixture


class OverviewRefreshTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory(dir=Path.home() / "Documents")))
        self.api, self.apps = self.enterContext(overview_fixture(self.base))

    def refresh(self, **flags):
        receipt = self.api.refresh("", **flags)
        self.assertEqual(receipt["status"], "running")
        self.assertTrue(receipt["message"])
        deadline = time.monotonic() + 20
        while (job := self.api.job())["status"] == "running" and time.monotonic() < deadline:
            time.sleep(.025)
        self.assertEqual(job["id"], receipt["id"])
        self.assertEqual(job["status"], "done", job)
        self.assertTrue(job["appsReady"])
        return job

    def test_cold_start_and_repeat_local_refresh(self):
        self.assertFalse(self.api.summary()["appsReady"])
        with patch.object(self.api._catalog, "refresh", side_effect=AssertionError("unexpected full export")):
            self.refresh(rebuild_only=True, automatic=True)
            self.assertFalse(self.api.summary()["ready"])
            self.assertFalse(self.api.summary()["everythingConnected"])
            self.assertEqual(self.api.page({"kind":"应用"}, 0)["count"], 134)
            self.apps.pop()
            self.refresh()
            self.assertEqual(self.api.page({"kind":"应用"}, 0)["count"], 133)
            self.apps.pop()
            self.refresh(rebuild_only=True)
            self.assertEqual(self.api.page({"kind":"应用"}, 0)["count"], 132)
            self.assertTrue(self.api.organizer_workspace()["proposals"])

    def test_restore_export_and_keep_searchable_snapshot_offline(self):
        exe = make_es(self.base)
        self.api._window = Mock()
        self.api._window.create_file_dialog.return_value = [str(exe)]
        self.api.configure_index_source("", self.api.pick_index_tool(), verify=True)
        self.refresh(explicit_connection=True)
        summary = self.api.summary(True)
        self.assertTrue(summary["ready"] and summary["everythingConnected"])
        def file_count():
            return self.api.page({"kind":"文件", "text":"快照示例"}, 0)["count"]
        self.assertEqual(file_count(), 1)
        offline = exe.with_name("offline")
        offline.touch()
        self.apps.pop()
        self.refresh()
        summary_offline = self.api.summary(True)
        self.assertTrue(summary_offline["ready"])
        self.assertFalse(summary_offline["everythingConnected"])
        self.assertEqual(summary_offline["catalogTime"], summary["catalogTime"])
        self.assertEqual(self.api.page({"kind":"应用"}, 0)["count"], 133)
        self.assertEqual(file_count(), 1)
        with self.assertRaisesRegex(RuntimeError, "未连接"):
            self.api.configure_index_source("", str(exe), verify=True)
        offline.unlink()
        self.api.configure_index_source("", str(exe), verify=True)
        self.refresh(explicit_connection=True)
        self.assertNotEqual(self.api.summary()["catalogTime"], summary["catalogTime"])
        self.assertEqual(file_count(), 1)
