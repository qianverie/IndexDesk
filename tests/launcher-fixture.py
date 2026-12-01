"""Create user and public desktop entries for an isolated Windows launcher test."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from library import desktop_directories

profile=Path(sys.argv[1]).resolve()
root=profile.parent
desktop,public=desktop_directories(profile)
(profile/"test-desktop-roots.json").write_text(json.dumps([str(desktop),str(public)]),"utf8")
menu=Path(os.environ["APPDATA"])/"Microsoft/Windows/Start Menu/Programs"
tools=root/"launch-tools"
for folder in (desktop,public,menu,tools):
    assert folder.is_relative_to(root)
    folder.mkdir(parents=True,exist_ok=True)
source=tools/"LauncherProbe.cs"
source.write_text('using System;using System.IO;class Probe {static void Main(string[] a){File.AppendAllLines(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"receipt.txt"),a);}}',"utf8")
compiler=Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
subprocess.run([str(compiler),"/nologo","/target:winexe","/out:"+str(tools/"blue.exe"),str(source)],check=True)
for name in ("green.exe","git-http-fetch.exe"):
    shutil.copyfile(tools/"blue.exe",tools/name)
rows=[(desktop/"素材台 ★.lnk","blue.exe","blue"),(public/"素材台 ★.lnk","green.exe","green"),
      (desktop/"选项二.lnk","blue.exe","variant"),(public/"重复入口.lnk","blue.exe","blue"),
      (desktop/"不存在.lnk","missing.exe","none"),(desktop/"git-http-fetch.lnk","git-http-fetch.exe","helper"),
      (menu/"仅开始菜单.lnk","blue.exe","menu")]
env={**os.environ,"INDEXDESK_TEST_LINKS":json.dumps([[str(p),str(tools/exe),args] for p,exe,args in rows],ensure_ascii=False)}
subprocess.run(["powershell","-NoProfile","-NonInteractive","-Command",
                "$w=New-Object -ComObject WScript.Shell;foreach($r in (ConvertFrom-Json $env:INDEXDESK_TEST_LINKS)) {"
                "$s=$w.CreateShortcut($r[0]);$s.TargetPath=$r[1];$s.Arguments=$r[2];$s.Save()}"],
               env=env,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
