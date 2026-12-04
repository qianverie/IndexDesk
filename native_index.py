"""Profile-scoped native directory inventory. Only metadata is read from scan roots."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import ctypes
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
import time

from catalog import APP, FILES_SCHEMA, INDEXES, PROGRAM_ROOT, EverythingUnavailable, Rules
from library import EXCLUDED_DIRECTORIES, shell_folder


PRUNED = EXCLUDED_DIRECTORIES | {
    "windows", "program files", "program files (x86)", "programdata", "appdata",
    ".orca", ".gemini", "recovery", "windowsapps", "wpsystem", "$windows.~bt",
}
KNOWN = (("Desktop", "Desktop"), ("{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"),
         ("Personal", "Documents"), ("My Pictures", "Pictures"), ("My Video", "Videos"),
         ("My Music", "Music"))
WORK_NAME = re.compile(r"^(?:(?:my[ _-]?)?(?:projects?|work(?:space)?s?|repos?(?:itories)?|code|src|dev|"
                       r"designs?|studio|research|creative|工程|项目|工作区|工作|作品)(?:[ _-].*)?|orca|workbuddy)$", re.I)
MARKERS = (".git", "pyproject.toml", "package.json", "Cargo.toml", "go.mod")


def remote_root(path):
    return path.drive.startswith("\\\\") or (os.name == "nt" and
            ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4)


def default_roots(data):
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    paths = [shell_folder(key, home / name) for key, name in KNOWN]
    archive = paths[2] / "IndexDesk整理"
    try:
        archive = Path(json.loads((data / "organizer-rules.json").read_text("utf-8-sig"))["archive"])
    except (OSError, ValueError, TypeError, KeyError):
        pass
    paths.append(archive)
    fixed = set(paths)
    if not remote_root(home):
        try:
            with os.scandir(home) as entries:
                for entry in entries:
                    name = entry.name.casefold()
                    if (name.startswith(".") or name in PRUNED or not entry.is_dir(follow_symlinks=False)
                            or entry.stat(follow_symlinks=False).st_file_attributes & (2 | 4 | 1024)):
                        continue
                    folder = Path(entry.path)
                    if WORK_NAME.fullmatch(name) or any((folder / marker).exists() for marker in MARKERS):
                        paths.append(folder)
        except OSError:
            pass
    rows = []
    for path in dict.fromkeys(paths):
        if path.is_absolute() and not remote_root(path):
            row = {"path": str(path), "enabled": True}
            if path not in fixed:
                row["manual"] = False
            rows.append(row)
    return rows


def root_options(data):
    try:
        return json.loads((data / "native-roots.json").read_text("utf8"))
    except FileNotFoundError:
        return {"roots": default_roots(data), "preferNative": False}


def save_roots(data, rows, prefer_native=True, *, expected=None):
    if not isinstance(rows, list):
        raise ValueError("扫描目录格式无效")
    unique = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str) or type(row.get("enabled")) is not bool:
            raise ValueError("请选择有效的扫描目录")
        path = Path(os.path.normpath(row["path"]))
        if (not path.is_absolute() or remote_root(path) or "\0" in str(path)
                or any(":" in part for part in path.parts[1:])):
            raise ValueError("请选择本机磁盘或绝对目录")
        unique[path] = {"path": str(path), "enabled": row["enabled"]}
        if isinstance(row.get("manual"), bool):
            unique[path]["manual"] = row["manual"]
    with index_writer(data, "index-config-job.sqlite3"):
        if expected is not None and expected != root_options(data):
            return
        stage = None
        try:
            with tempfile.NamedTemporaryFile(dir=data, suffix=".tmp", mode="w", encoding="utf8", delete=False) as stream:
                stage = Path(stream.name)
                json.dump({"roots": list(unique.values()), "preferNative": prefer_native}, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(stage, data / "native-roots.json")
        finally:
            if stage is not None:
                stage.unlink(missing_ok=True)


@contextmanager
def index_writer(data, filename="index-job.sqlite3"):
    # SQLite releases this separate lock on process exit. Readers of published databases never wait on it.
    with closing(sqlite3.connect(data / filename, timeout=3600)) as guard:
        guard.execute("BEGIN IMMEDIATE")
        yield


def update_catalog(catalog, source, progress, rebuild_only=False, explicit_connection=False, *, persist_connection=True):
    meta = catalog.metadata()
    config = root_options(catalog.data)
    native = config["preferNative"] and not explicit_connection
    if rebuild_only and meta.get("time") and not explicit_connection:
        if meta.get("index_mode") == "native":
            if json.loads(meta["native_selection"]) == config["roots"]:
                return "cached"
        elif not native:
            return "cached"
    if not native and (explicit_connection or not rebuild_only or not meta.get("time")):
        try:
            if not source.has_tool():
                raise EverythingUnavailable("找不到索引工具 es.exe。请在索引设置中选择 es.exe。")
            catalog.refresh(source, progress)
        except EverythingUnavailable:
            if explicit_connection:
                raise
        else:
            if explicit_connection and persist_connection and config["preferNative"]:
                save_roots(catalog.data, config["roots"], prefer_native=False, expected=config)
            return "everything"
    if native or meta.get("index_mode") == "native" or not meta.get("time"):
        refresh_native(catalog, config["roots"], progress)
        return "native"
    return "cached"


def reparse(info):
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def sync_paths(library, db, paths):
    from library import BROWSE_TYPES, Entry
    db.execute("ATTACH DATABASE ? AS inventory", (str(library.home / "catalog.sqlite3"),))
    meta = dict(db.execute("SELECT key,value FROM inventory.meta WHERE key IN ('time','native_selection','native_stats','full_scan_time')"))
    revision = db.execute("SELECT value FROM library_meta WHERE key='catalog_time'").fetchone()[0]
    if revision != meta["time"]:
        raise OSError("等待本次目录刷新完成")
    roots = {Path(row["path"]): row["enabled"] and not remote_root(Path(row["path"])) for row in json.loads(meta["native_selection"])}
    rules = Rules(APP / "分类规则.json")
    stats = json.loads(meta["native_stats"])
    delta = 0
    for path in dict.fromkeys(paths):
        key = "file:" + str(path).lower()
        db.execute("DELETE FROM entries WHERE key=?", (key,))
        delta -= db.execute("DELETE FROM inventory.files WHERE path=? COLLATE NOCASE", (str(path),)).rowcount
        if (not next((roots[p] for p in path.parents if p in roots), False)
                or any(p.name.casefold() in PRUNED for p in path.parents)
                or path.is_relative_to(library.home) or path.is_relative_to(PROGRAM_ROOT)):
            continue
        try:
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or reparse(info)
                    or any(reparse(p.lstat()) for p in path.parents)):
                continue
        except FileNotFoundError:
            continue
        extension, group = rules.classify(path.name)
        try:
            stamp = datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()
        except (ValueError, OverflowError, OSError):
            logging.getLogger(__name__).warning("跳过修改时间无效的文件 %s", path)
            stats["errors"] += 1
            continue
        entry = Entry(key, path.name, "文件", BROWSE_TYPES.get(extension, "其他"), extension,
                      str(path), "", str(path), "本地扫描目录", info.st_size, stamp)
        library.insert(db, [entry.values()])
        db.execute("INSERT INTO inventory.files VALUES (?,?,?,?,?,?,?,?,?)",
                   (str(path), str(path).lower(), path.name, path.drive.upper(), extension, group,
                    entry.area, info.st_size, stamp))
        delta += 1
    stats["files"] += delta
    stamp = datetime.now(timezone.utc).isoformat()
    shared = [("full_scan_time", meta.get("full_scan_time", "")),
              ("native_stats", json.dumps(stats, ensure_ascii=False))]
    db.execute("DELETE FROM inventory.meta WHERE key IN ('storage_groups_v1','storage_extensions_v1')")
    db.executemany("INSERT OR REPLACE INTO inventory.meta VALUES (?,?)", [("time", stamp), *shared])
    db.executemany("INSERT OR REPLACE INTO library_meta VALUES (?,?)", [("catalog_time", stamp), *shared])


def refresh_native(catalog, rows, progress):
    started = time.monotonic()
    configured = {Path(row["path"]) for row in rows}
    roots = [Path(row["path"]) for row in rows if row["enabled"]]
    stats = {"files": 0, "skipped": 0, "errors": 0, "roots": list(map(str, roots))}
    private = (catalog.data.resolve(), PROGRAM_ROOT.resolve())
    rules = Rules(APP / "分类规则.json")
    progress("正在扫描本机目录…")
    with closing(catalog.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DROP TABLE IF EXISTS files")
        db.execute(FILES_SCHEMA)
        db.execute("DROP TABLE IF EXISTS native_git")
        db.execute("CREATE TABLE native_git (folder TEXT PRIMARY KEY, modified TEXT)")
        batch = []
        for root in roots:
            try:
                if (remote_root(root) or any(root.is_relative_to(p) for p in private) or any(p.casefold() in PRUNED for p in root.parts)
                        or any(reparse(p.lstat()) for p in (root, *root.parents))):
                    stats["skipped"] += 1
                    continue
                pending = [str(root)]
            except OSError:
                stats["errors"] += 1
                continue
            while pending:
                folder = pending.pop()
                try:
                    if reparse(os.lstat(folder)):
                        stats["skipped"] += 1
                        continue
                    with os.scandir(folder) as entries:
                        for entry in entries:
                            try:
                                info = entry.stat(follow_symlinks=False)
                                if reparse(info):
                                    stats["skipped"] += 1
                                elif stat.S_ISDIR(info.st_mode):
                                    path = Path(entry.path)
                                    if entry.name.casefold() == ".git":
                                        db.execute("INSERT OR IGNORE INTO native_git VALUES (?,?)",
                                                   (folder, datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()))
                                    if entry.name.casefold() in PRUNED or path in private or path in configured:
                                        stats["skipped"] += 1
                                    else:
                                        pending.append(entry.path)
                                elif stat.S_ISREG(info.st_mode):
                                    ext, group = rules.classify(entry.name)
                                    stamp = datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()
                                    batch.append((entry.path, entry.path.lower(), entry.name, root.drive.upper(),
                                                  ext, group, "本地扫描目录", info.st_size, stamp))
                                    stats["files"] += 1
                                    if len(batch) == 4096:
                                        db.executemany("INSERT INTO files VALUES (?,?,?,?,?,?,?,?,?)", batch)
                                        batch.clear()
                                        progress(f"本机目录 · 已读取 {stats['files']:,} 个文件")
                            except (OSError, OverflowError, ValueError):
                                stats["errors"] += 1
                except OSError:
                    stats["errors"] += 1
        db.executemany("INSERT INTO files VALUES (?,?,?,?,?,?,?,?,?)", batch)
        for name, columns in INDEXES.items():
            db.execute(f"CREATE INDEX files_by_{name} ON files({columns})")
        db.execute("ANALYZE files")
        stats["seconds"] = round(time.monotonic() - started, 3)
        db.execute("DELETE FROM meta WHERE key IN ('storage_groups_v1','storage_extensions_v1')")
        stamp = datetime.now(timezone.utc).isoformat()
        db.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", [
            ("time", stamp), ("full_scan_time", stamp), ("source", "本机目录"), ("index_mode", "native"),
            ("mode", "本机目录索引"), ("roots", ", ".join(stats["roots"])),
            ("native_selection", json.dumps(rows, ensure_ascii=False)),
            ("native_stats", json.dumps(stats, ensure_ascii=False))])
    return stats
