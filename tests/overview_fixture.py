"""Isolated Windows registrations and an optional executable Everything CLI fixture."""
import csv
import os
import subprocess
import threading
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

from catalog import Catalog, Everything
from desktop import Desktop
from library import Library, VIRTUAL_PREFIX


@contextmanager
def overview_fixture(base, *, create_desktop=None):
    catalog = Catalog(base / "profile")
    for directory in ("AppData/Local", "AppData/Roaming"):
        (base / directory).mkdir(parents=True)
    for folder in ("Desktop", "Downloads", "Documents"):
        (base / folder).mkdir()
    (base / "Desktop" / "整理样本.txt").write_text("sample", encoding="utf8")
    builtins = [
        ("记事本", "notepad"), ("字符映射表", "charmap"), ("放大镜", "magnify"),
        ("画图", "mspaint"), ("计算器", "calc"), ("屏幕键盘", "osk"),
        ("录音设置", "sndvol"), ("截图工具", "SnippingTool"), ("任务管理器", "taskmgr"),
        ("画面校准", "dccw"), ("系统信息", "msinfo32"), ("磁盘清理", "cleanmgr"),
    ]
    apps, pins = [], []
    for index, (name, exe) in enumerate(builtins):
        path = Path(os.environ["WINDIR"]) / "System32" / (exe + ".exe")
        app_id = str(path) if path.is_file() else f"Overview_{index}!App"
        apps.append({"Name": name, "AppID": app_id})
        pins.append("app:" + (app_id if path.is_file() else VIRTUAL_PREFIX + app_id).lower())
    apps.extend({"Name":f"工作应用 {i:03}", "AppID":f"Overview_{i}!App"} for i in range(len(apps), 134))
    with ExitStack() as stack:
        for module in ("library", "desktop", "organizer_rules", "native_index"):
            stack.enter_context(patch(module + ".shell_folder", side_effect=lambda key, default, **kw:base / default.name))
        stack.enter_context(patch("library.start_menu_directories", return_value=[]))
        stack.enter_context(patch("library.windows_apps", side_effect=lambda *a, **kw:{"apps":apps, "links":[]}))
        stack.enter_context(patch.dict(os.environ, {"LOCALAPPDATA":str(base / "local"), "APPDATA":str(base / "roaming"),
                          "USERPROFILE": str(base), "PUBLIC": str(base / "public")}))
        if create_desktop is None:
            api = Desktop(catalog, Library(catalog), Everything(catalog.data, "", base / "absent" / "es.exe"))
        else:
            api = create_desktop(catalog)
        api._preferences.save({"pinned":pins})
        stack.callback(api._previews.shutdown)
        try:
            yield api, apps
        finally:
            # A completed refresh can still have project and asset scans using the fixture databases.
            while workers := [thread for thread in threading.enumerate()
                              if getattr(getattr(thread, "_target", None), "__self__", None) is api]:
                for thread in workers:
                    thread.join(30)
                    assert not thread.is_alive(), thread.name


def make_es(base):
    """Execute a private CLI with a controllable IPC probe and real CSV output."""
    tool = base / "tools"
    tool.mkdir()
    source = tool / "Fixture.cs"
    source.write_text('''using System;
using System.IO;
class Fixture {
    static int Main(string[] args) {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        if (File.Exists(Path.Combine(dir, "offline"))) return 8;
        if (Array.IndexOf(args, "-get-everything-version") >= 0) return 0;
        if (File.Exists(Path.Combine(dir, "export-error"))) return 8;
        int dest = Array.IndexOf(args, "-export-csv");
        if (dest < 0 || dest+1 >= args.Length) return 1;
        if (Path.GetFileName(args[dest+1]) == "everything.csv") {
            int instance = Array.IndexOf(args, "-instance");
            File.AppendAllLines(Path.Combine(dir, "exports.txt"),
                new string[] { instance < 0 ? "(default)" : args[instance+1] });
        }
        File.Copy(Path.Combine(dir, "files.csv"), args[dest+1], true);
        return 0;
    }
}''', encoding="utf8")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    exe = tool / "es.exe"
    subprocess.run([str(compiler), "/nologo", "/out:" + str(exe), str(source)], check=True,
                   capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    sample = base / "Documents" / "快照示例.txt"
    sample.write_text("snapshot", encoding="utf8")
    with (tool / "files.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Filename", "Size", "Date Modified"])
        writer.writerow([str(sample), sample.stat().st_size, "133800000000000000"])
    return exe
