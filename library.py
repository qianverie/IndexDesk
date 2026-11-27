import ctypes
import csv
import json
import ntpath
import os
import re
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from catalog import APP, csv_text, local_date


FILE_GROUPS = {
    "图片": "jpg jpeg jfif png apng gif webp heif heic avif bmp tif tiff ico svg svgz raw dng arw nef cr2 cr3 psd psb ai eps fig xd sketch kra xcf afdesign afphoto",
    "视频": "mp4 mkv mov avi wmv webm flv m4v mpeg mpg m2ts 3gp rmvb vob",
    "音频": "mp3 wav flac aac m4a ogg opus wma aiff aif ape mid midi amr",
    "文档": "pdf doc docx docm odt rtf txt text md markdown epub mobi azw azw3 wps pages",
    "表格": "xls xlsx xlsm xlsb ods csv tsv numbers et",
    "演示": "ppt pptx pptm pps ppsx odp key dps",
    "三维与 CAD": "dwg dxf step stp igs iges stl obj fbx glb gltf blend max 3ds skp sldprt sldasm 3mf",
    "压缩文件": "zip rar 7z tar gz tgz bz2 xz zst",
}
FILE_TYPES = {ext: kind for kind, extensions in FILE_GROUPS.items() for ext in extensions.split()}
APP_GROUPS = ("游戏", "编程", "办公", "娱乐", "浏览器", "实用工具", "其他应用")
OTHER_APP = APP_GROUPS[-1]
LINK_EXTENSIONS = frozenset(("lnk", "url", "appref-ms"))
EXECUTABLES = frozenset(("exe", "com"))
SYSTEM_AREAS = frozenset(("Windows 系统", "程序与应用数据", "回收站"))
EXCLUDED_DIRECTORIES = frozenset((
    "node_modules", "node_cache", "bower_components", "site-packages", ".git", ".hg", ".svn",
    ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".nox",
    "vendor", ".cache", ".cargo", ".rustup", ".nuget", ".npm", ".pnpm", ".pnpm-store", ".yarn",
    ".gradle", ".m2", ".next", ".nuxt", ".svelte-kit", ".dart_tool", ".deno", ".devin", ".workbuddy",
    ".vs", "target", "dist", "build", "obj", "caches", "cache", "temp", "tmp",
    "system volume information", "$recycle.bin", ".thumbnails", "browsermetrics",
))
GAME_SCHEMES = ("steam", "steamlink", "com.epicgames.launcher", "epicgames", "uplay", "ubisoftconnect", "goggalaxy", "roblox", "roblox-player", "ms-xbl", "xbox")
TOOL_PATTERNS = (
    ("浏览器", r"\b(chrome|firefox|msedge|microsoft edge|brave|vivaldi|opera|chromium|arc browser|safari)\b|浏览器"),
    ("游戏", r"\b(steam|epic games|epicgameslauncher|gog galaxy|goggalaxy|ubisoft connect|uplay|battlenet|battle\.net|xbox|gamingoverlay|game bar|solitaire|casual games|minecraft|roblox|riot games|league of legends|valorant|rockstar games|fortnite|genshin|hoyoplay|steamapps|ubisoft game launcher)\b|原神|星穹铁道|崩坏|英雄联盟|无畏契约|游戏中心|游戏启动器|战网"),
    ("编程", r"\b(visual studio(?: code)?|vscode|code|cursor|antigravity|devenv|vslauncher|jetbrains|idea64|intellij|pycharm|webstorm|rider|clion|goland|phpstorm|datagrip|android studio|studio64|git(?: bash| gui| cmd)?|git-bash|github desktop|githubdesktop|powershell|python|idle|jupyter|anaconda|docker|postman|eclipse|arduino|qt creator|unity|unreal engine|godot|devin|windsurf|dev home|windows terminal|codex|mingw)\b|编程|开发者|开发工具|开发人员"),
    ("办公", r"\b(word|winword|excel|powerpnt|powerpoint|outlook|onenote|onemain|office|microsoftofficehub|microsoft 365|wps|kingsoft|et\.exe|wpp\.exe|libreoffice|soffice|notion|obsidian|adobe acrobat|acrobat|foxit|power bi|teams|slack|zoom|dingtalk|feishu|lark|chatgpt|deepseek|claude|copilot)\b|金山|飞书|钉钉|腾讯会议|企业微信|办公|有道云笔记|福昕"),
    ("娱乐", r"\b(spotify|vlc|potplayer|mpv|foobar2000|aimp|bilibili|netflix|youtube|plex|kodi|apple music|itunes|music\.ui|zunemusic|zunevideo|media player|qqmusic|cloudmusic|netease cloud music|discord|telegram|wechat|weixin|kugou|kuwo|douyin|qq|tencent video|clipchamp)\b|网易云音乐|酷狗|酷我|哔哩哔哩|腾讯视频|爱奇艺|优酷|抖音|微信|播放器|媒体播放器"),
    ("实用工具", r"\b(everything|7-zip|7zfm|winrar|bandizip|notepad|calculator|paint|snipping tool|snippingtool|photos|explorer|file explorer|powertoys|obs|obs64|idm|thunder|syncthing|localsend|anydesk|teamviewer|vpn|windows security|keepass|bitwarden|windows settings|administrative tools|command prompt|disk cleanup|task manager|remote desktop|registry editor|resource monitor|microsoft store|onedrive)\b|实用工具|截图工具|计算器|资源管理器|记事本|画图|照片|迅雷|压缩|设置"),
    ("编程", r"\b(deno|app verifier|application verifier|esbuild|windows app cert kit|tools for (?:desktop|uwp) apps)\b|^终端\b"),
    ("办公", r"\b(microsoft to do|power automate|workbuddy|sticky notes)\b|便笺|商家工作台"),
    ("娱乐", r"\bmusic database\b|录音机|相机|微软资讯|microsoft 资讯"),
    ("实用工具", r"(?i)vpn\b|\b(sandboxie|translucenttb|sogou pinyin|character map|memory diagnostics|odbc|system configuration|system information|recoverydrive|narrator|livecaptions|voiceaccess|magnify|steps recorder|on-screen keyboard|iscsi initiator|dfrgui)\b|安全中心|windows 备份|快速助手|手机连接|天气|时钟|远程|输入法|键盘"),
)
APP_RULES = tuple((group, re.compile(pattern, re.I)) for group, pattern in TOOL_PATTERNS)
HIDDEN_APP = re.compile(
    r"(?i)(?:^|[ _.-])(?:unins(?:tall)?\d*|updater?|setup|installer|crash(?:pad|reporter)?|maintenance|diagnostic)"
    r"(?:$|[ _.-])|reportcrash|bug[ _-]?report|install[ _-]?manager|elevation_service|notification_helper"
    r"|release notes|documentation for (?:desktop|uwp)|sample (?:desktop|uwp) apps|卸载|反安装|错误报告|故障排除"
)
CLI_PORTABLE = frozenset(("deno", "esbuild", "ffmpeg", "ffprobe", "node", "npm", "python", "pythonw", "python3"))
SUPPORT_LINK = re.compile(r"(?i)\b(help|feedback|forum|tutorial|website)\b|官方网站|网站$|皮肤下载|细胞词库")
WEB_ROLES = (
    ("游戏", ("steampowered.com", "steamcommunity.com", "epicgames.com", "roblox.com", "gog.com", "battlenet.com")),
    ("编程", ("github.com", "gitlab.com", "stackoverflow.com", "pypi.org", "developer.mozilla.org", "code.visualstudio.com")),
    ("办公", ("office.com", "microsoft365.com", "notion.so", "feishu.cn", "docs.google.com", "drive.google.com", "chatgpt.com")),
    ("娱乐", ("youtube.com", "youtu.be", "bilibili.com", "netflix.com", "spotify.com", "music.163.com", "douyin.com", "iqiyi.com")),
)
VIRTUAL_PREFIX = "shell:AppsFolder\\"
SCHEMA_VERSION = "2"
ORDER_BY = {
    "最近修改": "modified DESC, key",
    "名称 A–Z": "name COLLATE NOCASE, key",
    "从大到小": "size DESC, key",
}


