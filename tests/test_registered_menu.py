import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from library import Library, VIRTUAL_PREFIX


class RegisteredMenuTests(unittest.TestCase):
    def test_shell_identity_and_action(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            launch = base / "viewer.exe"
            console = base / "viewer.msc"
            launch.touch()
            console.touch()
            shortcuts = {}
            links = []

            def link(stem, title, target, arguments="", app_id=""):
                path = str(base / (stem + ".lnk"))
                Path(path).touch()
                shortcuts[path.lower()] = path
                links.append(dict(path=path, displayName=title, target=target, arguments=arguments, appId=app_id))
                return path

            primary = link("Viewer", "Viewer", str(launch), "/first")
            link("Second Viewer", "查看工具", str(launch), "/second")
            msc = link("Console", "管理工具", str(console))
            shell_id = "Microsoft.Windows.ControlPanel"
            shell = link("Control Panel", "控制面板", "", app_id=shell_id)
            link("Missing", "过期入口", str(base / "missing.exe"))
            link("Uninstall", "卸载旧程序", str(launch))
            link("Fake", "伪造入口", "", app_id="unregistered")
            link("Ambiguous", "查看工具", "")
            rows = [
                dict(Name="查看工具", AppID="Generated.Viewer", shellTarget=str(launch), arguments="/first"),
                dict(Name="管理工具", AppID="Generated.Console", shellTarget=str(console)),
                dict(Name="控制面板", AppID=shell_id, shellTarget="::{5399E694-6CE5-4D6C-8FCE-1D8870FDCBA0}"),
                dict(Name="另一个查看工具", AppID="Generated.Third", shellTarget=str(launch), arguments="/third"),
                dict(Name="独立应用", AppID="Example_abcdefghijklm!App"),
                dict(Name="查看工具", AppID="Other_abcdefghijklm!App"),
                dict(Name="程序说明", AppID="Generated.Readme", shellTarget=str(base / "readme.txt")),
            ]
            (base / "readme.txt").touch()
            lib = Library(SimpleNamespace(data=base))
            with patch("library.windows_apps", return_value={"links":links, "apps":rows}):
                results = lib.resolve_apps({}, {}, {}, {}, shortcuts)
            names = [r[1] for r in results]
            self.assertEqual(names.count("查看工具"), 3)
            self.assertEqual(len(results), 7)
            self.assertEqual([r[5] for r in results if r[1]=="管理工具"], [msc])
            self.assertEqual([r[5] for r in results if r[1]=="控制面板"], [shell])
            original = next(r for r in results if r[5]==primary)
            self.assertIn("viewer", original[-1])
            self.assertIn("alias:ckgj", original[-1])
            self.assertEqual(next(r[5] for r in results if r[1]=="另一个查看工具"),VIRTUAL_PREFIX+"Generated.Third")


if __name__ == "__main__":
    unittest.main()
