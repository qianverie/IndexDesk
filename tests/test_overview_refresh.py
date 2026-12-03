import time
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from overview_fixture import make_es, overview_fixture
from catalog import PORTABLE_INSTANCE, read_source_options, save_source_options


class OverviewRefreshTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory(prefix="IndexDeskTest-", dir=Path.home())))
        self.api, self.apps = self.enterContext(overview_fixture(self.base))

    def refresh(self, expected="done", **flags):
        receipt = self.api.refresh("", **flags)
        self.assertEqual(receipt["status"], "running")
        self.assertTrue(receipt["message"])
        deadline = time.monotonic() + 20
        while (job := self.api.job())["status"] == "running" and time.monotonic() < deadline:
            time.sleep(.025)
        self.assertEqual(job["id"], receipt["id"])
        self.assertEqual(job["status"], expected, job)
        self.assertTrue(self.api.summary()["appsReady"])
        return job

    def configure(self, exe, instance=""):
        self.api._window = Mock()
        self.api._window.create_file_dialog.return_value = [str(exe)]
        return self.api.configure_index_source(instance, self.api.pick_index_tool(), verify=True)

    def test_partial_configuration_merges_latest_disk_values(self):
        data = self.api._source.data
        exe = make_es(self.base)
        # The live source still has the startup instance and a missing tool.
        save_source_options(data, "saved-instance", str(exe))
        saved = self.api.configure_index_source("", None)
        self.assertEqual((saved["source"], saved["indexTool"]), ("", str(exe)))
        self.assertEqual(read_source_options(data), {"instance": "", "es": str(exe)})

        save_source_options(data, "newer-instance", str(exe))
        cleared = self.api.configure_index_source(None, "")
        self.assertEqual((cleared["source"], cleared["indexTool"]), ("newer-instance", ""))
        self.assertEqual(read_source_options(data), {"instance": "newer-instance", "es": ""})

    def test_missing_tool_offline_instance_and_online_export_failure(self):
        missing = self.refresh(expected="error", explicit_connection=True)
        self.assertIn("es.exe", missing["message"])
        self.assertFalse(self.api.summary()["everythingConnected"])
        exe = make_es(self.base)
        self.configure(exe)
        self.refresh()
        previous = self.api.summary()["catalogTime"]
        offline = exe.with_name("offline")
        offline.touch()
        self.assertIn("未连接", self.refresh(expected="error", explicit_connection=True)["message"])
        self.assertFalse(self.api.summary()["everythingConnected"])
        offline.unlink()
        exe.with_name("export-error").touch()
        self.assertIn("导出失败（8）", self.refresh(expected="error")["message"])
        summary = self.api.summary()
        self.assertTrue(summary["everythingConnected"])
        self.assertEqual(summary["catalogTime"], previous)
        self.assertEqual(self.api.page({"kind":"文件", "text":"快照示例"}, 0)["count"], 1)

    def test_stale_refresh_argument_uses_saved_instance_without_writing(self):
        exe = make_es(self.base)
        saved = self.configure(exe, PORTABLE_INSTANCE)
        with patch("desktop.save_source_options") as write:
            for automatic in (True, False):
                job = self.refresh(automatic=automatic)
                self.assertEqual(job["sourceRevision"], saved["sourceRevision"])
                self.assertEqual(job["source"], PORTABLE_INSTANCE)
                with closing(self.api._catalog.connect()) as db:
                    self.assertEqual(db.execute("SELECT value FROM meta WHERE key='source'").fetchone()[0],
                                     PORTABLE_INSTANCE)
            write.assert_not_called()
        self.assertEqual(read_source_options(self.api._source.data), {"instance":PORTABLE_INSTANCE, "es":str(exe)})

    def test_cold_start_and_repeat_local_refresh(self):
        self.assertFalse(self.api.summary()["appsReady"])
        with patch.object(self.api._catalog, "refresh", side_effect=AssertionError("unexpected full export")):
            self.refresh(rebuild_only=True, automatic=True)
            self.assertTrue(self.api.summary()["ready"])
            self.assertEqual(self.api.summary()["indexMode"], "native")
            self.assertEqual(self.api.page({"kind":"文件", "text":"整理样本"}, 0)["count"], 1)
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
        self.configure(exe)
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
