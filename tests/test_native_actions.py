from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from overview_fixture import overview_fixture


class NativeActions(unittest.TestCase):
    def test_open_select_and_copy_use_the_indexed_file(self):
        with tempfile.TemporaryDirectory(dir=Path.home() / "Documents") as tmp:
            base = Path(tmp)
            with overview_fixture(base) as (api, _):
                api.refresh("", automatic=True)
                deadline = time.monotonic() + 25
                while api.job()["status"] == "running" and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertEqual(api.job()["status"], "done", api.job())
                file = base / "Desktop" / "整理样本.txt"
                item, = api.page({"kind": "文件", "text": file.name}, 0)["items"]
                self.assertTrue(item["locatable"])
                self.assertEqual(Path(item["path"]), file)
                with patch("desktop.os.startfile") as start, patch("desktop.subprocess.Popen") as popen, \
                        patch.object(api, "_clipboard", side_effect=lambda value: value) as clipboard:
                    api.open_item(item["key"])
                    start.assert_called_once_with(str(file))
                    api.locate(item["key"])
                    popen.assert_called_once_with(["explorer.exe", "/select,", str(file)])
                    self.assertEqual(api.copy_path(item["key"]), str(file))
                    clipboard.assert_called_once_with(str(file))
