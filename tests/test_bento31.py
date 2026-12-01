import os
from pathlib import Path
import sys
from contextlib import closing
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from preferences import Preferences
from projects import Projects
from library import LibraryFilter


class Bento31(unittest.TestCase):
    def test_layout_visibility_and_pin_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            prefs=Preferences(Path(temp))
            old=str(Path(temp)/"old.png")
            new=str(Path(temp)/"new.png")
            saved=prefs.save({"bento_layout":"compact","bento_motion":"reduced","bento_thumbs":False,"hidden_apps":["app:one","file:bad"],
                              "pinned":["file:"+old.lower()]})
            self.assertEqual(saved["hidden_apps"],["app:one"])
            self.assertFalse(saved["win_key_launcher"])
            prefs.file_changed(old,new)
            self.assertEqual(prefs.read()["pinned"],["file:"+new.lower()])
            prefs.file_changed(new,None)
            self.assertFalse(prefs.read()["pinned"])
            self.assertEqual(prefs.read()["bento_layout"],"compact")
            clause,args=LibraryFilter(hidden_apps=("app:one",)).where()
            self.assertIn("NOT IN",clause)
            self.assertIn("app:one",args)

    def test_project_rename_archive_restore(self):
        with tempfile.TemporaryDirectory() as temp:
            store=Projects(SimpleNamespace(data=Path(temp)))
            store.initialize()
            with closing(store.connect()) as db, db:
                db.execute("INSERT INTO project VALUES(?,?,?,?,?)",("p","原名","手动项目",temp,""))
            store.display_action("p","rename","样片交付")
            self.assertEqual(store.search("样片交付")[0]["id"],"p")
            store.display_action("p","archive")
            self.assertFalse(store.list())
            self.assertFalse(store.search("样片"))
            self.assertEqual(store.archived()[0]["title"],"样片交付")
            store.initialize()
            store.display_action("p","restore")
            self.assertEqual(store.list()[0]["title"],"样片交付")
            self.assertTrue(Path(temp).is_dir())
