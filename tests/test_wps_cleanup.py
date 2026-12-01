"""Test only disposable WPS caches and documents. No installed office files are modified."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from catalog import Catalog
from cleanup import Cleanup

MAGIC = 0xfcfb6d1ba7725c30


def script_cache(path):
    path.mkdir(parents=True)
    index = path / "index-dir"
    index.mkdir()
    body = struct.pack("<QI", 0x656e74657220796f, 9) + bytes(28)
    (index / "the-real-index").write_bytes(struct.pack("<II", len(body), zlib.crc32(body)) + body)
    (path / "index").write_bytes(struct.pack("<QIIII", MAGIC, 9, 0, 0, 0))
    entry = path / "0123456789abcdef_0"
    entry.write_bytes(struct.pack("<QIIII", MAGIC, 5, 3, 0, 0) + b"key" + b"x" * 16384
                      + struct.pack("<QIIII", 0xf4fa6f45970d41d8, 0, 0, 0, 0))
    return entry


class OfficeCacheTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.profile = self.base / "profile"
        self.profile.mkdir()
        self.local = self.base / "Local"
        root = self.base / "Roaming/kingsoft/wps/addons/data/win-i386"
        self.js = root / "cef/1/docers/Code Cache/js"
        self.wasm = root / "cef_high/1/promeapps/cookie/Code Cache/wasm"
        self.script = script_cache(self.js)
        script_cache(self.wasm)
        self.guarded = {}
        self.engine = Cleanup(self.profile,self.local,lambda: self.guarded,Catalog(self.profile))
        self.processes = patch.object(self.engine, "running_browsers", return_value=set()).start()
        self.addCleanup(patch.stopall)

    def rows(self):
        return {Path(r["path"]): r for r in self.engine.scan()}

    def test_opening_a_cache_member_during_scan_protects_the_group(self):
        inspect=self.engine.groups.inspect
        with ThreadPoolExecutor(1) as pool:
            def open_after_inspection(path,source,ctx):
                result=inspect(path,source,ctx)
                if path==self.js:
                    pool.submit(self.engine.observed,self.script).result(timeout=3)
                return result
            with patch.object(self.engine.groups,"inspect",side_effect=open_after_inspection):
                protected=self.rows()[self.js]
        self.assertEqual(protected["kind"],"protect")
        self.assertNotIn("id",protected)
        self.assertTrue(self.script.is_file())

    def test_registered_names_and_real_entries(self):
        rows = self.rows()
        audit = self.engine.sources().coverage.report(list(rows.values()), ["WPS Office (12.1.0.30310)"], [
            ("QQBrowser",r"E:\Tencent\QQBrowser\QQBrowser.exe"), ("wps",r"C:\files\office6\wps.exe"),
            ("QQBrowser helper",r"C:\tools\QQBrowserHelper.exe")])
        apps = {a["name"]: a["owners"] for a in audit["apps"]}
        self.assertIn("QQ浏览器 网页缓存", apps["QQBrowser"])
        self.assertEqual(apps["WPS Office (12.1.0.30310)"], ["WPS Office 脚本编译缓存"])
        self.assertEqual(apps["wps"], apps["WPS Office (12.1.0.30310)"])
        self.assertFalse(apps["QQBrowser helper"])
        wrong = self.engine.sources().coverage.report([], [], [("QQBrowser",r"C:\docs\my copy.lnk"),
                ("wps",r"C:\scripts\wps.bat"),("WPS Office",r"shell:AppsFolder\Unrelated.App_0123456789abc!App")])
        self.assertTrue(all(not a["owners"] for a in wrong["apps"]))

    def test_batch_restore_and_document_boundaries(self):
        documents = [self.js.parents[1] / "Cache/Cache_Data/index",
                     self.js.parents[1] / "cookies", self.js.parents[1] / "用户草稿.docx",
                     self.base / "Local/Kingsoft/WPS Cloud Files/云文档.docx"]
        for doc in documents:
            doc.parent.mkdir(parents=True, exist_ok=True)
            doc.write_bytes(b"original user data")
        other = self.js.parents[2] / "unknown-addon/Code Cache/js"
        script_cache(other)
        def contents():
            return {p: hashlib.sha256(p.read_bytes()).digest() for folder in (self.js,self.wasm)
                    for p in folder.rglob("*") if p.is_file()}
        original = contents()
        rows = self.rows()
        eligible = {p for p,r in rows.items() if r.get("id")}
        self.assertEqual(eligible, {self.js,self.wasm})
        ids = [rows[p]["id"] for p in (self.js,self.wasm)]
        amounts = sum(rows[p]["allocated"] for p in eligible)
        self.assertGreater(amounts, 0)
        result = self.engine.move(ids)
        self.assertTrue(all(r["ok"] for r in result))
        self.assertEqual(sum(r["bytes"] for r in result), amounts)
        self.assertFalse(any(p.exists() for p in eligible))
        self.assertTrue(all(d.read_bytes() == b"original user data" for d in documents))
        self.assertTrue(other.is_dir())
        reopened = Cleanup(self.profile,self.local,lambda: self.guarded,Catalog(self.profile))
        with patch.object(reopened,"running_browsers",return_value=set()):
            result = reopened.finish([r["id"] for r in reopened.held()], "restore")
        self.assertTrue(all(r["ok"] for r in result))
        self.assertEqual(contents(), original)

    def test_busy_unknown_and_changed_content(self):
        for running in ({"wps.exe"},{"wpscloudsvr.exe"},{"et.exe"},{"wpp.exe"},None):
            with self.subTest(running=running):
                self.processes.return_value=running
                row=self.rows()[self.js]
                self.assertEqual(row["kind"],"protect")
                self.assertFalse("allocated" in row or "id" in row)
        self.processes.return_value=set()
        self.guarded[self.script]=["设计项目"]
        self.assertEqual(self.rows()[self.js]["kind"],"protect")
        self.guarded.clear()
        marked=self.rows()[self.js]["id"]
        self.processes.return_value={"wpscloudsvr.exe"}
        self.assertFalse(self.engine.move([marked])[0]["ok"])
        self.processes.return_value=set()
        marked=self.rows()[self.js]["id"]
        before=self.script.stat()
        self.script.write_bytes(b"X"*before.st_size)
        os.utime(self.script,ns=(before.st_atime_ns,before.st_mtime_ns))
        self.assertFalse(self.engine.move([marked])[0]["ok"])
        self.assertTrue(self.script.is_file())
        self.assertEqual(self.rows()[self.js]["kind"],"protect")
        index_file=self.wasm/"index-dir/the-real-index"
        damaged=bytearray(index_file.read_bytes());damaged[-1]^=1;index_file.write_bytes(damaged)
        self.assertEqual(self.rows()[self.wasm]["kind"],"protect")
        self.assertFalse(self.engine.held())

    def test_vault_recheck_before_permanent_cleanup(self):
        rows=self.rows()
        self.assertTrue(all(r["ok"] for r in self.engine.move([rows[self.js]["id"],rows[self.wasm]["id"]])))
        held={Path(r["path"]):r["id"] for r in self.engine.held()}
        result=self.engine.finish([held[self.wasm]],"purge")[0]
        self.assertTrue(result["ok"],result)
        self.assertEqual(result["bytes"],rows[self.wasm]["allocated"])
        vaulted=next(path for path in self.engine.vault.rglob(self.script.name))
        before=vaulted.stat()
        data=b"X"*before.st_size
        vaulted.write_bytes(data)
        os.utime(vaulted,ns=(before.st_atime_ns,before.st_mtime_ns))
        self.assertFalse(self.engine.finish([held[self.js]],"purge")[0]["ok"])
        self.assertTrue(self.engine.finish([held[self.js]],"restore")[0]["ok"])
        self.assertEqual(self.script.read_bytes(),data)

    def test_interrupted_cleanup_accounts_only_for_removed_allocations(self):
        second=self.js/"fedcba9876543210_0"
        second.write_bytes(self.script.read_bytes())
        row=self.rows()[self.js]
        key=row["id"]
        self.assertTrue(self.engine.move([key])[0]["ok"])
        entries=[next(self.engine.vault.rglob(name)) for name in (self.script.name,second.name)]
        dispose=self.engine.groups._dispose
        def interrupt_after_one(handle):
            if any(not path.exists() for path in entries):
                raise OSError("测试中断")
            dispose(handle)
        with patch.object(self.engine.groups,"_dispose",side_effect=interrupt_after_one):
            partial=self.engine.finish([key],"purge")[0]
        self.assertFalse(partial["ok"])
        self.assertEqual(partial["id"],key)
        self.assertEqual(sum(p.exists() for p in entries),1)
        self.assertGreater(partial["bytes"],0)
        self.assertGreater(partial["heldBytes"],0)
        self.assertEqual(partial["bytes"]+partial["heldBytes"],row["allocated"])
        self.assertEqual(self.engine.held()[0]["allocated"],partial["heldBytes"])
        retry=self.engine.finish([key],"purge")[0]
        self.assertTrue(retry["ok"],retry)
        self.assertEqual(retry["bytes"],partial["heldBytes"])
        self.assertFalse(self.engine.held())


if __name__ == "__main__":
    unittest.main()
