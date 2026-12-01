"""Exercise package discovery, content verification and review through the project store."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from projects import Projects


class Catalog:
    def __init__(self, data):
        self.data = data

    def connect(self):
        return sqlite3.connect(self.data / "catalog.sqlite3")


class ManifestProjectsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path.home() / "Documents", prefix="IndexDesk归类验收-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.catalog = Catalog(self.root)
        with closing(self.catalog.connect()) as db, db:
            db.execute("CREATE TABLE files(path PRIMARY KEY,name,extension,area,modified,size)")
            db.execute("CREATE TABLE meta(key PRIMARY KEY,value)")
            db.execute("INSERT INTO meta VALUES('time','test')")
        self.projects = Projects(self.catalog)

    def put(self, relative, data, area="个人文件夹"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        with closing(self.catalog.connect()) as db, db:
            db.execute("INSERT INTO files VALUES(?,?,?,?,?,?)",
                       (str(path), path.name, path.suffix[1:], area, "2026-11-30", len(data)))
        return path

    def by_anchor(self):
        self.projects.scan(force=True)
        return {Path(project["anchor"]): project for project in self.projects.list()}

    def members(self, project):
        return {Path(row["path"]): row for row in self.projects.detail(project["id"])}

    def test_model_package_keeps_versions_and_explicit_inputs_separate(self):
        common = self.put("shared/texture_02.png", b"shared")
        forbidden = self.put("stock/texture_03.png", b"system", "Windows 系统")
        model = {"Version": 3, "FileReferences": {
            "Moc": "actor.moc3", "Textures": ["texture_00.png", "../shared/texture_02.png",
                "../stock/texture_03.png", "https://example.invalid/x.png", r"\\host\share\x.png",
                "NUL.png", "foo.png:stream.png"], "Physics": "actor.physics3.json"}}
        groups = []
        for base in ["export", "backup/checkpoint"]:
            prefix = base + "/"
            moc = self.put(prefix + "actor.moc3", base.encode())
            texture = self.put(prefix + "texture_00.png", ("texture " + base).encode())
            physics = self.put(prefix + "actor.physics3.json", b"{}")
            anchor = self.put(prefix + "actor.model3.json", json.dumps(model).encode())
            groups.append((anchor, moc, texture, physics))
        self.put("export/qa.png", b"not an input")
        invalid = self.put("invalid/actor.model3.json", b'{"Version":2,"FileReferences":{"Moc":"x.moc3"}}')
        result = self.by_anchor()
        self.assertNotIn(invalid, result)
        for anchor, moc, texture, physics in groups:
            rows = self.members(result[anchor])
            verified = {p for p, row in rows.items() if row["role"] == "reference" and row["present"]}
            expected = {moc, texture, physics}
            if anchor.parent.name == "export":
                expected.add(common)
            self.assertEqual(verified, expected)
            self.assertNotIn(forbidden, rows)
            self.assertTrue(rows[moc]["dependency"] and rows[physics]["dependency"])
            self.assertFalse(rows[texture]["dependency"])
        self.assertIn("备份", result[groups[1][0]]["title"])

    def test_checksums_bind_content_revalidate_and_preserve_decisions(self):
        original = b"voice-v1"
        digest = hashlib.sha256(original).hexdigest()
        empty_hash = hashlib.sha256(b"").hexdigest()
        verified = self.put("Package/未命名.ckpt", original)
        empty = self.put("Package/empty.bin", b"")
        conflict = self.put("Package/冲突.bin", b"conflict")
        missing = self.root / "Package/gone.bin"
        self.put("outside.bin", original)
        anchor = self.put("Package/SHA256SUMS.txt",
            (f"{digest} *未命名.ckpt\n{empty_hash}  empty.bin\n{digest}  冲突.bin\n"
             f"{empty_hash}  冲突.bin\n{digest}  gone.bin\n{digest}  ../outside.bin\n").encode("utf-8-sig"))
        all_wrong = self.put("Wrong/SHA256SUMS", f"{empty_hash}  wrong.bin".encode())
        self.put("Wrong/wrong.bin", b"wrong")
        result = self.by_anchor()
        self.assertNotIn(all_wrong, result)
        project = result[anchor]
        self.assertEqual(project["kind"], "交付包")
        rows = self.members(project)
        self.assertEqual(rows[empty]["role"], "reference")
        self.assertEqual(rows[verified]["role"], "reference")
        self.assertEqual(rows[conflict]["role"], "suggested")
        self.assertFalse(rows[missing]["present"])
        self.assertNotIn(self.root / "outside.bin", rows)
        self.projects.decide(project["id"], rows[conflict]["key"], "excluded")

        # A stable full digest can be reused. A rewrite of the same length with a
        # restored modification time must still invalidate that cached digest.
        with patch("projects.hashlib.file_digest", wraps=hashlib.file_digest) as hashing:
            self.by_anchor()
            self.assertFalse(hashing.called)
        before = verified.stat()
        verified.write_bytes(b"voice-v2")
        os.utime(verified, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.projects = Projects(self.catalog)
        self.by_anchor()
        rows = self.members(project)
        self.assertEqual(rows[verified]["role"], "suggested")
        self.assertIn("不符", rows[verified]["evidence"])
        self.assertEqual(rows[conflict]["decision"], "excluded")
        verified.write_bytes(original)
        self.by_anchor()
        self.assertEqual(self.members(project)[verified]["role"], "reference")


if __name__ == "__main__":
    unittest.main()