def excluded(path):
    lowered = path.lower()
    parts = lowered.split("\\")[1:-1]
    return any(
        part in EXCLUDED_DIRECTORIES or part.endswith((".egg-info", ".dist-info"))
        or part.startswith(("dist.bak", "build.bak", "dist-backup", "build-backup"))
        for part in parts
    ) or any(fragment in lowered for fragment in ("\\resources\\app\\", "\\data\\worktrees\\"))


def local_path(path):
    return len(path) > 2 and path[1:3] == ":\\"


def atlas_folder(path):
    if not local_path(path):
        return "__virtual__"
    drive, relative = ntpath.splitdrive(ntpath.dirname(path))
    parts = relative.strip("\\").split("\\")
    # Preserve one level of useful organization below the familiar user locations.
    depth = 4 if parts[0].lower() == "users" else 2
    return drive + "\\" + "\\".join(parts[:depth])


def format_extension(path):
    return ntpath.splitext(path)[1].lower().lstrip(".")


def openable_types():
    assoc = ctypes.windll.shlwapi.AssocQueryStringW
    assoc.argtypes = (ctypes.c_uint, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint))
    assoc.restype = ctypes.c_long
    usable = {}
    for extension, group in FILE_TYPES.items():
        for property_id in (2, 4):  # ASSOCSTR_EXECUTABLE, ASSOCSTR_FRIENDLYAPPNAME
            buffer = ctypes.create_unicode_buffer(1024)
            capacity = ctypes.c_uint(len(buffer))
            if assoc(0, property_id, "." + extension, "open", buffer, ctypes.byref(capacity)) == 0 and buffer.value:
                usable[extension] = group
                break
    return usable


