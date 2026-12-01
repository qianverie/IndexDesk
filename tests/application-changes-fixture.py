"""Create and alter only the disposable installation used by the Windows window test."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

profile=Path(os.environ["INDEXDESK_TEST_PROFILE"]).resolve()
area=Path(os.environ["INDEXDESK_APP_TEST_AREA"]).resolve()
assert area.parent==Path.home()/"Documents" and area.name.startswith("IndexDesk应用变更-")
assert profile.name=="profile" and profile.parent.name.startswith("bento-ux-check-")
host=area/"payload"/"DeskEngine.exe"
portable=area/"QiyunDeskStudio"/"QiyunDeskStudio.exe"
moved=area/"v2"/portable.parent.name/portable.name
links=[area/"Profiles"/part/"QiyunDesk Profile.lnk" for part in ("A","B")]
template=profile/"payload.bin"
def shortcut(path,argument):
    path.parent.mkdir(parents=True,exist_ok=True)
    command="$l=(New-Object -ComObject WScript.Shell).CreateShortcut($env:TEST_LINK);$l.TargetPath=$env:TEST_ENGINE;$l.WorkingDirectory=[IO.Path]::GetDirectoryName($env:TEST_ENGINE);$l.Arguments=$env:TEST_ARGS;$l.Save()"
    subprocess.run(["powershell","-NoProfile","-NonInteractive","-Command",command],check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW,env={**os.environ,"TEST_LINK":str(path),"TEST_ENGINE":str(host),"TEST_ARGS":argument})
op=sys.argv[1]
if op=="seed":
    src=profile/"Entry.cs"
    src.write_text('using System; using System.IO; class Entry { static void Main(string[] args) { File.AppendAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"receipt.txt"),String.Join(" ",args)+Environment.NewLine); } }',encoding="utf8")
    padding=profile/"fixture-resource.bin"
    padding.write_bytes(bytes(65536))
    compiler=Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([str(compiler),"/nologo","/target:winexe","/out:"+str(template),"/resource:"+str(padding),str(src)],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    from catalog import Catalog
    from library import Library
    from contextlib import closing
    cat=Catalog(profile)
    with closing(cat.connect()) as db,db:
        db.execute("create table files(path,name,extension,area,size,modified,drive)")
        db.execute("insert into meta values('time','2026-11-30T00:00:00+00:00')")
        folder=area/"notes"
        folder.mkdir()
        for index in range(150):
            note=folder/f"QiyunDesk note {index:03}.txt"
            note.write_text("fixture")
            db.execute("insert into files values(?,?,?,?,?,?,?)",(str(note),note.name,"txt","个人文件夹",7,"2026-11-30",note.drive))
    Library(cat).rebuild(lambda _:None)
elif op=="install":
    for dest in (host,portable):
        dest.parent.mkdir()
        shutil.copyfile(template,dest)
    for link,arg in zip(links,("--blue","--green")):shortcut(link,arg)
elif op=="update":
    moved.parent.mkdir(parents=True)
    portable.rename(moved)
    shortcut(links[1],"--green-v2")
elif op in ("offline","online"):
    online=host.parent
    offline=area/"disconnected-test-folder"
    source,destination=(online,offline) if op=="offline" else (offline,online)
    assert source.resolve().parent==destination.resolve().parent==area and not destination.exists()
    source.rename(destination)
elif op=="uninstall":
    for dest in (*links,host,moved):dest.unlink()
else:
    raise ValueError(op)
