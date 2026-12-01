"""Build an independent dated file library and upgrade a legacy project visit."""
import base64
from contextlib import closing
import csv
from datetime import date, datetime, time, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys

from catalog import APP,Catalog,Everything,Rules
from library import Library, LibraryFilter
from projects import Projects

profile=Path(sys.argv[1]).resolve()
root=Path(sys.argv[2]).resolve()
assert root.is_dir() and not any(root.iterdir())
today=date.today()
rows=[]
def add(name,days,minutes,content=b"sample",category=""):
    path=root/name
    if category=="video":
        subprocess.run(["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-f","lavfi","-i","color=c=blue:s=32x32:d=0.2","-c:v","mpeg4",str(path)],
                       check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        path.write_bytes(content)
    moment=datetime.combine(today-timedelta(days=days),time())+timedelta(minutes=minutes)
    filetime=round((moment.timestamp()+11644473600)*10000000)
    rows.append((str(path),path.stat().st_size,str(filetime)))
    return path

first=add("最新交付.md",0,720)
second=add("预算表.csv",0,719)
image=add("001.png",0,718,base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j1msAAAAASUVORK5CYII="))
video=add("旧片段.mp4",8,500,category="video")
for i in range(125):add(f"手记-{i:03}.txt",0,400-i)
for i in (2,4,7,12):add(f"历史-{i}.txt",i,400)
if os.environ.get("INDEXDESK_RECENT_RETURN"):
    for i in range(132):
        add(f"往日笔记-{i:03}.txt",2,600-i)
listing=profile/"dated.csv"
with listing.open("w",encoding="utf-8-sig",newline="") as stream:
    writer=csv.writer(stream);writer.writerow(["Filename","Size","Date Modified"]);writer.writerows(rows)
catalog=Catalog(profile)
catalog.import_listing(listing,Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
library=Library(catalog)
library.rebuild(lambda _:None)
file_filter=LibraryFilter(kind="文件")
assert [p.name for p in library.take(file_filter,3)]==[first.name,second.name,image.name]
count=sum(day["count"] for day in library.dated_groups(file_filter))
assert count>=len(rows)
projects=Projects(catalog)
projects.scan(force=True)
with closing(projects.connect()) as db,db:
    for pid,anchor in zip(("alpha","beta","gamma","delta"),(first,second,image,video)):
        db.execute("INSERT INTO project VALUES(?,?, '资料包',?,'')",(pid,pid,str(anchor)))
        db.execute("INSERT INTO member VALUES (?,?,?,'reference','markdown','fixture',1)",(pid,str(anchor).lower(),str(anchor)))
    db.execute("INSERT INTO project_meta VALUES('last_visit',?)",(json.dumps(["alpha",str(first).lower()]),))
assert projects.recent_visits()[0]["matchedFile"]["name"]==first.name
for pid in ("beta","gamma","delta","beta"):projects.remember_project(pid)
assert [p["id"] for p in Projects(catalog).recent_visits()]==["beta","delta","gamma"]
(profile/"expected.json").write_text(json.dumps({"today":today.isoformat(),"count":count}),"utf8")
