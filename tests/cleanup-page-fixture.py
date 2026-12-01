"""A private cache tree for real quarantine, restore, and cross-source selection."""
import csv
import json
import os
from pathlib import Path
import sys
import time
from catalog import APP,Catalog,Everything,Rules
from library import Library
from cleanup_sources import NUGET_PUBLIC_FEED

profile=Path(sys.argv[1]).resolve()
root=profile.parent/"Local"
shader=root/"D3DSCache"/"0123456789abcdef"/"6F75932F-7DFC-4FB0-B4B8-12DE1AC415DA.dxcache"
cache=root/"pnpm-cache/v11/metadata/registry.npmjs.org/example.jsonl"
game=profile.parent/"steamapps/common/清理验收/data.pak"
nuget=root/"NuGet/v3-cache"/NUGET_PUBLIC_FEED/"list_example.dat"
paths=[shader,cache,nuget,game]
for path in paths:
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes((path.name+"\n").encode("utf8")*1024)
    os.utime(path,(time.time()-12*86400,)*2)
with (profile/"fixture.csv").open("w",encoding="utf-8-sig",newline="") as handle:
    out=csv.writer(handle);out.writerow(["Filename","Size","Date Modified"])
    for path in paths:out.writerow([str(path),path.stat().st_size,"134350000000000000"])
cat=Catalog(profile)
cat.import_listing(profile/"fixture.csv",Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
library=Library(cat)
library.rebuild(lambda _:None)
# A named launcher entry with no cache rule; it must never acquire a cleanup action.
with library.connect() as db:
    db.execute("INSERT INTO entries(key,name,kind,category,searchable) VALUES(?,?,?,?,?)",
               ("fixture:norule","验收专用绘图工具","应用","其他应用","验收专用绘图工具"))
(profile/"test-cleanup-paths.json").write_text(json.dumps(list(map(str,paths))),"utf8")
