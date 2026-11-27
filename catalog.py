import csv
import ctypes
import json
import ntpath
import os
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path


APP = Path(__file__).resolve().parent
WORKSPACE_DATA = APP.parent.parent / "work" / "everything-file-catalog"
DEFAULT_DATA = WORKSPACE_DATA if WORKSPACE_DATA.is_dir() else (
    Path(os.environ.get("LOCALAPPDATA", str(APP))) / "EverythingFileCatalog"
)
PORTABLE_INSTANCE = "FileCatalog"
OTHER = "其他扩展名"
NO_EXTENSION = "无扩展名"
AREAS = ("个人文件夹", "下载", "云盘", "其他用户目录", "程序与应用数据", "Windows 系统", "回收站", "磁盘上的其他位置")
ORDERS = {
    "文件名 A–Z": "name COLLATE NOCASE, rowid",
    "从大到小": "size DESC, rowid",
    "最近修改": "modified DESC, rowid",
    "路径 A–Z": "path COLLATE NOCASE, rowid",
}
INDEXES = {
    "size": "size DESC",
    "name": "name COLLATE NOCASE",
    "path": "path COLLATE NOCASE",
    "modified": "modified DESC",
    "category": "category, size DESC",
    "area": "area, size DESC",
    "drive": "drive, size DESC",
}
FIELDS = "name, category, area, size, modified, path, extension, drive"
FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
USER_DIRECTORIES = ("desktop", "documents", "pictures", "videos", "music", "saved games", "favorites")


def drive_roots():
    if os.name != "nt":
        return []
    return [
        f"{chr(65 + i)}:\\"
        for i in range(26)
        if ctypes.windll.kernel32.GetDriveTypeW(f"{chr(65 + i)}:\\") == 3
    ]


def child_of(path, root):
    return path.startswith(root + "\\") or path == root


class Rules:
    def __init__(self, rules_file):
        definitions = json.loads(rules_file.read_text(encoding="utf-8-sig"))
        if not isinstance(definitions, dict):
            raise ValueError("分类规则须为类别与扩展名的对应表。")
        self.categories = list(definitions) + [OTHER, NO_EXTENSION]
        self.extensions = {}
        for category, extensions in definitions.items():
            if not category.strip() or category in (OTHER, NO_EXTENSION) or not isinstance(extensions, str):
                raise ValueError(f"无效的类别或扩展名列表：{category}")
            for extension in extensions.lower().split():
                extension = extension.lstrip(".")
                if extension in self.extensions:
                    raise ValueError(f"扩展名重复：.{extension}")
                self.extensions[extension] = category
        home = os.environ.get("USERPROFILE", "").lower()
        self.personal = tuple(f"{home}\\{folder}" for folder in USER_DIRECTORIES) if home else ()
        self.downloads = f"{home}\\downloads" if home else ""
        self.cloud = tuple(
            value.rstrip("\\").lower() for variable in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
            if (value := os.environ.get(variable))
        )

    def classify(self, name):
        extension = ntpath.splitext(name)[1].lower().lstrip(".")
        if not extension and name.startswith(".") and name[1:].lower() in self.extensions:
            extension = name[1:].lower()
        return extension, self.extensions.get(extension, OTHER if extension else NO_EXTENSION)

    def area(self, location, drive, extension):
        relative = location[len(drive):].lstrip("\\")
        top = relative.partition("\\")[0]
        if top == "$recycle.bin":
            return "回收站"
        if top in ("windows", "system volume information", "recovery", "boot", "efi"):
            return "Windows 系统"
        if top in ("program files", "program files (x86)", "programdata", "windowsapps", "wpsystem") or (
            top == "users" and "\\appdata\\" in relative
        ):
            return "程序与应用数据"
        if any(child_of(location, root) for root in self.cloud) or (
            top == "users" and any(part == "onedrive" or part.startswith("onedrive - ") for part in relative.split("\\")[2:3])
        ):
            return "云盘"
        if self.downloads and child_of(location, self.downloads):
            return "下载"
        if any(child_of(location, root) for root in self.personal):
            return "个人文件夹"
        if top == "users":
            return "其他用户目录"
        if not "\\" in relative and (extension == "sys" or top in ("bootmgr", "memory.dmp")):
            return "Windows 系统"
        return "磁盘上的其他位置"


def size_text(size):
    if size is None:
        return "—"
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if value < 1024 or unit == "PiB":
            return f"{size:,} B" if unit == "B" else f"{value:,.1f} {unit}"
        value /= 1024


