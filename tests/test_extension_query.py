import sqlite3
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from library import LibraryFilter


class ExtensionQueryTests(unittest.TestCase):
    def matches(self, text, **options):
        filters = LibraryFilter(text=text, relevance=True, **options)
        clause, args = filters.where()
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE entries (name, kind, category, extension, searchable)")
            db.executemany("INSERT INTO entries VALUES (?,?,?,?,?)", [
                ("one.png","文件","图片","png","one.png"),
                ("two.jpg","文件","图片","jpg","two.jpg in png directory"),
                ("PNG Tool","应用","办公","","png tool"),
            ])
            return [r[0] for r in db.execute("SELECT name FROM entries" + clause, args)]

    def test_extension_is_exact_and_case_insensitive(self):
        self.assertEqual(self.matches(" *.PNG "), ["one.png"])

    def test_extension_composes_with_scope(self):
        self.assertEqual(self.matches("*.png", extension="jpg"), [])
        self.assertEqual(self.matches("*.png", kind="应用"), [])

    def test_plain_text_still_searches_names_and_directories(self):
        self.assertEqual(len(self.matches("png")), 3)
