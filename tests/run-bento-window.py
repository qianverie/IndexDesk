"""Run a Bento UI audit against an isolated, real WebView2 window (requires Node 22+)."""
import argparse
from contextlib import ExitStack
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(ROOT))

from catalog import APP, Catalog, Everything, Rules
from desktop import Desktop
from library import Library
from preferences import Preferences
from projects import Projects
import main


def pin_windows_tools(prefs, indexed, extra_shortcuts=0):
    # Resolve actual Shell links in this fixture's private Start Menu.
    menu=Path(os.environ["APPDATA"])/"Microsoft/Windows/Start Menu/Programs"
    menu.mkdir(parents=True,exist_ok=True)
    tools={"记事本":"notepad", "任务管理器":"Taskmgr", "资源监视器":"resmon", "字符映射表":"charmap",
           "屏幕键盘":"osk", "远程桌面":"mstsc", "系统信息":"msinfo32", "磁盘清理":"cleanmgr",
           "放大镜":"Magnify", "性能监视器":"perfmon", "音量合成器":"SndVol", "DirectX 诊断":"dxdiag",
           "优化驱动器":"dfrgui", "控制面板":"control"}
    system=Path(os.environ["SystemRoot"])/"System32"
    targets=[[str(menu/(label+".lnk")),str(system/(exe+".exe")),""] for label,exe in tools.items()]
    prefs.save({"pinned":["shortcut:"+path.lower() for path,_,_ in targets]})
    for i in range(extra_shortcuts):
        note=indexed/f"工作记录-{i}.txt"
        targets.append([str(menu/f"工作记录 {i:02}.lnk"),str(system/"notepad.exe"),f'"{note}"'])
    script=("$w=New-Object -ComObject WScript.Shell; "
            "foreach($link in (ConvertFrom-Json $env:INDEXDESK_TEST_LINKS)) {"
            "$s=$w.CreateShortcut($link[0]);$s.TargetPath=$link[1];$s.Arguments=$link[2];$s.Save()}")
    subprocess.run(["powershell","-NoProfile","-NonInteractive","-Command",script],check=True,
                   env={**os.environ,"INDEXDESK_TEST_LINKS":json.dumps(targets)})