def filetime_text(value):
    value = value.strip()
    if not value:
        return ""
    number = int(value)
    if not number:
        return ""
    try:
        return (FILETIME_EPOCH + timedelta(microseconds=number // 10)).isoformat(timespec="seconds")
    except OverflowError:
        return ""


def local_date(value):
    return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M") if value else "—"


def csv_text(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def find_es(data, specified=None):
    candidates = [Path(specified)] if specified else [data / "es.exe", APP / "es.exe"]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    if specified:
        raise ValueError(f"找不到指定的 ES 工具：{specified}")
    from shutil import which
    result = which("es.exe")
    if result:
        return Path(result)
    raise ValueError("找不到 es.exe。请参照使用说明配置 Everything 命令行工具。")


class Everything:
    def __init__(self, data, instance, es_path=None):
        self.data = data
        self.instance = instance
        self.es_path = es_path

    @property
    def managed(self):
        return self.instance == PORTABLE_INSTANCE and (self.data / "Everything.exe").is_file()

    def command(self, *arguments, timeout=90):
        exe = find_es(self.data, self.es_path)
        instance_args = ["-instance", self.instance] if self.instance else []
        return subprocess.run(
            [str(exe), *instance_args, *arguments], cwd=self.data,
            capture_output=True, timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW
        )

    def start(self):
        if self.command("-get-everything-version", timeout=10).returncode == 0:
            return
        if not self.managed:
            raise RuntimeError("未连接到 Everything。请启动相应实例后重试。")
        subprocess.Popen(
            [str(self.data / "Everything.exe"), "-instance", self.instance, "-startup", "-first-instance"],
            cwd=self.data, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        for _ in range(30):
            time.sleep(0.5)
            if self.command("-get-everything-version", timeout=10).returncode == 0:
                return
        raise RuntimeError("Everything 未能启动。请检查便携版设置。")

    def export(self, destination, progress):
        self.start()
        progress("等待 Everything 索引并导出文件列表…")
        result = self.command(
            "-timeout", "600000", "-full-path", "-size", "-dm", "-no-digit-grouping",
            "-size-format", "1", "-date-format", "2", "-utf8-bom",
            "-export-csv", str(destination), "file:",
            timeout=660,
        )
        if result.returncode or not destination.is_file():
            details = (result.stderr or result.stdout).decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Everything 导出失败（{result.returncode}）。{details}")


@dataclass(frozen=True)
class Filters:
    text: str = ""
    category: str = ""
    area: str = ""
    drive: str = ""
    order: str = "从大到小"

    def where(self):
        tests, values = [], []
        for col, val in (("category", self.category), ("area", self.area), ("drive", self.drive)):
            if val:
                tests.append(f"{col} = ?")
                values.append(val)
        if search := self.text.strip():
            tests.append("instr(path_fold, ?) > 0")
            values.append(search.lower().replace("/", "\\"))
        return (" WHERE " + " AND ".join(tests) if tests else ""), values

    def ordered_from(self):
        if self.text.strip() and not (self.category or self.area or self.drive):
            # A text search scans paths. Sorting the matches avoids random reads in a sort index.
            return " FROM files NOT INDEXED"
        return " FROM files"


class Catalog:
    def __init__(self, data):
        self.data = data
        data.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")

    def connect(self):
        return sqlite3.connect(self.data / "catalog.sqlite3", timeout=15)

    def refresh(self, source, progress):
        rules = Rules(APP / "分类规则.json")
        with tempfile.TemporaryDirectory(prefix="refresh-", dir=self.data) as temporary:
            listing = Path(temporary) / "everything.csv"
            source.export(listing, progress)
            return self.import_listing(listing, rules, source, progress)

    def import_listing(self, listing, rules, source, progress):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with listing.open(encoding="utf-8-sig", newline="") as stream, closing(self.connect()) as db, db:
            reader = csv.DictReader(stream)
            columns = {name.strip().lower(): name for name in (reader.fieldnames or [])}
            path_col = next((columns[key] for key in ("filename", "full path", "full path name") if key in columns), None)
            size_col = columns.get("size")
            modified_col = columns.get("date modified")
            if not all((path_col, size_col, modified_col)):
                raise ValueError(f"无法读取 Everything 导出列：{reader.fieldnames}")
            db.execute("PRAGMA cache_size=-65536")
            db.execute("BEGIN IMMEDIATE")
            db.execute("DROP TABLE IF EXISTS files")
            db.execute("""CREATE TABLE files (
                path TEXT PRIMARY KEY, path_fold TEXT NOT NULL, name TEXT NOT NULL,
                drive TEXT NOT NULL, extension TEXT NOT NULL, category TEXT NOT NULL,
                area TEXT NOT NULL, size INTEGER, modified TEXT NOT NULL
            )""")
            batch = []
            count = 0
            excluded = tuple(str(folder).rstrip("\\").lower() for folder in (self.data.resolve(), APP))
            allowed_drives = {root[:2] for root in drive_roots()}
            for row in reader:
                path = row.get(path_col) or ""
                drive = path[:2].upper()
                path_fold = path.lower()
                if drive not in allowed_drives or path[2:3] != "\\" or any(
                    child_of(path_fold, folder) for folder in excluded
                ):
                    continue
                name = path.rpartition("\\")[2]
                if not name:
                    continue
                extension, category = rules.classify(name)
                size_value = (row.get(size_col) or "").strip()
                size = int(size_value) if size_value else None
                modified = filetime_text(row.get(modified_col) or "")
                batch.append((path, path_fold, name, drive, extension, category, rules.area(path_fold, drive, extension), size, modified))
                if len(batch) >= 10_000:
                    db.executemany("INSERT OR IGNORE INTO files VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", batch)
                    count += len(batch)
                    batch.clear()
                    if count % 50_000 == 0:
                        progress(f"正在分类，已处理 {count:,} 项…")
            db.executemany("INSERT OR IGNORE INTO files VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", batch)
            count = db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            if count == 0:
                raise RuntimeError("Everything 没有返回本地固定磁盘的文件。请确认索引完成并包含磁盘。")
            progress(f"正在建立排序索引，共 {count:,} 个文件…")
            for column, definition in INDEXES.items():
                db.execute(f"CREATE INDEX files_by_{column} ON files({definition})")
            db.execute("ANALYZE files")
            db.executemany(
                "INSERT OR REPLACE INTO meta VALUES (?, ?)",
                [("time", now), ("source", source.instance or "默认实例"),
                 ("mode", "普通用户目录索引" if source.managed else "已有 Everything 索引"),
                 ("roots", ", ".join(sorted(allowed_drives)))],
            )
        return count

    def summary(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            meta = dict(db.execute("SELECT key, value FROM meta"))
            if "time" not in meta:
                return meta, {}, {}, {}
            groups = []
            for column in ("category", "area", "drive"):
                groups.append({
                    label: (count, total or 0, missing)
                    for label, count, total, missing in db.execute(
                        f"SELECT {column}, count(*), sum(size), count(*) - count(size) FROM files GROUP BY {column}"
                    )
                })
            return meta, *groups

    def page(self, filters, page, limit):
        conditions, values = filters.where()
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            if not db.execute("SELECT 1 FROM meta WHERE key = 'time'").fetchone():
                return 0, 0, []
            total = db.execute("SELECT count(*) FROM files" + conditions, values).fetchone()[0]
            page = min(page, max(0, (total - 1) // limit))
            results = db.execute(
                "SELECT " + FIELDS + filters.ordered_from() + conditions
                + " ORDER BY " + ORDERS[filters.order] + " LIMIT ? OFFSET ?",
                (*values, limit, page * limit),
            ).fetchall()
        return total, page, results

    def export_csv(self, destination, filters):
        if destination.suffix.lower() != ".csv":
            raise ValueError("导出文件名须以 .csv 结尾。")
        conditions, values = filters.where()
        temp_path = None
        try:
            with closing(self.connect()) as db, tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8-sig", newline="", dir=destination.parent,
                suffix=".tmp", delete=False,
            ) as output:
                temp_path = Path(output.name)
                writer = csv.writer(output)
                writer.writerow(("文件名", "类别", "位置", "大小（字节）", "修改时间（本地）", "完整路径", "扩展名", "磁盘"))
                for name, category, area, size, modified, path, extension, drive in db.execute(
                    "SELECT " + FIELDS + filters.ordered_from() + conditions + " ORDER BY " + ORDERS[filters.order], values
                ):
                    row = (name, category, area, size, local_date(modified) if modified else "", path, extension, drive)
                    writer.writerow(map(csv_text, row))
            os.replace(temp_path, destination)
        finally:
            if temp_path:
                temp_path.unlink(missing_ok=True)