def app_group(name, target="", arguments=""):
    primary = f"{name} {ntpath.basename(target)}"
    links = re.findall(r"""(?:https?://|steam://|com\.epicgames\.launcher://)[^\s"']+""", arguments, re.I)
    if ":" in target and not local_path(target):
        links.insert(0, target)
    for link in links:
        try:
            url_type = urlsplit(link)
            host = (url_type.hostname or "").lower()
        except ValueError:
            continue
        if url_type.scheme.lower() in GAME_SCHEMES:
            return "游戏"
        for group, domains in WEB_ROLES:
            if any(host == domain or host.endswith("." + domain) for domain in domains):
                return group
    for value in (primary, f"{target} {arguments}"):
        for group, rule in APP_RULES:
            if rule.search(value):
                return group
    return OTHER_APP


def read_internet_shortcut(path):
    try:
        with open(path, "rb") as stream:
            content = stream.read(32_768)
    except OSError:
        return "", ""
    encoding = "utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    fields = {}
    for line in content.decode(encoding, errors="replace").splitlines():
        key, _, value = line.partition("=")
        if key.strip().lower() in ("url", "iconfile"):
            fields[key.strip().lower()] = value.strip()
    return fields.get("url", ""), fields.get("iconfile", "")


def start_menu_links(data_home):
    names = ("APPDATA", "ProgramData")
    for variable in names:
        if anchor := os.environ.get(variable):
            base = Path(anchor) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            for root, _, files in os.walk(base):
                for name in files:
                    if format_extension(name) in LINK_EXTENSIONS:
                        yield str(Path(root) / name)
    desktops = {Path(os.environ.get("USERPROFILE", str(data_home))) / "Desktop"}
    if public := os.environ.get("PUBLIC"):
        desktops.add(Path(public) / "Desktop")
    for base in desktops:
        if base.is_dir():
            for item in base.iterdir():
                if format_extension(item.name) in LINK_EXTENSIONS:
                    yield str(item)


