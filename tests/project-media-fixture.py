"""Build a disposable indexed project for a native-window acceptance run."""
import base64
import csv
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import zlib

from catalog import APP, Catalog, Everything, Rules
from desktop import Desktop
from library import Library
from projects import Projects
from preferences import Preferences


profile, root = map(Path, sys.argv[1:3])
if len(sys.argv) == 4:
    before = json.loads((profile / "fixture-hashes.json").read_text("utf8"))
    after = {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
             for p in root.rglob("*") if p.is_file()}
    assert before == after, "The source assets changed"
    sys.exit()
assert root.is_dir() and not any(root.iterdir())
for folder in ("交付", "模型", "原片", "独立下载"):
    (root / folder).mkdir()
png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j1msAAAAASUVORK5CYII=")
(root / "原片/001.png").write_bytes(png)
(root / "独立下载/001.png").write_bytes(bytes(len(png)))
gallery=root/"筛选素材"
gallery.mkdir()
for number in range(194):
    caption=f"Shot\0{number:03}".encode()
    chunk=b"tEXt"+caption
    (gallery/f"镜头-{number:03}.png").write_bytes(png[:-12]+struct.pack(">I",len(caption))+chunk+
                                            struct.pack(">I",zlib.crc32(chunk))+png[-12:])
(gallery/"矢量.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>',"utf8")
(root / "安装包验收.msi").write_bytes(b"listing fixture")
(root / "原片/child-only.exe").write_bytes(b"listing fixture")
prefs=Preferences(profile)
prefs.set_link("path",root.anchor,{"name":"验收固定盘","folder":True})
prefs.set_link("path",str(root),{"name":"验收素材位置","folder":True})
subprocess.run(["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-f","lavfi","-i",
                "color=c=blue:s=32x32:d=0.2","-c:v","mpeg4",str(root / "原片/未命名-017.mp4")],
               check=True,creationflags=subprocess.CREATE_NO_WINDOW)
(root / "模型/scene-buffer.bin").write_bytes(bytes(8))
(root / "模型/供交付.bin").write_bytes(bytes(16))
(root / "模型/预览模型.gltf").write_text(json.dumps({
    "asset":{"version":"2.0"},"buffers":[{"uri":"scene-buffer.bin","byteLength":8},
    {"uri":"供交付.bin","byteLength":16}],"images":[{"uri":"../原片/001.png"}]}),"utf8")
(root / "交付/工坊交付样片.md").write_text(
    "[模型](../模型/预览模型.gltf)\n[视频](../原片/未命名-017.mp4)\n[交付](../模型/供交付.bin)\n","utf8")
files = [p for p in root.rglob("*") if p.is_file()]
(profile / "fixture-hashes.json").write_text(json.dumps({
    str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}),"utf8")
listing = profile / "fixture.csv"
with listing.open("w",encoding="utf-8-sig",newline="") as stream:
    writer=csv.writer(stream)
    writer.writerow(["Filename","Size","Date Modified"])
    for file in files:
        writer.writerow([str(file),file.stat().st_size,"134350000000000000"])
catalog=Catalog(profile)
catalog.import_listing(listing,Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
Library(catalog).rebuild(lambda _:None)
projects=Projects(catalog)
assert projects.scan(force=True)
project=next(p for p in projects.list() if p["title"]=="工坊交付样片")
members={Path(m["path"]):m for m in projects.detail(project["id"])}
assert root/"独立下载/001.png" not in members
assert members[root/"原片/未命名-017.mp4"]["present"]
assert members[root/"模型/scene-buffer.bin"]["dependency"]
assert not members[root/"模型/供交付.bin"]["dependency"]
api=Desktop(catalog,Library(catalog),Everything(profile,""))
asset=root/"模型/供交付.bin"
key=members[asset]["key"]
location=api.project_file_location(project["id"],key)
assert api._disk_path(location["path"],location["access"])==str(asset.parent)
assert api._disk_path(location["member"]["path"],location["member"]["access"])==str(asset)
def must_reject(call,*args):
    try:
        call(*args)
    except ValueError:
        return
    raise AssertionError("Unexpectedly accepted an unavailable project member or directory")
must_reject(api.project_file_location,"absent-project",key)
must_reject(api.disk_search,"",0,60,False,str(root),location["access"])
moved=asset.with_suffix(".moved")
asset.rename(moved)
try:
    must_reject(api.project_file_location,project["id"],key)
finally:
    moved.rename(asset)
for index in range(42):
    projects.create_and_attach(f"往返验收 {index+1:02d}","",str(root/"独立下载/001.png"))
