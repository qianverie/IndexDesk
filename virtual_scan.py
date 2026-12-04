"""Windows fixed-volume inventory. Enumerate directory handles without opening any file stream."""
import ctypes as ct
from datetime import datetime, timezone
import hashlib
import json
import os
import re
from pathlib import Path
import struct
import time

from catalog import drive_roots
from cleanup import BAD_ATTR, check, kernel, metadata_handle, win32_path
from library import EXCLUDED_DIRECTORIES, shell_folder
from mutation_policy import PROJECT_DESCRIPTORS, PROTECTED_NAMES
from native_index import KNOWN, MARKERS
from virtual_topics import build_projects, classify, stem

ROOT_PRUNE = {"windows", "windows.old", "program files", "program files (x86)", "programdata",
              "recovery", "perflogs", "$windows.~bt", "$windows.~ws", "windowsapps", "wpsystem",
              "msocache", "config.msi", "boot", "efi", "system.sav", "documents and settings"}
DEPS = (EXCLUDED_DIRECTORIES - {"temp", "tmp", "build", "dist", "obj", "target"}) | {
    "appdata", ".gemini", ".orca", ".vscode-server", ".vscode-insiders", ".conda", ".pnpm-store",
    "androidsdk", "steamapps", ".terraform", "conda-meta", "conda-bld", "deriveddata",
}
HARD_DIRS = {"system volume information", "$recycle.bin", "appdata"}
BUILD_BACKUP = re.compile(r"(?:build|dist|target|obj)[.-](?:bak|backup|old)(?:[._-].*)?$")


def package_children(folder, entries):
    """Recognize installations by their immediate directory listings."""
    names = {name.casefold() for name, attrs, _, _ in entries if not attrs & BAD_ATTR}
    drop = set()
    if "conda-meta" in names or "pyvenv.cfg" in names:
        drop.update({"envs", "pkgs", "lib", "libs", "include", "bin", "scripts", "library", "dlls",
                     "condabin", "conda-meta", "share", "etc", "tools", "man", "conda-bld"})
    if {"apps", "buckets", "shims"} <= names:
        drop.update({"apps", "buckets", "shims", "cache", "persist"})
    if "choco.exe" in names or folder.name.lower() == "chocolatey" and {"lib","bin"} <= names:
        drop.update({"bin", "lib", "lib-bad", "lib-bkp", "tools", "extensions", "logs"})
    if folder.name.lower() == "pkg" and (folder.parent.name.lower() == "go" or "sumdb" in names):
        drop.update({"mod", "sumdb"})
    if {"go.env", "src", "pkg", "bin"} <= names:
        drop.update({"src", "pkg", "lib", "bin", "test", "misc", "api"})
    if {"platform-tools", "build-tools"} <= names:
        drop.update({"platform-tools","build-tools","platforms","system-images","ndk","emulator","sources"})
    if "resources.pak" in names and {"chrome_elf.dll","libegl.dll","nw.dll"} & names:
        drop.update({"resources", "locales", "swiftshader", "www"})
    if "unityplayer.dll" in names:
        drop.update(name[:-4]+"_data" for name in names if name.endswith(".exe"))
    return drop


MARKER_NAMES = {m.casefold() for m in MARKERS} | {
    "cmakelists.txt", "pom.xml", "build.gradle", "build.gradle.kts", "project.godot", "setup.py"}
PLACES = {"downloads": "下载", "documents": "文档", "desktop": "桌面", "pictures": "图片",
          "music": "音乐", "videos": "视频", **{v: v for v in ("下载", "文档", "桌面", "图片", "音乐", "视频")}}
FILETIME_EPOCH = 116444736000000000
# FILE_FULL_DIR_INFO fixed header: NextEntryOffset, FileIndex, four FILETIMEs,
# EOF, allocation size, attributes, UTF-16 name length and EA size.
RECORD = struct.Struct("<II6qIII")


