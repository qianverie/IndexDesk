import csv
import hashlib
import json
import ctypes
import ntpath
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path


APP = Path(__file__).resolve().parent
_RUNTIME = Path(sys.executable).resolve().parent
PROGRAM_ROOT = APP.parent if _RUNTIME.name == "runtime" and _RUNTIME.parent / "app" == APP else APP
WORKSPACE_DATA = APP.parent.parent / "work" / "everything-file-catalog"
LOCAL_DATA = Path(os.environ.get("LOCALAPPDATA", str(APP)))
DEFAULT_DATA = WORKSPACE_DATA if WORKSPACE_DATA.is_dir() else LOCAL_DATA / "EverythingFileCatalog"
if APP == LOCAL_DATA / "Programs" / "IndexDesk Dev" and (LOCAL_DATA / "IndexDesk Dev" / "catalog.sqlite3").is_file():
    DEFAULT_DATA = LOCAL_DATA / "IndexDesk Dev"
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
FILES_SCHEMA = """CREATE TABLE files (
    path TEXT PRIMARY KEY, path_fold TEXT NOT NULL, name TEXT NOT NULL,
    drive TEXT NOT NULL, extension TEXT NOT NULL, category TEXT NOT NULL,
    area TEXT NOT NULL, size INTEGER, modified TEXT NOT NULL
)"""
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


def enable_wal(db):
    # The rollback-to-WAL transition can return BUSY immediately even with a busy_timeout.
    deadline = time.monotonic() + 15
    delay = .01
    while True:
        try:
            db.execute("PRAGMA journal_mode=WAL").fetchone()
            return
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", 0) & 255 != sqlite3.SQLITE_BUSY or time.monotonic() >= deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2, .2)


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


def read_source_options(data):
    try:
        value = json.loads((data / "source.json").read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, ValueError):
        return {}
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in ("instance", "es") if isinstance(value.get(key), str)}


def save_source_options(data, instance, tool=None):
    options = read_source_options(data)
    if instance is not None:
        options["instance"] = instance
    if tool is not None:
        options["es"] = tool
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=data, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(options, stream, ensure_ascii=False)
        os.replace(temporary, data / "source.json")
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def find_es(data, specified=None):
    candidates = [Path(specified)] if specified else [data / "es.exe", APP / "es.exe"]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    if specified:
        raise ValueError(f"找不到已选的索引工具 {specified}。请在索引设置中重新选择 es.exe，或恢复自动查找。")
    from shutil import which
    result = which("es.exe")
    if result:
        return Path(result)
    raise ValueError("找不到 Everything 命令行工具 es.exe。请在索引设置中选择已下载的 es.exe。")


class EverythingUnavailable(RuntimeError):
    """The selected command line client or its Everything instance is offline."""


