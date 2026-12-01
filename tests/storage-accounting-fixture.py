"""Create a disposable NTFS sample containing shared data and sparse allocation."""
from pathlib import Path
import csv
import ctypes
from contextlib import closing
import json
import os
import shutil
import subprocess
import sys

from catalog import APP, Catalog, Everything, Rules, drive_roots
from library import Library

profile, root=map(Path,sys.argv[1:3])
assert root.is_dir() and not any(root.iterdir())
sample=root/"共享样本.unknownx"
sample.write_bytes(b"disk"*65536)
os.link(sample,root/"共享副本.unknownx")
sparse=root/"稀疏素材.bigtest"
sparse.touch()
subprocess.run(["fsutil","sparse","setflag",str(sparse)],check=True,stdout=subprocess.DEVNULL)
with sparse.open("r+b") as stream:
    stream.seek(8*1024**2-1);stream.write(b"x")
for name,size in (("图.png",2**20),("预算.csv",2**20),("记录.md",512*1024),("音乐.wav",1024),("test.zip",1024)):
    (root/name).write_bytes(bytes(size))
compressed=root/"记录.md"
subprocess.run(["compact","/C",str(compressed)],check=True,stdout=subprocess.DEVNULL)
assert compressed.stat().st_file_attributes & 0x800
files=list(root.iterdir())
listing=profile/"storage.csv"
with listing.open("w",encoding="utf-8-sig",newline="") as stream:
    writer=csv.writer(stream);writer.writerow(["Filename","Size","Date Modified"])
    for f in files:writer.writerow([str(f),f.stat().st_size,"134350000000000000"])
catalog=Catalog(profile)
rules=Rules(APP/"分类规则.json")
source=Everything(profile,"")
catalog.import_listing(listing,rules,source,lambda _:None)
first=catalog.storage_groups()["revision"]
formats=catalog.storage_extensions("",first,[root.drive])["items"]
assert sum(row["count"] for row in formats)==3
with listing.open("a",encoding="utf8",newline="") as stream:
    csv.writer(stream).writerow([str(sample),sample.stat().st_size,"134350000000000000"])
catalog.import_listing(listing,rules,source,lambda _:None)
assert catalog.storage_extensions("",first,[root.drive])["changed"]
revision=catalog.storage_groups()["revision"]
assert catalog.storage_extensions("",revision,[root.drive])["items"]==formats
with closing(catalog.connect()) as db,db:
    db.execute("DELETE FROM meta WHERE key='storage_extensions_v1'")
assert catalog.storage_extensions("",revision,[root.drive])["items"]==formats
with closing(catalog.connect()) as db:
    assert db.execute("SELECT value FROM meta WHERE key='storage_extensions_v1'").fetchone()
Library(catalog).rebuild(lambda _:None)
system=[(d[:2],shutil.disk_usage(d).total) for d in drive_roots()]
assert len(system)>=1
allocated=ctypes.windll.kernel32.GetCompressedFileSizeW(str(sparse),None)
assert 0<=allocated<sparse.stat().st_size
from cleanup import file_disk_usage
assert file_disk_usage(compressed)["currentAllocated"]==ctypes.windll.kernel32.GetCompressedFileSizeW(str(compressed),None)<compressed.stat().st_size
assert file_disk_usage(sample)["hardLinks"]==2
revision=catalog.storage_groups()["revision"]
assert catalog.storage_extensions("",revision,[])=={"items":[],"changed":False}
assert catalog.storage_extensions(root.drive,"expired",[root.drive])["changed"]
assert not catalog.storage_files(root.drive,"其他扩展名",None,revision,[],"unknownx")["items"]
print("PASS genuine NTFS compression, sparse allocation, shared hard links, duplicate-safe and legacy cached formats, outdated revision and offline filtering")
(profile/"accounting.json").write_text(json.dumps({"drive":root.drive,"system":system,"logical":sum(f.stat().st_size for f in files),
    "unknown":sparse.stat().st_size+2*sample.stat().st_size,"sparseSize":sparse.stat().st_size,"allocated":allocated}),"utf8")