def directory_entries(path, volume=None):
    # OPEN_REPARSE_POINT and a verified final path prevent redirecting the enumeration
    # through a junction substituted since its parent's metadata was observed.
    with metadata_handle(path, directory=True, add_member=1, no_recall=True) as handle:
        basic = ct.create_string_buffer(40)
        check(kernel.GetFileInformationByHandleEx(handle, 0, basic, len(basic)))
        attrs = int.from_bytes(basic.raw[32:36], "little")
        if attrs & BAD_ATTR or not attrs & 0x10:
            raise ValueError("跳过重解析、脱机或已变化的目录")
        if volume:
            final = ct.create_unicode_buffer(32768)
            length = kernel.GetFinalPathNameByHandleW(handle, final, len(final), 1)  # VOLUME_NAME_GUID
            check(0 < length < len(final))
            if not final.value.casefold().startswith(volume):
                raise ValueError("目录所属卷已变化")
        buffer = ct.create_string_buffer(65536)
        rows = []
        while kernel.GetFileInformationByHandleEx(handle, 14, buffer, len(buffer)):
            data = buffer.raw
            offset = 0
            while True:
                step, _, _, _, modified, _, size, _, attrs, n, _ = RECORD.unpack_from(data, offset)
                start = offset + RECORD.size
                name = data[start:start+n].decode("utf-16-le", "surrogatepass")
                if name not in (".", ".."):
                    rows.append((name, attrs, size, modified))
                if not step:
                    break
                offset += step
        error = ct.get_last_error()
        if error in (1, 50, 87, 120) and not rows:
            # Some local file systems only implement FindFirstFile. Hold each
            # ancestor against rename while the path-based enumerator is active.
            from organizer_win32 import locked_directories
            with locked_directories(path), os.scandir(win32_path(path)) as entries:
                for entry in entries:
                    info = entry.stat(follow_symlinks=False)
                    rows.append((entry.name, info.st_file_attributes, info.st_size,
                                 FILETIME_EPOCH + info.st_mtime_ns//100))
            return rows
        if error not in (18, 38):  # ERROR_NO_MORE_FILES, ERROR_HANDLE_EOF
            raise ct.WinError(error)
        return rows


def fixed_volumes():
    return [(Path(root).drive.upper(), Path(root)) for root in drive_roots()]


def volume_name(root):
    name = ct.create_unicode_buffer(128)
    check(kernel.GetVolumeNameForVolumeMountPointW(root.anchor, name, len(name)))
    return name.value.casefold()


def empty_stats():
    return dict.fromkeys(("files", "folders", "directories", "pruned", "prunedFolders", "prunedFiles", "denied", "vanished",
                          "errors", "reused", "changed"), 0)


def prune(stats, is_dir=True):
    stats["pruned"] += 1
    stats["prunedFolders" if is_dir else "prunedFiles"] += 1


def intersects(path, roots):
    return any(path.is_relative_to(root) or root.is_relative_to(path) for root in roots)


def scan_volume(db, drive, root, settings, private, report):
    stats = empty_stats()
    started = time.monotonic()
    try:
        volume = volume_name(root)
    except OSError as exc:
        stats["denied" if isinstance(exc, PermissionError) else "errors"] += 1
        stats["seconds"] = round(time.monotonic()-started, 3)
        return stats
    include, exclude = ([Path(p) for p in settings[field]] for field in ("include", "exclude"))
    for key in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "LOCALAPPDATA", "APPDATA"):
        if os.environ.get(key) and (directory := Path(os.environ[key])).is_relative_to(root):
            exclude.append(directory)
    known = {shell_folder(key, Path.home()/name): PLACES[name.lower()] for key, name in KNOWN}
    # The walk always starts at an enumerated fixed volume, even for custom includes.
    pending = [(root, "", "", "磁盘其他位置", 0)]
    while pending:
        folder, parent_engineering, parent_anchor, place, dir_stamp = pending.pop()
        if (folder == private or any(folder.is_relative_to(p) for p in exclude)
                or (include and not intersects(folder, include))):
            prune(stats)
            continue
        try:
            entries = directory_entries(folder, volume)
        except (ValueError, PermissionError, FileNotFoundError, OSError) as exc:
            key = ("denied" if isinstance(exc, PermissionError) else "vanished" if isinstance(exc, FileNotFoundError)
                   else "pruned" if isinstance(exc, ValueError) else "errors")
            if key == "pruned":
                prune(stats)
            else:
                stats[key] += 1
            continue
        stats["directories"] += 1
        inside = not include or any(folder.is_relative_to(p) for p in include)
        valid = []
        packaged = package_children(folder, entries)
        structural = (folder == root or folder in known or folder.name.casefold() in {"users", *PLACES}
                      or folder.parent.name.casefold() in {"users", "documents and settings"}
                      or folder.name.casefold().startswith("onedrive"))
        explicit = inside and not structural and any(not attrs & BAD_ATTR and (name.casefold()==".git" or
            (not attrs & 0x10 and (name.casefold() in MARKER_NAMES or name.casefold().endswith(PROJECT_DESCRIPTORS))))
            for name, attrs, _, _ in entries)
        engineering = str(folder) if explicit else parent_engineering
        digest = hashlib.blake2b(digest_size=16)
        for name, attrs, size, stamp in sorted(entries):
            low = name.casefold()
            is_dir = bool(attrs & 0x10)
            if attrs & BAD_ATTR or any(0xD800 <= ord(c) <= 0xDFFF for c in name):
                prune(stats, is_dir)
                continue
            child = folder / name
            hard = low in PROTECTED_NAMES or low in HARD_DIRS or (folder == root and low in ROOT_PRUNE)
            soft = low in packaged or (is_dir and (low.startswith(".") or low in DEPS
                    or low.endswith((".egg-info", ".dist-info"))
                    or engineering and (low in {"build", "dist", "target", "obj"} or BUILD_BACKUP.fullmatch(low))))
            if hard or (soft and not intersects(child, include)):
                prune(stats, is_dir)
                continue
            if child == private or child in exclude:
                prune(stats, is_dir)
                continue
            if not inside and not (child in include or (is_dir and intersects(child, include))):
                prune(stats, is_dir)
                continue
            valid.append((name, child, is_dir, size, stamp))
            if not is_dir:
                digest.update(name.encode("utf8") + b"\0" + struct.pack("<qq", size, stamp))
        seed = stem(folder.name) if inside and not structural else ""
        business = inside and folder != root and bool(seed or explicit)
        anchor = seed or parent_anchor
        fs_path = str(folder)
        digest.update(json.dumps((dir_stamp, place, drive, engineering, seed, anchor, business),
                                 ensure_ascii=True).encode())
        signature = digest.digest()
        db.execute("INSERT INTO seen VALUES (?)", (fs_path,))
        old = db.execute("SELECT signature FROM directory WHERE path=?", (fs_path,)).fetchone()
        changed = old is None or old[0] != signature
        stats["changed" if changed else "reused"] += 1
        if changed:
            db.execute("""INSERT INTO directory VALUES (?,?) ON CONFLICT(path)
                          DO UPDATE SET signature=excluded.signature""", (fs_path, signature))
            db.execute("DELETE FROM item WHERE directory=?", (fs_path,))
        rows = []
        if business:
            stats["folders"] += 1
            if changed:
                rows.append((fs_path, fs_path, folder.name, "folder", "业务文件夹", "文件夹", "",
                             drive, place, 0, dir_stamp, seed, parent_anchor, engineering))
        for name, path, is_dir, size, stamp in valid:
            if is_dir:
                location = PLACES.get(name.casefold(), place) if place in ("磁盘其他位置", "用户目录", "云盘") else place
                if name.casefold() == "users" and folder == root:
                    location = "用户目录"
                elif name.casefold().startswith("onedrive") and place in ("磁盘其他位置", "用户目录"):
                    location = "云盘"
                if location == "磁盘其他位置" and path in include:
                    location = "自定义目录"
                pending.append((path, engineering, anchor, known.get(path, location), stamp))
            else:
                stats["files"] += 1
                if changed:
                    group, subtype, ext = classify(name)
                    topic = (stem(path.stem) if not engineering and group in
                             {"图片视觉", "文档表格", "音视频", "压缩与安装包"} else "")
                    rows.append((str(path), fs_path, name, "file", group, subtype, ext,
                                 drive, place, size, stamp, topic, anchor, engineering))
        if rows:
            # A former directory at this path may now be a file. Its obsolete
            # directory record is swept after traversal; transfer the path now.
            for offset in range(0, len(rows), 2048):
                db.executemany("INSERT OR REPLACE INTO item VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'')",
                               rows[offset:offset+2048])
                if offset + 2048 < len(rows):
                    db.commit()
        if stats["directories"] % 128 == 0:
            db.commit()
        report(drive, stats)
    stats["seconds"] = round(time.monotonic() - started, 3)
    return stats


def scan(db, settings, private, report, volumes=fixed_volumes, job_id=""):
    started = time.monotonic()
    db.execute("BEGIN IMMEDIATE")
    db.execute("DELETE FROM snapshot")
    db.execute("CREATE TEMP TABLE seen(path TEXT PRIMARY KEY) WITHOUT ROWID")
    drives = {}
    for drive, root in volumes():
        drives[drive] = scan_volume(db, drive, root, settings, private, report)
    removed = db.execute("DELETE FROM directory WHERE path NOT IN (SELECT path FROM seen)").rowcount
    # FK cascade drops rows for deleted, newly excluded or inaccessible directories.
    report("", {}, "grouping")
    if removed or any(s["changed"] for s in drives.values()):
        build_projects(db)
        db.execute("DELETE FROM distribution")
        db.execute("""INSERT INTO distribution SELECT drive,location,category,subtype,count(*) FROM item
                      GROUP BY drive,location,category,subtype""")
        db.execute("DELETE FROM project_distribution")
        db.execute("""INSERT INTO project_distribution SELECT project_id,drive,location,category,subtype,count(*)
                      FROM item WHERE project_id<>'' GROUP BY 1,2,3,4,5""")
    stats = {"drives": drives, "removedDirectories": removed, "rulesRevision": settings["revision"], "jobId": job_id,
             "lastRefresh": datetime.now(timezone.utc).isoformat(), "seconds": round(time.monotonic()-started, 3)}
    db.execute("INSERT OR REPLACE INTO snapshot VALUES (1,?)", (json.dumps(stats),))
    db.commit()
    return stats