def seed(profile, documents, audit):
    catalog = Catalog(profile)
    library = Library(catalog)
    prefs = Preferences(profile)
    prefs.save({"theme": "timeline" if audit=="bento-layout" else "bento", "auto_refresh": False, "bento_motion": "reduced"})
    indexed = documents / "索引样本"
    indexed.mkdir()
    if audit in ("bento-layout","bento-workflows","launcher-pointer"):
        pin_windows_tools(prefs,indexed,85 if audit=="bento-workflows" else 0)
    if audit == "home-chronology":
        subprocess.run([sys.executable, str(TESTS / "home-chronology-fixture.py"), str(profile), str(indexed)], check=True)
        os.environ["INDEXDESK_CHRONOLOGY_EXPECTED"] = str(profile / "expected.json")
    elif audit in ("bento-workflows","launcher-pointer"):
        listing = profile / "listing.csv"
        with listing.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            writer.writerow(["Filename", "Size", "Date Modified"])
            for i in range(127):
                path = indexed / (f"工作记录-{i}.txt" if i < 126 else "本周的图.png")
                path.write_bytes(b"fixture")
                writer.writerow([str(path), path.stat().st_size, int((time.time()+11644473600)*10**7)])
        catalog.import_listing(listing, Rules(APP/"分类规则.json"), Everything(profile,""), lambda _: None)
        library.rebuild(lambda _: None)
    else:
        library.rebuild(lambda _: None, apps_only=True)
    inbox = documents / "待归档"
    inbox.mkdir()
    for label in ["交付说明.txt", "产品笔记.txt", "调研记录.txt", "预算表.csv"]:
        (inbox/label).write_text(label, encoding="utf8")
    from PIL import Image
    for label,color in [("配色稿.png","#50846d"),("封面草案.png","#e9ba61")]:
        Image.new("RGB",(80,48),color).save(inbox/label)
    desktop = Desktop(catalog, library, Everything(profile, "", profile/"missing"/"es.exe"))
    desktop.organizer_config({**desktop.organizer_config(), "inboxes": [str(inbox)],
                              "archive": str(documents/"归档"), "days": 0})
    if audit == "bento-layout":
        project = documents/"春季画册"
        project.mkdir()
        anchor = project/"设计说明.txt"
        anchor.write_text("春季画册", encoding="utf8")
        Projects(catalog).create_and_attach(project.name, str(project), str(anchor))


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", choices=["bento-layout", "organizer-window", "home-chronology", "bento-workflows", "launcher-pointer"])
    parser.add_argument("--captures", type=Path)
    parser.add_argument("--node", default="node")
    parser.add_argument("--everything-dir", type=Path, help="Start a private Everything instance indexing only the fixture")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="Bento-", dir=Path.home()/"Documents", ignore_cleanup_errors=True) as directory:
        root = Path(directory)
        profile = root/"profile"
        documents = root/"Documents"
        documents.mkdir()
        profile.mkdir()
        for key, folder in {"USERPROFILE": root, "PUBLIC": root/"Public", "APPDATA": root/"Roaming",
                            "ProgramData":root/"Shared"}.items():
            folder.mkdir(exist_ok=True)
            os.environ[key] = str(folder)
        os.environ["PYTHONPATH"] = str(ROOT)
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
        seed(profile, documents, args.audit)
        os.environ.pop("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", None)
        original_run = Desktop.run
        result = []
        def audited_run(desktop, start_hook, **options):
            def audit():
                start_hook()
                win = desktop._window
                try:
                    win.events.loaded.wait()
                    from System import Action
                    def audit_zoom(factor):
                        win.native.Invoke(Action(lambda: setattr(win.native.webview, "ZoomFactor", float(factor))))
                    win.expose(audit_zoom)
                    cmd = [args.node, str(TESTS/"bento-window-driver.mjs"), args.audit,
                           sys.executable, str(profile)]
                    if args.captures:
                        args.captures.mkdir(exist_ok=True, parents=True)
                        cmd.append(str(args.captures.resolve()))
                    with subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          encoding="utf8") as driver:
                        for line in driver.stdout:
                            request=json.loads(line)
                            try:
                                tasks=[]
                                def invoke():
                                    core=win.native.webview.CoreWebView2
                                    tasks.append(core.CallDevToolsProtocolMethodAsync(request["method"],json.dumps(request["params"])))
                                win.native.Invoke(Action(invoke))
                                response={"result":json.loads(tasks[0].GetAwaiter().GetResult())}
                            except Exception as exc:
                                response={"error":str(exc)}
                            driver.stdin.write(json.dumps({"id":request["id"], **response})+"\n")
                            driver.stdin.flush()
                        result.append(driver.wait())
                finally:
                    win.events.closing -= desktop._close
                    win.destroy()
            return original_run(desktop, start_hook=audit, **options)
        with ExitStack() as stack:
            es=profile/"missing"/"es.exe" if shutil.which("es.exe") or (APP/"es.exe").exists() else None
            instance=""
            if args.everything_dir:
                es=args.everything_dir/"es.exe"
                instance=root.name
                config=root/"Everything.ini"
                config.write_text("[Everything]\nrun_as_admin=0\nshow_tray_icon=0\nauto_include_fixed_volumes=0\n"
                                  "auto_include_removable_volumes=0\nauto_include_fixed_refs_volumes=0\n"
                                  f'folders="{str(documents).replace(chr(92),chr(92)*2)}"\nfolder_monitor_changes=1\n',
                                  encoding="utf-8-sig")
                everything=[str(args.everything_dir/"Everything.exe"),"-instance",instance]
                service=subprocess.Popen([*everything,"-config",str(config),"-db",str(root/"Everything.db"),"-startup"])
                stack.callback(service.wait, 15)
                stack.callback(subprocess.run,[*everything,"-quit"],timeout=10)
            sys.argv = ["main.py", "--data-dir", str(profile), "--instance", instance]
            if es:
                sys.argv.extend(["--es",str(es)])
            stack.enter_context(patch.object(Desktop, "run", audited_run))
            main.main()
        return result[0] if result else 1


if __name__ == "__main__":
    sys.exit(run())
