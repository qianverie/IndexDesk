from contextlib import closing
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from catalog import Catalog
from library import Library, LibraryFilter


class ApplicationChangesTest(unittest.TestCase):
    def test_independent_menu_registration_targets_and_portable_files(self):
        with TemporaryDirectory(dir=Path.home()/"Documents",prefix="IndexDesk应用验收-") as tmp:
            root = Path(tmp)
            cat = Catalog(root/"profile")
            with closing(cat.connect()) as db, db:
                db.execute("CREATE TABLE files(path,name,extension,area,size,modified,drive)")
                db.execute("INSERT INTO meta VALUES ('time','2026-11-30')")
            lib = Library(cat)
            menu = root/"Programs"
            menu.mkdir()
            links, registered, files = [], [], []
            clock = [500.]
            def inventory(previous):
                signature = json.dumps(files,ensure_ascii=False)
                return signature, None if signature==previous else list(files)
            source = SimpleNamespace(application_files=inventory)
            def refresh():
                clock[0] += 4
                return lib.sync_shortcuts(source)
            def matches(name):
                f = LibraryFilter(kind="应用",text=name,relevance=True)
                return {row.path for row in lib.page(f,0,100)[2]}
            def menu_snapshot(home):
                paths = {row["path"].lower():row["path"] for row in links}
                return paths, json.dumps(sorted(paths))
            self.enterContext(patch("library.menu_snapshot", side_effect=menu_snapshot))
            self.enterContext(patch("library.start_menu_links", side_effect=lambda _: [r["path"] for r in links]))
            shell = {"links":links,"apps":registered}
            executable = Path(sys.base_prefix)/"pythonw.exe"
            self.assertTrue(executable.is_file())
            with patch("library.start_menu_directories",return_value=[menu]), patch("library.desktop_directories",return_value=[]), \
                 patch("library.windows_apps",return_value=shell), patch("library.monotonic",side_effect=lambda:clock[0]):
                lib.rebuild(lambda message:None)
                first = root/"LaunchTarget.exe"
                shutil.copyfile(executable,first)
                for key in ("one","two"):
                    link = menu/key/"Profile Desk.lnk"
                    link.parent.mkdir()
                    links.append({"path":str(link),"target":str(first),"arguments":"--profile "+key})
                refresh()
                self.assertEqual(matches("Profile Desk"),{item["path"] for item in links})
                first.unlink()
                refresh()
                self.assertEqual(matches("Profile Desk"),set())
                shutil.copyfile(executable,first)
                refresh()
                self.assertEqual(len(matches("Profile Desk")),2)
                program = root/"OrbitStudio"/"OrbitStudio.exe"
                program.parent.mkdir()
                shutil.copyfile(executable,program)
                def row(p):
                    return (str(p),p.name,"exe","磁盘上的其他位置",p.stat().st_size,"2026-11-30")
                files.append(row(program))
                refresh()
                self.assertEqual(matches("OrbitStudio"),{str(program)})
                updated = root/"v2"/program.parent.name/program.name
                updated.parent.mkdir(parents=True)
                program.rename(updated)
                files[:]=[row(updated)]
                refresh()
                self.assertEqual(matches("OrbitStudio"),{str(updated)})
                with patch.object(source,"application_files",side_effect=RuntimeError("offline")):
                    updated.rename(program)
                    refresh()
                    self.assertEqual(matches("OrbitStudio"),set())
                    program.rename(updated)
                    refresh()
                    self.assertEqual(matches("OrbitStudio"),{str(updated)})
                package = {"Name":"Orbit Package","AppID":"OrbitStudio_id!App"}
                registered.append(package)
                with patch("library.package_registration_stamp",return_value="updated"):
                    refresh()
                    self.assertEqual(matches("Orbit Package"),{"shell:AppsFolder\\"+package["AppID"]})
                registered.clear()
                shell["appsError"]="temporarily unavailable"
                with self.assertRaises(RuntimeError):refresh()
                self.assertEqual(len(matches("Orbit Package")),1)
                del shell["appsError"]
                refresh()
                self.assertFalse(matches("Orbit Package"))
                links.clear()
                updated.unlink()
                files.clear()
                refresh()
                self.assertFalse(matches("OrbitStudio")|matches("Profile Desk"))


if __name__=="__main__":
    unittest.main()