class EverythingExportError(RuntimeError):
    """A connected instance failed to produce its CSV listing."""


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
        try:
            if self.connected():
                return
            if not self.managed:
                raise EverythingUnavailable("未连接到 Everything。请启动相应实例后重试。")
            subprocess.Popen(
                [str(self.data / "Everything.exe"), "-instance", self.instance, "-startup", "-first-instance"],
                cwd=self.data, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            for _ in range(30):
                time.sleep(0.5)
                if self.connected():
                    return
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            raise EverythingUnavailable(str(error)) from error
        raise EverythingUnavailable("Everything 未能启动。请检查便携版设置。")

    def connected(self):
        return self.command("-get-everything-version", timeout=10).returncode == 0

    def probe(self):
        try:
            return self.connected()
        except (ValueError, OSError, subprocess.TimeoutExpired):
            return False

    def has_tool(self):
        try:
            find_es(self.data, self.es_path)
        except (ValueError, OSError):
            return False
        return True

    def search(self, text, offset=0, limit=60, exact_path=False, *, parent=None):
        text = text.strip().replace("/", "\\")
        if len(text)>2 and text[0]==text[-1]=='"' and ntpath.isabs(text[1:-1]):
            text = text[1:-1]
        if (parent is None and len(text) < 2) or any(ord(character)<32 for character in text):
            return [], False
        if exact_path:
            if offset or not re.match(r"^[a-z]:\\",text,re.I):
                return [], False
            text = ntpath.normpath(text)
            if len(text) == 3:
                if text.upper() not in drive_roots():
                    return [], False
                return [{"path":text.upper(),"name":text.upper(),"folder":True,"sizeText":"","dateText":""}], False
        pattern = "^" + re.escape(text) + "$" if exact_path else re.escape(text)
        if parent is not None:
            # Match one path component so similarly named and nested folders cannot leak into the view.
            directory=ntpath.normpath(parent).rstrip("\\")+"\\"
            pattern="^"+re.escape(directory)+r"[^\\]*"+re.escape(text)+r"[^\\]*\\?$"
        # ES redirected console output can use the active Windows code page.
        # Its CSV exporter provides UTF-8 for paths regardless of that setting.
        with tempfile.TemporaryDirectory(prefix="disk-search-",dir=self.data) as scratch:
            destination = Path(scratch) / "results.csv"
            path_scope = ("-match-path",) if parent is not None or "\\" in text or ":" in text else ()
            try:
                result = self.command(
                    "-full-path", "-size", "-dm", "-date-format", "2", "-no-digit-grouping",
                    *(("-sort", "date-modified-descending") if not exact_path else ()), "-attributes", *path_scope,
                    "-count", str(offset+limit+1), "-viewport-offset", str(offset),
                    "-utf8-bom", "-export-csv", str(destination), "-regex", pattern, timeout=6,
                )
            except subprocess.TimeoutExpired as error:
                raise RuntimeError("Everything 搜索响应超时。") from error
            if result.returncode or not destination.is_file():
                raise RuntimeError("全盘搜索暂时未连接到 Everything。")
            with destination.open(encoding="utf-8-sig",newline="") as stream:
                rows = list(csv.DictReader(stream))
        matches = []
        for row in rows[:limit]:
            path = row.get("Filename","")
            if not path:
                continue
            size = (row.get("Size") or "").strip()
            attributes = (row.get("Attributes") or "").strip()
            folder = path.endswith("\\") or (attributes.isdecimal() and bool(int(attributes) & 0x10))
            trimmed = path.rstrip("\\") if len(path)>3 else path
            stamped = (row.get("Date Modified") or "").strip()
            modified = filetime_text(stamped) if stamped.isdecimal() else ""
            matches.append({"path":trimmed,"name":ntpath.basename(trimmed) or trimmed,
                            "folder":folder,"sizeText":size_text(int(size)) if size.isdecimal() else "",
                            "dateText":local_date(modified) if modified else ""})
        return matches, len(rows)>limit

    def inbox_files(self, root):
        """Read the immediate files of one organizer inbox without a full-drive export."""
        regex = "^" + re.escape(str(root).rstrip("\\") + "\\") + r"[^\\]+$"
        with tempfile.TemporaryDirectory(prefix="inbox-", dir=self.data) as scratch:
            output = Path(scratch) / "inbox.csv"
            try:
                result = self.command("-full-path", "-size", "-dm", "-match-path", "-utf8-bom",
                                      "-export-csv", str(output), "file:", "-regex", regex, timeout=8)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("收件箱索引响应超时") from exc
            if result.returncode or not output.is_file():
                raise RuntimeError("Everything 未连接")
            with output.open(encoding="utf-8-sig", newline="") as stream:
                return [Path(row["Filename"]) for row in csv.DictReader(stream) if row.get("Filename")]

    def application_files(self, previous_digest):
        """Read only launch-related extensions from the currently selected live index."""
        with tempfile.TemporaryDirectory(prefix="app-inventory-",dir=self.data) as scratch:
            destination = Path(scratch) / "applications.csv"
            result = self.command("-full-path","-timeout","5000","-size","-dm","-size-format","1","-date-format","2",
                                  "-no-digit-grouping","-sort","path","-utf8-bom","-export-csv",str(destination),
                                  "file:","ext:exe;com;lnk;url;appref-ms",timeout=10)
            if result.returncode or not destination.is_file():
                raise RuntimeError("应用索引暂不可用")
            with destination.open("rb") as stream:
                digest = hashlib.file_digest(stream,"sha256").hexdigest()
            if digest == previous_digest:
                return digest, None
            rules = Rules(APP / "分类规则.json")
            drives = {root[:2] for root in drive_roots()}
            ignored = (str(self.data.resolve()).lower(),str(PROGRAM_ROOT).lower())
            records = []
            with destination.open(encoding="utf-8-sig",newline="") as stream:
                reader = csv.DictReader(stream)
                if not {"Filename","Size","Date Modified"}.issubset(reader.fieldnames or ()):
                    raise ValueError("应用索引缺少文件属性")
                for row in reader:
                    path = row["Filename"]
                    folded = path.lower()
                    drive = path[:2].upper()
                    if drive not in drives or path[2:3]!="\\" or any(child_of(folded,root) for root in ignored):
                        continue
                    name = ntpath.basename(path)
                    extension = ntpath.splitext(name)[1][1:].lower()
                    records.append((path,name,extension,rules.area(folded,drive,extension),
                                    int(row["Size"] or 0),filetime_text(row["Date Modified"])))
            return digest, records

    def export(self, destination, progress):
        self.start()
        progress("等待 Everything 索引并导出文件列表…")
        try:
            result = self.command(
                "-timeout", "600000", "-full-path", "-size", "-dm", "-no-digit-grouping",
                "-size-format", "1", "-date-format", "2", "-utf8-bom",
                "-export-csv", str(destination), "file:",
                timeout=660,
            )
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            raise EverythingExportError(f"Everything 导出失败。{error}") from error
        if result.returncode or not destination.is_file():
            details = (result.stderr or result.stdout).decode("utf-8", errors="replace").strip()
            raise EverythingExportError(f"Everything 导出失败（{result.returncode}）。{details}")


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
            enable_wal(db)
            db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")

    def connect(self):
        return sqlite3.connect(self.data / "catalog.sqlite3", timeout=15)

    def metadata(self):
        with closing(self.connect()) as db:
            return dict(db.execute("SELECT key,value FROM meta WHERE key NOT LIKE 'storage_%'"))

    def native_search(self, text, offset, limit, exact_path=False, *, parent=None):
        query = text.strip().strip('"').replace("/", "\\").lower()
        if parent is None and len(query) < 2:
            return [], False
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            if parent is not None:
                prefix = ntpath.normpath(parent).rstrip("\\") + "\\"
                # Collapse indexed descendants to their immediate child in this directory.
                sql = """WITH children AS (
                    SELECT substr(path,?) AS tail,size,modified FROM files
                    WHERE path LIKE ? ESCAPE '!')
                    SELECT CASE WHEN instr(tail,char(92)) THEN substr(tail,1,instr(tail,char(92))-1)
                            ELSE tail END AS child, max(instr(tail,char(92))>0), max(size), max(modified)
                    FROM children GROUP BY child COLLATE NOCASE HAVING instr(lower(child),?)>0
                    ORDER BY 2 DESC,child COLLATE NOCASE LIMIT ? OFFSET ?"""
                escaped = prefix.replace("!", "!!").replace("%", "!%").replace("_", "!_")
                records = [(ntpath.join(prefix, name), name, folder, size, modified) for name,folder,size,modified
                           in db.execute(sql, (len(prefix)+1, escaped+"%", query, limit+1, offset))]
            else:
                condition = "path_fold=?" if exact_path else "instr(path_fold,?)>0"
                records = db.execute("SELECT path,name,0,size,modified FROM files WHERE "+condition+
                    " ORDER BY modified DESC,path LIMIT ? OFFSET ?", (query,limit+1,offset)).fetchall()
        return [{"path":path, "name":name, "folder":bool(folder), "sizeText":"" if folder else size_text(size),
                 "dateText":local_date(modified) if modified else ""} for path,name,folder,size,modified
                in records[:limit]], len(records)>limit

    def refresh(self, source, progress):
        rules = Rules(APP / "分类规则.json")
        with tempfile.TemporaryDirectory(prefix="refresh-", dir=self.data) as temporary:
            listing = Path(temporary) / "everything.csv"
            source.export(listing, progress)
            return self.import_listing(listing, rules, source, progress)

    def import_listing(self, listing, rules, source, progress):
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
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
            db.execute("DELETE FROM meta WHERE key IN ('storage_groups_v1','storage_extensions_v1')")
            db.execute("DROP TABLE IF EXISTS files")
            db.execute(FILES_SCHEMA)
            db.execute("DELETE FROM meta WHERE key IN ('native_stats','native_selection','full_scan_time')")
            db.execute("DROP TABLE IF EXISTS native_git")
            batch = []
            count = 0
            storage = {}
            unknown_formats = {}
            excluded = tuple(str(folder).rstrip("\\").lower() for folder in (self.data.resolve(), PROGRAM_ROOT))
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
                if size and size>0:
                    stats = storage.setdefault((drive,category),[0,0])
                    stats[0] += size
                    stats[1] += 1
                    if category==OTHER:
                        ext_stats=unknown_formats.setdefault((drive,extension),[0,0])
                        ext_stats[0]+=size
                        ext_stats[1]+=1
                modified = filetime_text(row.get(modified_col) or "")
                batch.append((path, path_fold, name, drive, extension, category, rules.area(path_fold, drive, extension), size, modified))
                if len(batch) >= 10_000:
                    db.executemany("INSERT OR IGNORE INTO files VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", batch)
                    count += len(batch)
                    batch.clear()
                    if count % 50_000 == 0:
                        progress(f"正在分类，已处理 {count:,} 项…")
            db.executemany("INSERT OR IGNORE INTO files VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", batch)
            input_count = count + len(batch)
            count = db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            if count == 0:
                raise RuntimeError("Everything 没有返回本地固定磁盘的文件。请确认索引完成并包含磁盘。")
            progress(f"正在建立排序索引，共 {count:,} 个文件…")
            for column, definition in INDEXES.items():
                db.execute(f"CREATE INDEX files_by_{column} ON files({definition})")
            db.execute("ANALYZE files")
            groups = ([{"drive": drive, "type": kind, "size": size, "count": items}
                       for (drive,kind),(size,items) in sorted(storage.items())]
                      if count == input_count else self._read_storage_groups(db))
            formats=([[drive,ext,size,n] for (drive,ext),(size,n) in unknown_formats.items()]
                     if count==input_count else self._read_storage_extensions(db))
            db.executemany(
                "INSERT OR REPLACE INTO meta VALUES (?, ?)",
                [("time", now), ("index_mode", "everything"), ("storage_groups_v1", json.dumps(groups,ensure_ascii=False)),
                 ("storage_extensions_v1",json.dumps(formats,ensure_ascii=False)),
                 ("source", source.instance or "默认实例"),
                 ("mode", "普通用户目录索引" if source.managed else "已有 Everything 索引"),
                 ("roots", ", ".join(sorted(allowed_drives)))],
            )
        return count

    @staticmethod
    def _read_storage_groups(db):
        return [{"drive": drive, "type": kind, "size": size, "count": count}
                for drive,kind,size,count in db.execute("""
                    SELECT drive,category,SUM(size),COUNT(*) FROM files NOT INDEXED
                    WHERE size>0 GROUP BY drive,category""")]

    @staticmethod
    def _read_storage_extensions(db):
        return db.execute("""SELECT drive,extension,SUM(size),COUNT(*) FROM files NOT INDEXED
            WHERE category=? AND size>0 GROUP BY drive,extension""",(OTHER,)).fetchall()

    def cleanup_inventory(self,drives):
        """Read one index revision. Use its path index to find crash reports outside profile defaults."""
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            if not drives or not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='files'").fetchone():
                return {}, "", []
            slots=",".join("?" for _ in drives)
            counts=dict(db.execute(f"SELECT drive,COUNT(*) FROM files WHERE drive IN ({slots}) GROUP BY drive",drives))
            stamp=db.execute("SELECT value FROM meta WHERE key='time'").fetchone()
            reports=[]
            for (path,) in db.execute("SELECT path FROM files WHERE path LIKE '%.dmp' AND path LIKE ?",("%\\Crashpad\\%",)):
                if path[:2].upper() in counts:
                    reports.append(Path(path))
            return counts,stamp[0] if stamp else "",reports

    def storage_groups(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            stamp = db.execute("SELECT value FROM meta WHERE key='time'").fetchone()
            if not stamp:
                return {"revision": "", "groups": []}
            cached = db.execute("SELECT value FROM meta WHERE key='storage_groups_v1'").fetchone()
            if cached:
                return {"revision": stamp[0], "groups": json.loads(cached[0])}
            groups = self._read_storage_groups(db)
            self._store_storage_snapshot(db,"storage_groups_v1",groups,stamp[0])
            return {"revision": stamp[0], "groups": groups}

    @staticmethod
    def _store_storage_snapshot(db,key,rows,stamp):
        # A reader can finish on its original snapshot while a refresh publishes a new revision.
        db.commit()
        db.execute("PRAGMA busy_timeout=250")
        try:
            with db:
                db.execute("""INSERT OR REPLACE INTO meta(key,value) SELECT ?,? WHERE EXISTS
                    (SELECT 1 FROM meta WHERE key='time' AND value=?)""",(key,json.dumps(rows,ensure_ascii=False),stamp))
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode & 255 != sqlite3.SQLITE_BUSY:
                raise

    def storage_extensions(self, drive, revision, available):
        """Group unrecognized formats within the same revision and online disks as the file list."""
        drives=[drive] if drive and drive in available else ([] if drive else available)
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            stamp=db.execute("SELECT value FROM meta WHERE key='time'").fetchone()
            if not stamp or stamp[0]!=revision:
                return {"items":[],"changed":True}
            if not drives:
                return {"items":[],"changed":False}
            cached=db.execute("SELECT value FROM meta WHERE key='storage_extensions_v1'").fetchone()
            if cached:
                rows=json.loads(cached[0])
            else:
                rows=self._read_storage_extensions(db)
                self._store_storage_snapshot(db,"storage_extensions_v1",rows,revision)
        totals={}
        for volume,ext,size,count in rows:
            if volume in drives:
                values=totals.setdefault(ext,[0,0])
                values[0]+=size
                values[1]+=count
        ordered=sorted(totals.items(),key=lambda item:(-item[1][0],item[0]))
        return {"items":[{"extension":ext,"size":size,"count":count} for ext,(size,count) in ordered],"changed":False}

    def storage_files(self, drive, category, cursor, revision, available=None, extension=None):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            stamp = db.execute("SELECT value FROM meta WHERE key='time'").fetchone()
            if not stamp or stamp[0] != revision:
                return {"items": [], "next": None, "changed": bool(stamp)}
            terms, args = ["size>0"], []
            if available is not None:
                if not available or (drive and drive not in available):
                    return {"items": [], "next": None, "changed": False}
                if not drive:
                    terms.append("drive IN ("+",".join("?" for _ in available)+")")
                    args.extend(available)
            for column, value in (("drive",drive),("category",category)):
                if value:
                    terms.append(column+"=?")
                    args.append(value)
            if extension is not None:
                terms.append("extension=?")
                args.append(extension)
            if cursor:
                size, rowid = map(int,cursor)
                terms.append("(size < ? OR (size = ? AND rowid > ?))")
                args.extend((size,size,rowid))
            index = "" if drive else (" INDEXED BY files_by_category" if category else " INDEXED BY files_by_size")
            query = ("SELECT rowid,name,path,category,size FROM files"+index+" WHERE "+" AND ".join(terms)+
                     " ORDER BY size DESC,rowid ASC LIMIT 61")
            rows = db.execute(query,args).fetchall()
            return {"items": [{"name":name,"path":path,"type":kind,"size":size}
                              for _,name,path,kind,size in rows[:60]],
                    "next": [rows[59][4],rows[59][0]] if len(rows)>60 else None, "changed":False}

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
