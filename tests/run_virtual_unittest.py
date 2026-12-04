"""Discover the complete unittest suite with isolated Windows state and hidden child processes."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


def guard_desktop(event, args):
    if event == "open" and isinstance(args[0], str) and args[0].lower().endswith(".lnk"):
        if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            raise AssertionError("shortcut write during headless verification")
    if event.startswith("os.startfile"):
        raise AssertionError("desktop dispatch during headless verification")
    if event == "subprocess.Popen":
        # Windows may pass CreateProcess a null applicationName and a quoted commandLine.
        executable = args[0] or re.match(r'(?:"([^"]+)"|(\S+))', args[1].lstrip())[0].strip('"')
        if "createshortcut" in str(args[1]).lower():
            raise AssertionError("shortcut dispatch during headless verification")
        if Path(executable).name.casefold() in {"explorer.exe", "msedge.exe", "msedgewebview2.exe", "chrome.exe"}:
            raise AssertionError("desktop dispatch during headless verification")


def main():
    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo))
    sys.addaudithook(guard_desktop)
    original = subprocess.Popen.__init__

    def hidden_child(proc, *args, **kwargs):
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
        return original(proc, *args, **kwargs)

    # Older organizer tests deliberately reject AppData and repository ancestors.
    # Give them a disposable ordinary user tree, including their own Documents.
    with tempfile.TemporaryDirectory(prefix="IndexDesk-headless-", dir=Path.home(), ignore_cleanup_errors=True) as temp:
        root = Path(temp)
        for sub in ("Documents", "Desktop", "Downloads", "AppData/Local/Temp", "AppData/Roaming", "Public"):
            (root/sub).mkdir(parents=True, exist_ok=True)
        env = {"USERPROFILE": temp, "PUBLIC": str(root/"Public"), "LOCALAPPDATA": str(root/"AppData/Local"),
               "APPDATA": str(root/"AppData/Roaming"), "TEMP": str(root/"AppData/Local/Temp"),
               "TMP": str(root/"AppData/Local/Temp"), "PYTHONDONTWRITEBYTECODE": "1"}
        with (patch.dict(os.environ, env), patch.object(tempfile, "tempdir", env["TEMP"]),
              patch.object(subprocess.Popen, "__init__", hidden_child),
              patch.dict(sys.modules, {"playwright.sync_api": None}),
              patch("library.shell_folder", side_effect=lambda key,fallback,public=False: Path(fallback)),
              patch("library.windows_apps", return_value={"links": [], "apps": []}),
              patch("windows_shell.readonly_menu", side_effect=AssertionError("menu during unit test")),
              patch("desktop.Desktop.run", side_effect=AssertionError("WebView during unit test"))):
            suite = unittest.defaultTestLoader.discover(str(repo/"tests"), pattern="test_*.py")
            result = unittest.TextTestRunner(verbosity=2).run(suite)
            passed = result.testsRun-len(result.skipped)-len(result.failures)-len(result.errors)
            print(f"run={result.testsRun} pass={passed} skip={len(result.skipped)} "
                  f"fail={len(result.failures)} error={len(result.errors)}", flush=True)
    if root.exists():
        # A system Shell extension can retain a handle to its own log after
        # the tests exit. Leave locked files alone and report the residue.
        print(f"Temporary profile retained {sum(p.is_file() for p in root.rglob('*'))} files after cleanup.",
              file=sys.stderr)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
