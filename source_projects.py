"""Recognize local source workspaces from indexed markers and on-disk structure."""
import json
import ntpath
import os
import re
import tomllib
from collections import defaultdict

from itertools import chain
from pathlib import Path
from manifest_projects import plain_local
from library import local_path
from media_preview import can_read

BUILD_MARKERS = {
    "package.json": ("Node.js", {".js",".jsx",".mjs",".cjs",".ts",".tsx"}, {"src","app","apps","packages"}),
    "pyproject.toml": ("Python", {".py",".pyw"}, {"src"}),
    "cargo.toml": ("Rust", {".rs"}, {"src","crates"}),
    "go.mod": ("Go", {".go"}, {"cmd","pkg","internal"}),
}
SOURCE_NOISE = {"app-sources","worktrees","test-env","testdata","fixtures","examples","samples","unpack-test","unpacked"}
GENERIC_ROOT_NAMES = {"app","code","src","source","workspace"}
MARKER_LIMIT = 128 * 1024


def marker_text(path, limit=MARKER_LIMIT):
    if not can_read(path):
        return ""
    try:
        with open(path,"rb") as stream:
            data = stream.read(limit+1)
        return data.decode("utf-8-sig") if len(data)<=limit else ""
    except (OSError,UnicodeError):
        return ""


def git_marker(path,name):
    text = marker_text(path,512).strip()
    if name==".git":
        if not text.startswith("gitdir:") or not text[7:].strip():
            return False
        target = ntpath.normpath(ntpath.join(ntpath.dirname(path),text[7:].strip()))
        return local_path(target) and os.path.isfile(ntpath.join(target,"HEAD"))
    return bool(re.fullmatch(r"ref: refs/[^\r\n]+|[0-9a-fA-F]{40}|[0-9a-fA-F]{64}",text))


def valid_manifest(path,name):
    text = marker_text(path)
    if not text:
        return False
    try:
        if name=="package.json":
            value = json.loads(text)
            return isinstance(value,dict) and bool(value.get("name") or value.get("workspaces"))
        if name=="go.mod":
            return bool(re.search(r"^module[ \t]+\S+",text,re.M))
        value = tomllib.loads(text)
        return bool(value.keys() & ({"package","workspace"} if name=="cargo.toml" else {"project","build-system","tool"}))
    except (ValueError,RecursionError):
        return False


def has_source(folder,name):
    _,suffixes,subdirs = BUILD_MARKERS[name]
    try:
        with os.scandir(folder) as entries:
            return any(
                (entry.name.lower() in subdirs and entry.is_dir(follow_symlinks=False)) or
                (ntpath.splitext(entry.name)[1].lower() in suffixes and entry.is_file(follow_symlinks=False))
                for entry in entries
            )
    except OSError:
        return False


def packaged_source(parts):
    pairs = set(zip(parts,parts[1:]))
    return bool(
        pairs & {("run","modules"),("run","plugins"),("app","data")}
        or {"skills","templates"} <= set(parts)
        or ("modules" in parts and any(re.fullmatch(r"app-\d+\.\d+(?:\.\d+)?",part) for part in parts))
    )


def discover_source_roots(raw, eligible):
    markers = ("head",".git",*BUILD_MARKERS)
    git, manifests = {}, defaultdict(list)
    folders = {}
    indexed = raw.execute(
        "SELECT path,area,modified FROM files WHERE name COLLATE NOCASE IN ("+",".join("?" for _ in markers)+")",
        markers
    )
    native = ()
    if raw.execute("SELECT 1 FROM sqlite_master WHERE name='native_git'").fetchone():
        native = ((str(head), "本地扫描目录", modified)
                  for folder, modified in raw.execute("SELECT folder,modified FROM native_git")
                  if plain_local(head := Path(folder) / ".git" / "HEAD"))
    for path,area,modified in chain(indexed, native):
        name = ntpath.basename(path).lower()
        folder = ntpath.dirname(path)
        if name=="head":
            if ntpath.basename(folder).lower()!=".git":
                continue
            folder = ntpath.dirname(folder)
        key = ntpath.normcase(folder)
        parts = key.split(ntpath.sep)[1:]
        if (not ntpath.basename(folder) or any(part.startswith(".") or part in SOURCE_NOISE for part in parts)
            or packaged_source(parts) or not eligible(ntpath.join(folder,"source.marker"),area)):
            continue
        folders[key] = folder
        if name in ("head",".git"):
            if git_marker(path,name):
                git[key] = path,modified
        else:
            manifests[key].append((name,path,modified))

    roots = set(git)
    for key in sorted(manifests,key=lambda path:(path.count(ntpath.sep),path)):
        if key in roots:
            continue
        parent = ntpath.dirname(key)
        while parent not in roots and ntpath.dirname(parent)!=parent:
            parent = ntpath.dirname(parent)
        if parent in roots:
            continue
        if any(has_source(folders[key],name) and valid_manifest(path,name) for name,path,_ in manifests[key]):
            roots.add(key)

    for key in sorted(roots):
        folder = folders[key]
        title = ntpath.basename(folder)
        if title.lower() in GENERIC_ROOT_NAMES:
            title = ntpath.basename(ntpath.dirname(folder)) or title
        build = [(path,modified,BUILD_MARKERS[name][0]) for name,path,modified in manifests.get(key,())
                 if valid_manifest(path,name)]
        yield key,folder,title,git.get(key),build