def windows_apps(paths, data_home):
    engine = Path(os.environ["WINDIR"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", suffix=".json",
                                     dir=data_home, delete=False) as stream:
        requests = Path(stream.name)
        json.dump(paths, stream, ensure_ascii=False)
    try:
        response = subprocess.run(
            [str(engine), "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
             str(APP / "windows_apps.ps1"), str(requests)], check=True,
            creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, timeout=90,
        )
        return json.loads(response.stdout.decode("utf-8-sig"))
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Windows 快捷方式读取失败。{detail}") from error
    finally:
        requests.unlink(missing_ok=True)


@dataclass(frozen=True)
class Entry:
    key: str
    name: str
    kind: str
    category: str
    extension: str
    path: str
    target: str
    preview: str
    area: str
    size: int | None
    modified: str

    def values(self):
        searchable = f"{self.name}\n{self.path}\n{self.target}".lower()
        return (self.key, self.name, self.kind, self.category, self.extension, self.path, self.target,
                self.preview, self.area, self.size, self.modified, searchable)


@dataclass(frozen=True)
class LibraryFilter:
    kind: str = ""
    category: str = ""
    extension: str = ""
    text: str = ""
    order: str = "最近修改"
    date_from: str = ""
    date_until: str = ""
    hidden: tuple = ()
    folder: str = ""
    keys: tuple = ()

    def where(self):
        tests, values = [], []
        for col, val in (("kind", self.kind), ("category", self.category), ("extension", self.extension)):
            if val:
                tests.append(f"{col} = ?")
                values.append(val)
        if search := self.text.strip():
            tests.append("instr(searchable, ?) > 0")
            values.append(search.lower().replace("/", "\\") if ":/" in search else search.lower())
        for comparison, boundary in ((">=", self.date_from), ("<", self.date_until)):
            if boundary:
                tests.append(f"modified {comparison} ?")
                values.append(boundary)
        if self.hidden:
            groups = tuple(name for name in self.hidden if name != "应用")
            if groups:
                tests.append("category NOT IN (" + ",".join("?" for _ in groups) + ")")
                values.extend(groups)
            if "应用" in self.hidden:
                tests.append("kind <> '应用'")
        if self.folder:
            if self.folder == "__virtual__":
                tests.append("instr(path, ':\\') <> 2")
            else:
                prefix = self.folder.rstrip("\\").lower() + "\\"
                tests.append("substr(lower(path),1,?)=?")
                values.extend((len(prefix), prefix))
        if self.keys:
            tests.append("key IN (" + ",".join("?" for _ in self.keys) + ")")
            values.extend(self.keys)
        return (" WHERE " + " AND ".join(tests) if tests else ""), values


COLUMNS = "key,name,kind,category,extension,path,target,preview,area,size,modified"


class Library:
    def __init__(self, catalog):
        self.catalog = catalog
        self.home = catalog.data
        self.location = catalog.data / "library.sqlite3"
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS library_meta (key TEXT PRIMARY KEY, value TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS category_overrides (key TEXT PRIMARY KEY, category TEXT NOT NULL)")

    def connect(self):
        return sqlite3.connect(self.location, timeout=20)

    def snapshot(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            meta = dict(db.execute("SELECT key,value FROM library_meta"))
            if meta.get("schema") != SCHEMA_VERSION:
                return meta, {}, ()
            groups = dict(((kind, category), count) for kind, category, count in db.execute(
                "SELECT kind,category,count(*) FROM entries GROUP BY kind,category"
            ))
            formats = tuple((category, extension) for category, extension in db.execute(
                "SELECT DISTINCT category,extension FROM entries WHERE kind='文件' ORDER BY extension"
            ))
        return meta, groups, formats

    def rebuild(self, progress):
        progress("正在筛选可直接打开的文件…")
        types = openable_types()
        shortcuts = {}
        potential_apps = {}
        fields = ("key TEXT PRIMARY KEY, name TEXT, kind TEXT, category TEXT, extension TEXT, "
                  "path TEXT, target TEXT, preview TEXT, area TEXT, size INTEGER, modified TEXT, searchable TEXT")
        with closing(self.connect()) as db, db, closing(self.catalog.connect()) as full:
            full.execute("BEGIN")
            source_meta = dict(full.execute("SELECT key,value FROM meta"))
            if not source_meta.get("time"):
                raise RuntimeError("Everything 目录尚未建立，请刷新索引。")
            db.execute("BEGIN IMMEDIATE")
            db.execute("DROP TABLE IF EXISTS entries")
            db.execute(f"CREATE TABLE entries ({fields})")
            overrides = dict(db.execute("SELECT key,category FROM category_overrides"))
            stored, batch = 0, []
            exts = sorted(set(types) | LINK_EXTENSIONS | EXECUTABLES)
            param_list = ", ".join("?" for _ in exts)
            for path, name, extension, area, size, modified in full.execute(
                f"SELECT path,name,extension,area,size,modified FROM files NOT INDEXED WHERE extension IN ({param_list})", exts
            ):
                if area in SYSTEM_AREAS or excluded(path):
                    continue
                location_id = path.lower()
                if extension in LINK_EXTENSIONS:
                    shortcuts[location_id] = (path, area, modified)
                elif extension in EXECUTABLES:
                    stem = ntpath.splitext(name)[0]
                    group = app_group(stem)
                    parent = ntpath.basename(ntpath.dirname(path))
                    normalized = re.sub(r"[\W_]", "", stem.casefold())
                    parent = re.sub(r"[\W_]", "", parent.casefold())
                    main_program = len(normalized) >= 4 and normalized == parent
                    if (group != OTHER_APP or main_program or "\\desktop\\" in location_id) and (
                        stem.lower() not in CLI_PORTABLE and not HIDDEN_APP.search(name) and size and size >= 65_536
                    ):
                        potential_apps[location_id] = (path, name, group, area, size, modified)
                elif group := types.get(extension):
                    entry = Entry("file:" + location_id, name, "文件", group, extension, path, "", path, area, size, modified)
                    batch.append(entry.values())
                    if len(batch) >= 4000:
                        self.insert(db, batch)
                        stored += len(batch)
                        batch.clear()
            self.insert(db, batch)
            stored += len(batch)
            full.commit()
            progress(f"已筛选 {stored:,} 个文件，正在识别快捷方式和应用…")
            for path in start_menu_links(self.home):
                shortcuts.setdefault(path.lower(), (path, "开始菜单或桌面", ""))
            links = self.resolve_apps(db, shortcuts, potential_apps, types, overrides)
            db.execute("CREATE INDEX entries_by_kind ON entries(kind,category,extension)")
            db.execute("CREATE INDEX entries_by_category ON entries(category,modified DESC,key)")
            db.execute("CREATE INDEX entries_by_modified ON entries(modified DESC,key)")
            db.execute("CREATE INDEX entries_by_name ON entries(name COLLATE NOCASE,key)")
            db.execute("ANALYZE entries")
            db.executemany("INSERT OR REPLACE INTO library_meta VALUES (?,?)", (
                ("schema", SCHEMA_VERSION), ("catalog_time", source_meta["time"]),
                ("time", datetime.now(timezone.utc).isoformat(timespec="seconds")),
                ("roots", source_meta.get("roots", "")),
            ))
        return stored + links

    @staticmethod
    def insert(db, entries):
        db.executemany("INSERT OR IGNORE INTO entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", entries)

    def resolve_apps(self, db, shortcuts, potential_apps, types, overrides):
        inventory = windows_apps(
            [path for path, _, _ in shortcuts.values() if format_extension(path) == "lnk"], self.home
        )
        details = {row["path"].lower(): row for row in inventory.get("links", [])}
        entries, targets, shortcut_names = {}, set(), set()
        virtual_apps = {
            row["Name"].strip().casefold(): row["AppID"]
            for row in inventory.get("apps", [])
            if row.get("Name") and row.get("AppID") and "!" in row["AppID"] and not local_path(row["AppID"])
        }

        def add(entry, identity, arguments=""):
            dedup = (identity.lower(), arguments.strip())
            if dedup in targets:
                return
            targets.add(dedup)
            entries[entry.key] = entry

        for path, area, modified in sorted(shortcuts.values(), key=lambda item: (
            "\\desktop\\" not in item[0].lower(), item[0].casefold()
        )):
            detail = details.get(path.lower(), {})
            name, extension = ntpath.splitext(ntpath.basename(path))
            shortcut_type = extension.lower().lstrip(".")
            target = os.path.expandvars(detail.get("target") or "")
            arguments = detail.get("arguments") or ""
            icon_file = (detail.get("icon") or "").rpartition(",")[0]
            if shortcut_type == "url":
                target, icon_file = read_internet_shortcut(path)
                if "\\start menu\\" in path.lower() and SUPPORT_LINK.search(name):
                    continue
            elif not target and name.casefold() in virtual_apps:
                target = VIRTUAL_PREFIX + virtual_apps[name.casefold()]
            elif shortcut_type == "appref-ms":
                target = path
            if ntpath.basename(target).lower() == "explorer.exe":
                if app := re.search(r"""shell:AppsFolder\\([^\s"']+)""", arguments, re.I):
                    target = VIRTUAL_PREFIX + app.group(1)
            if not target or HIDDEN_APP.search(name) or HIDDEN_APP.search(ntpath.basename(target)):
                continue
            if local_path(target) and not os.path.isfile(target):
                continue
            if target.startswith("\\\\"):
                continue
            actual_type = format_extension(target) if local_path(target) else ""
            if actual_type in types:
                category = types[actual_type]
                add(Entry("shortcut:" + path.lower(), name, "文件", category, actual_type, path, target,
                          target, area, None, modified), target + "|shortcut", arguments)
                continue
            if local_path(target) and actual_type not in EXECUTABLES | LINK_EXTENSIONS:
                continue
            if shortcut_type == "url" and not re.match(r"^(https?://|[a-z][a-z0-9.+-]+:)", target, re.I):
                continue
            classification = app_group(name, target, arguments)
            if shortcut_type == "url" and classification == "浏览器":
                classification = OTHER_APP
            key = "shortcut:" + path.lower()
            icon_file = os.path.expandvars(icon_file).strip('"')
            preview = icon_file if local_path(icon_file) and os.path.isfile(icon_file) else ""
            if not preview and local_path(target):
                preview = target
            if target.startswith(VIRTUAL_PREFIX):
                preview = target
            add(Entry(key, name, "应用", overrides.get(key, classification), "", path, target,
                      preview, area, None, modified), target, arguments)
            shortcut_names.add(name.casefold())

        for row in inventory.get("apps", []):
            name = (row.get("Name") or "").strip()
            app_id = row.get("AppID") or ""
            if not name or not app_id or HIDDEN_APP.search(name) or name.casefold() in shortcut_names:
                continue
            if app_id == virtual_apps.get(name.casefold()):
                target = VIRTUAL_PREFIX + app_id
            elif local_path(app_id) and format_extension(app_id) in EXECUTABLES and os.path.isfile(app_id):
                target = app_id
            else:
                continue
            key = "app:" + target.lower()
            group = overrides.get(key, app_group(name, target))
            add(Entry(key, name, "应用", group, "", target, "", target, "开始菜单", None, ""), target)
        for path, filename, classification, area, size, modified in potential_apps.values():
            name = ntpath.splitext(filename)[0]
            key = "app:" + path.lower()
            add(Entry(key, name, "应用", overrides.get(key, classification), "", path, "", path,
                      area, size, modified), path)
        self.insert(db, [entry.values() for entry in entries.values()])
        return len(entries)

    def page(self, filters, page, limit):
        clause, values = filters.where()
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            if not db.execute("SELECT 1 FROM library_meta WHERE key='schema' AND value=?", (SCHEMA_VERSION,)).fetchone():
                return 0, 0, ()
            count = db.execute("SELECT count(*) FROM entries" + clause, values).fetchone()[0]
            page = min(page, max(0, (count - 1) // limit))
            entries = db.execute(
                f"SELECT {COLUMNS} FROM entries{clause} ORDER BY {ORDER_BY[filters.order]} LIMIT ? OFFSET ?",
                (*values, limit, page * limit),
            ).fetchall()
        return count, page, tuple(Entry(*entry) for entry in entries)

    def set_category(self, entry, category):
        if entry.kind != "应用" or category not in APP_GROUPS:
            raise ValueError("请选择有效的应用分类。")
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO category_overrides VALUES (?,?)", (entry.key, category))
            db.execute("UPDATE entries SET category=? WHERE key=?", (category, entry.key))

    def find(self, keys):
        if not keys:
            return {}
        markers = ", ".join("?" for _ in keys)
        with closing(self.connect()) as db:
            if not db.execute("SELECT 1 FROM library_meta WHERE key='schema' AND value=?", (SCHEMA_VERSION,)).fetchone():
                return {}
            entries = db.execute(f"SELECT {COLUMNS} FROM entries WHERE key IN ({markers})", keys).fetchall()
        return {row[0]: Entry(*row) for row in entries}

    def related(self, filters, per_group=3):
        base = replace(filters, kind="", category="", extension="")
        clause, values = base.where()
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            groups = db.execute(f"SELECT kind,category,count(*) FROM entries{clause} GROUP BY kind,category", values).fetchall()
            result = []
            for kind, category, count in groups:
                if (filters.kind == kind and not filters.category) or filters.category == category:
                    continue
                query, params = replace(base, kind=kind, category=category).where()
                rows = db.execute(
                    f"SELECT {COLUMNS} FROM entries{query} ORDER BY {ORDER_BY[filters.order]} LIMIT ?",
                    (*params, per_group),
                ).fetchall()
                result.append((kind, category, count, [Entry(*row) for row in rows]))
        return result

    def subgroups(self, filters):
        query, values = replace(filters, folder="", extension="").where()
        with closing(self.connect()) as db:
            db.create_function("parent_path", 1, lambda path: ntpath.dirname(path) if local_path(path) else "", deterministic=True)
            folders = db.execute(f"""SELECT parent_path(path) label, count(*) FROM entries{query}
                GROUP BY label HAVING label<>'' ORDER BY count(*) DESC,label LIMIT 800""", values).fetchall()
            formats = db.execute(f"""SELECT extension,count(*) FROM entries{query}
                GROUP BY extension HAVING extension<>'' ORDER BY count(*) DESC,extension""", values).fetchall()
            filtered, filtered_values = filters.where()
            total_size = db.execute(f"SELECT SUM(size) FROM entries{filtered}", filtered_values).fetchone()[0]
        return {"folders": folders, "formats": formats, "size": total_size}

    @staticmethod
    def boundary(day):
        return datetime.combine(day, time.min).astimezone(timezone.utc).isoformat()

    def grouped_totals(self, filters):
        clause, values = filters.where()
        with closing(self.connect()) as db:
            rows = db.execute(f"""SELECT CASE WHEN kind='应用' THEN '应用' ELSE category END AS label,
                count(*), SUM(size), MAX(modified)
                FROM entries{clause} GROUP BY label ORDER BY SUM(size) DESC, label""", values).fetchall()
        return [{"name": label, "count": count, "size": size, "modified": modified} for label, count, size, modified in rows]

    def breakdown(self, filters, level, sample_groups=30):
        clause, values = filters.where()
        extra = (" AND " if clause else " WHERE ") + """category IN ('图片','视频') AND preview<>'' AND
            extension IN ('jpg','jpeg','jfif','png','webp','gif','bmp','mp4','mkv','mov','avi','webm','wmv')"""
        expression = "atlas_bucket(path)" if level == "folder" else "CASE WHEN kind='应用' THEN '应用' ELSE category END"
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            db.create_function("atlas_bucket", 1, atlas_folder, deterministic=True)
            groups = db.execute(f"""SELECT {expression} AS label,count(*),SUM(size),MAX(modified)
                FROM entries{clause} GROUP BY label ORDER BY SUM(size) DESC,count(*) DESC,label""",values).fetchall()
            names = {row[0] for row in groups[:sample_groups]}
            samples = {}
            for label, key in db.execute(f"""WITH ranked AS (
                SELECT {expression} AS label,key,
                ROW_NUMBER() OVER(PARTITION BY {expression} ORDER BY size DESC,key) AS position
                FROM entries{clause}{extra}
            ) SELECT label,key FROM ranked WHERE position<=6 ORDER BY position""", values):
                if label in names:
                    samples.setdefault(label,[]).append(key)
            keys = [key for label in samples.values() for key in label]
            selected = {}
            if keys:
                markers = ",".join("?" for _ in keys)
                selected = {row[0]:Entry(*row) for row in db.execute(
                    f"SELECT {COLUMNS} FROM entries WHERE key IN ({markers})", keys
                )}
        return [{"name":label,"count":count,"size":size,"modified":modified,
                 "samples":[selected[key] for key in samples.get(label,[]) if key in selected]}
                for label,count,size,modified in groups]

    def activity(self, filters, days):
        today = date.today()
        start = today - timedelta(days=days-1)
        stop = today + timedelta(days=1)
        after, before = self.boundary(start), self.boundary(stop)
        clause, values = replace(
            filters, date_from=max(filters.date_from, after), date_until=min(filters.date_until or before, before),
        ).where()
        with closing(self.connect()) as db:
            rows = db.execute(f"""SELECT date(modified,'localtime') AS day,
                CASE WHEN kind='应用' THEN '应用' ELSE category END AS label, count(*)
                FROM entries{clause} GROUP BY day,label ORDER BY day,label""", values).fetchall()
        records = {(start + timedelta(days=i)).isoformat(): {} for i in range(days)}
        for key, label, count in rows:
            if key in records:
                records[key][label] = count
        return [{"day":key, "count":sum(groups.values()), "groups":groups} for key, groups in records.items()]

    def dated_groups(self, filters):
        clause, values = filters.where()
        with closing(self.connect()) as db:
            rows = db.execute(f"""SELECT COALESCE(date(modified,'localtime'),'') AS day,
                CASE WHEN kind='应用' THEN '应用' ELSE category END AS label, count(*)
                FROM entries{clause} GROUP BY day,label ORDER BY day DESC,label""", values).fetchall()
        groups = {}
        for day, label, count in rows:
            groups.setdefault(day,{})[label] = count
        return [{"day":day,"count":sum(values.values()),"groups":values} for day, values in groups.items()]

    def daily_entries(self, filters, day, offset, limit, balanced=False):
        suffix = ""
        if day:
            start = date.fromisoformat(day)
            after, before = self.boundary(start), self.boundary(start+timedelta(days=1))
            filters = replace(filters, date_from=max(filters.date_from,after), date_until=min(filters.date_until or before,before))
        elif filters.date_from or filters.date_until:
            return []
        else:
            suffix = "(modified IS NULL OR modified='')"
        query, values = filters.where()
        if suffix:
            query += (" AND " if query else " WHERE ") + suffix
        with closing(self.connect()) as db:
            order = ORDER_BY[filters.order]
            selection = f"SELECT {COLUMNS} FROM entries{query} ORDER BY {order}"
            if balanced:
                selection = f"""WITH by_type AS (
                    SELECT {COLUMNS}, ROW_NUMBER() OVER(PARTITION BY kind,category ORDER BY {order}) AS type_rank
                    FROM entries{query}
                ) SELECT {COLUMNS} FROM by_type ORDER BY type_rank,
                    CASE WHEN category IN ('图片','视频') THEN 0 ELSE 1 END,{order}"""
            rows = db.execute(selection + " LIMIT ? OFFSET ?", (*values,limit,offset)).fetchall()
        return [Entry(*row) for row in rows]

    def take(self, filters, limit):
        clause, values = filters.where()
        with closing(self.connect()) as db:
            rows = db.execute(f"SELECT {COLUMNS} FROM entries{clause} ORDER BY {ORDER_BY[filters.order]} LIMIT ?",
                              (*values,limit)).fetchall()
        return [Entry(*row) for row in rows]

    def insights(self):
        with closing(self.connect()) as db:
            where = " WHERE kind='文件' AND size>0 AND key NOT LIKE 'shortcut:%'"
            large = db.execute(f"SELECT {COLUMNS} FROM entries{where} ORDER BY size DESC,key LIMIT 4").fetchall()
            old = db.execute(f"""SELECT {COLUMNS} FROM entries{where} AND size>=? AND modified<>'' AND modified<?
                ORDER BY modified,key LIMIT 4""",
                (100 * 1024**2, self.boundary(date.today()-timedelta(days=180)))).fetchall()
            candidates = db.execute(f"""SELECT name,size,count(DISTINCT path) AS copies
                FROM entries{where} GROUP BY name COLLATE NOCASE,size HAVING copies>1
                ORDER BY size*(copies-1) DESC,copies DESC,name LIMIT 4""").fetchall()
            duplicates = []
            for name, size, copies in candidates:
                rows = db.execute(f"""SELECT {COLUMNS} FROM entries{where} AND name=? COLLATE NOCASE AND size=?
                    ORDER BY path LIMIT 4""", (name,size)).fetchall()
                duplicates.append({"name":name,"size":size,"count":copies,"items":[Entry(*row) for row in rows]})
        return {"largest":[Entry(*row) for row in large],"older":[Entry(*row) for row in old],"duplicates":duplicates}

    def export(self, destination, filters):
        if destination.suffix.lower() != ".csv":
            raise ValueError("导出文件名须以 .csv 结尾。")
        clause, values = filters.where()
        temp_path = None
        try:
            with closing(self.connect()) as db, tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8-sig", newline="", dir=destination.parent,
                suffix=".tmp", delete=False,
            ) as output:
                temp_path = Path(output.name)
                writer = csv.writer(output)
                writer.writerow(("名称", "类型", "分类", "格式", "路径", "快捷方式目标", "位置", "大小（字节）", "修改时间"))
                for name, kind, category, extension, path, target, area, size, modified in db.execute(
                    f"SELECT name,kind,category,extension,path,target,area,size,modified FROM entries{clause} ORDER BY {ORDER_BY[filters.order]}",
                    values
                ):
                    writer.writerow(map(csv_text, (name, kind, category, extension, path, target, area,
                                                    size, local_date(modified) if modified else "")))
            os.replace(temp_path, destination)
        finally:
            if temp_path:
                temp_path.unlink(missing_ok=True)
