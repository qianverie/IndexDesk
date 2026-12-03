import ctypes
import csv
import hashlib
import json
import logging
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
from stat import S_ISREG
from threading import Lock
from time import monotonic

try:
    from pypinyin import Style, lazy_pinyin
except ImportError:
    lazy_pinyin = None
from urllib.parse import urlsplit
from moved_applications import find_moved_programs
from work_titles import project_filenames, title_matches

from catalog import APP, csv_text, enable_wal, local_date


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
BROWSE_GROUPS = {**FILE_GROUPS,
    "安装包": "exe msi msix msixbundle appx appxbundle apk dmg pkg deb rpm",
    "代码": "py pyw ipynb js mjs cjs jsx ts tsx html htm css scss less vue svelte java kt kts go rs c h cpp hpp cs swift rb php sql sh bat cmd ps1 psd1 psm1 toml json yaml yml xml",
    "其他": "",
}
BROWSE_TYPES = {ext: kind for kind, extensions in BROWSE_GROUPS.items() for ext in extensions.split()}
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
    ".codex", ".dsh", ".workbuddy-ai", "pw-browsers",
))
CODEX_WORK_DIRECTORY = re.compile(r"\\documents\\codex\\\d{4}-\d{2}-\d{2}\\[^\\]+\\work\\")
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
    r"|^(?:git-(?:http-(?:fetch|push)|remote-(?:https?|ftps?)|credential-(?:manager(?:-core)?|wincred|helper)"
    r"|sh-i18n--envsubst)|obs-qsv-test|workbuddy-editor-supervisor)(?:\.exe)?$"
)
CLI_PORTABLE = frozenset(("deno", "esbuild", "ffmpeg", "ffprobe", "node", "npm", "python", "pythonw", "python3"))
APP_SUPPORT_DIRS = frozenset((
    "resources", "app.asar.unpacked", "binaries", "libexec", "3rdparty", "thirdparty",
    "dotnettools", "recorder-release", "desktop-runtime", "fake-player", "icreate",
))
APP_SUPPORT_NAMES = re.compile(
    r"[-_.](?:test|helper|supervisor|broker|overlay)(?:$|[-_.])"
    r"|^(?:agent|autoupdate|hardwareupdater|qbroker|sogouexe|teniodl|tinydl|feedback)$"
    r"|-(?:win32|win64)-(?:x86|x64|arm64)-(?:user|system)-"
)
WINDOWS_GUI_SUBSYSTEM = 2
WINDOWS_CONSOLE_SUBSYSTEM = 3
WEB_ROLES = (
    ("游戏", ("steampowered.com", "steamcommunity.com", "epicgames.com", "roblox.com", "gog.com", "battlenet.com")),
    ("编程", ("github.com", "gitlab.com", "stackoverflow.com", "pypi.org", "developer.mozilla.org", "code.visualstudio.com")),
    ("办公", ("office.com", "microsoft365.com", "notion.so", "feishu.cn", "docs.google.com", "drive.google.com", "chatgpt.com")),
    ("娱乐", ("youtube.com", "youtu.be", "bilibili.com", "netflix.com", "spotify.com", "music.163.com", "douyin.com", "iqiyi.com")),
)
VIRTUAL_PREFIX = "shell:AppsFolder\\"
# Localized names can also be published by input methods or cloud clients.
# Resolve these launcher queries to the installed, registered Windows identity.
WINDOWS_APP_QUERIES = {
    query: "app:" + VIRTUAL_PREFIX.lower() + app_id
    for app_id,names in (
        ("windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows.immersivecontrolpanel",
         ("设置","系统设置","windows 设置","windows设置","settings","windows settings")),
        ("microsoft.windows.photos_8wekyb3d8bbwe!app",
         ("照片","windows 照片","windows照片","photos","windows photos","microsoft photos")),
    )
    for query in names
}
SCHEMA_VERSION = "2"
ORDER_BY = {
    "最近修改": "modified DESC, key",
    "名称 A–Z": "name COLLATE NOCASE, key",
    "从大到小": "size DESC, key",
}
SEARCH_TYPE_ORDER = "CASE WHEN kind='应用' THEN 0 ELSE CASE category " + " ".join(
    f"WHEN '{category}' THEN {rank}" for rank, category in enumerate(FILE_GROUPS, 1)
) + f" ELSE {len(FILE_GROUPS) + 1} END END, "


def excluded(path):
    lowered = path.lower()
    parts = lowered.split("\\")[1:-1]
    if len(parts) >= 4 and parts[0] == "sandbox" and parts[3] in {"drive", "user"}:
        return True
    return bool(CODEX_WORK_DIRECTORY.search(lowered)) or any(
        part in EXCLUDED_DIRECTORIES or part.endswith((".egg-info", ".dist-info"))
        or part.startswith(("dist.bak", "build.bak", "dist-backup", "build-backup", "backup-run-launcher-"))
        for part in parts
    ) or any(fragment in lowered for fragment in (
        "\\resources\\app\\", "\\data\\worktrees\\",
        "\\web applications\\manifest resources\\",
    ))


def local_path(path):
    return isinstance(path,str) and re.match(r"^[A-Za-z]:\\",path) is not None


def search_input(value, keyword_limit):
    text = str(value).strip()
    candidate = text[1:-1] if len(text) >= 2 and text[0] == text[-1] == '"' else text
    if ntpath.splitdrive(candidate)[0] and ntpath.isabs(candidate):
        return candidate.replace("/", "\\")[:32767]
    return text[:keyword_limit]


def atlas_folder(path):
    if not local_path(path):
        return "__virtual__"
    drive, relative = ntpath.splitdrive(ntpath.dirname(path))
    parts = relative.strip("\\").split("\\")
    # Preserve one level of useful organization below the familiar user locations.
    depth = 4 if parts[0].lower() == "users" else 2
    return drive + "\\" + "\\".join(parts[:depth])


def app_support_path(path):
    _, relative = ntpath.splitdrive(path.casefold())
    *parents, filename = relative.strip("\\").split("\\")
    stem = ntpath.splitext(filename)[0]
    return (parents[:2] == ["users", "all users"] or excluded(path)
            or any(part in APP_SUPPORT_DIRS for part in parents)
            or bool(APP_SUPPORT_NAMES.search(stem)))


def program_subsystem(path):
    """Check the PE header without loading or running the executable."""
    try:
        with open(path, "rb") as stream:
            dos_header = stream.read(64)
            if len(dos_header) != 64 or dos_header[:2] != b"MZ":
                return None
            stream.seek(int.from_bytes(dos_header[60:64], "little"))
            header = stream.read(94)
    except (OSError, ValueError):
        return None
    if len(header) != 94 or header[:4] != b"PE\0\0":
        return None
    optional_size = int.from_bytes(header[20:22], "little")
    characteristics = int.from_bytes(header[22:24], "little")
    magic = int.from_bytes(header[24:26], "little")
    if optional_size < 70 or magic not in {0x10b, 0x20b} or characteristics & 0x2000:
        return None
    return int.from_bytes(header[92:94], "little")


def format_extension(path):
    return ntpath.splitext(path)[1].lower().lstrip(".")


def openable_types(extensions=None):
    assoc = ctypes.windll.shlwapi.AssocQueryStringW
    assoc.argtypes = (ctypes.c_uint, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint))
    assoc.restype = ctypes.c_long
    usable = {}
    for extension in FILE_TYPES if extensions is None else extensions:
        if extension not in FILE_TYPES:
            continue
        for property_id in (2, 4):  # ASSOCSTR_EXECUTABLE, ASSOCSTR_FRIENDLYAPPNAME
            buffer = ctypes.create_unicode_buffer(1024)
            capacity = ctypes.c_uint(len(buffer))
            if assoc(0, property_id, "." + extension, "open", buffer, ctypes.byref(capacity)) == 0 and buffer.value:
                usable[extension] = FILE_TYPES[extension]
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


def shell_folder(value,fallback,public=False):
    if os.name=="nt":
        import winreg
        hive=winreg.HKEY_LOCAL_MACHINE if public else winreg.HKEY_CURRENT_USER
        try:
            with winreg.OpenKey(hive,r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as shell:
                path=os.path.expandvars(winreg.QueryValueEx(shell,value)[0])
                if ntpath.isabs(path):
                    return Path(path)
        except OSError:
            pass
    return Path(fallback)

def desktop_directories(data_home):
    directories=[shell_folder("Desktop",Path(os.environ.get("USERPROFILE",str(data_home)))/"Desktop")]
    if public:=os.environ.get("PUBLIC"):
        directories.append(shell_folder("Common Desktop",Path(public)/"Desktop",public=True))
    return list(dict.fromkeys(directories))


def start_menu_directories():
    for variable in ("APPDATA", "ProgramData"):
        if anchor := os.environ.get(variable):
            yield Path(anchor) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def start_menu_links(data_home):
    for base in start_menu_directories():
        for root, _, files in os.walk(base):
            for name in files:
                if format_extension(name) in LINK_EXTENSIONS:
                    yield str(Path(root) / name)
    for base in desktop_directories(data_home):
        if base.is_dir():
            for item in base.iterdir():
                if format_extension(item.name) in LINK_EXTENSIONS:
                    yield str(item)


def portable_program(path,name,area,size,modified):
    location_id = path.lower()
    stem = ntpath.splitext(name)[0]
    group = app_group(stem)
    parent = ntpath.basename(ntpath.dirname(path))
    normalized = re.sub(r"[\W_]", "", stem.casefold())
    parent = re.sub(r"[\W_]", "", parent.casefold())
    main_program = len(normalized) >= 4 and normalized == parent
    launcher_name = normalized.removesuffix("launcher")
    named_launcher = launcher_name != normalized and len(launcher_name) >= 4 and parent.startswith(launcher_name) and parent != launcher_name
    if (group != OTHER_APP or main_program or named_launcher or "\\desktop\\" in location_id) and (
        stem.lower() not in CLI_PORTABLE and not HIDDEN_APP.search(name)
        and size and size >= 65_536 and not app_support_path(path)
    ):
        subsystem = program_subsystem(path)
        if subsystem == WINDOWS_GUI_SUBSYSTEM or (named_launcher and subsystem == WINDOWS_CONSOLE_SUBSYSTEM):
            return (path, name, group, area, size, modified)


def menu_snapshot(home):
    links = {}
    # Existing libraries must refresh their localized names and registered actions once.
    signature = hashlib.sha256(b"registered-menu-v4\0")
    for path in sorted(start_menu_links(home),key=str.casefold):
        try:
            stat = os.stat(path)
        except FileNotFoundError:
            continue
        links[path.lower()] = path
        signature.update(json.dumps([path,stat.st_mtime_ns,stat.st_size,stat.st_ino]).encode())
    return links,signature.hexdigest()


def target_signature(paths):
    digest = hashlib.sha256()
    for path in sorted(set(paths)):
        try:
            stat = os.stat(path)
            identity = (stat.st_mtime_ns,stat.st_size,stat.st_ino)
        except OSError:
            identity = None
        digest.update(json.dumps([path,identity]).encode())
    return digest.hexdigest()


def package_registration_stamp():
    import winreg
    stamps = []
    for key in (r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages",
                r"Software\Classes\ActivatableClasses\Package"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key) as handle:
                stamps.append(winreg.QueryInfoKey(handle))
        except OSError:
            stamps.append(None)
    return json.dumps(stamps)


def shell_namespace_target(row):
    return re.fullmatch(r"::\{[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}\}", row.get("shellTarget") or "", re.I) is not None


def windows_apps(paths, data_home, *, verify_moved=False):
    engine = Path(os.environ["WINDIR"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", suffix=".json",
                                     dir=data_home, delete=False) as stream:
        requests = Path(stream.name)
        json.dump(paths, stream, ensure_ascii=False)
    try:
        response = subprocess.run(
            [str(engine), "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
             str(APP / "windows_apps.ps1"), str(requests), *(["-VerifyMoved"] if verify_moved else [])], check=True,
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

    def values(self, other_names=()):
        searchable = f"{self.name}\n{self.path}\n{self.target}".lower()
        if self.kind == "应用":
            aliases = {label.casefold() for label in other_names}
            for label in (self.name, *other_names):
                if lazy_pinyin and re.search(r"[\u3400-\u9fff]", label):
                    for style in (Style.NORMAL, Style.FIRST_LETTER):
                        value = re.sub(r"[^a-z0-9]", "", "".join(lazy_pinyin(label,style=style)).lower())
                        if len(value)>1:
                            aliases.add(value)
            searchable += "".join("\nalias:" + value + "\n" for value in sorted(aliases))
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
    desktop_prefixes: tuple = ()
    relevance: bool = False
    type_first: bool = False
    preferred_apps: tuple = ()
    launch_desktops: tuple = ()
    work_titles: tuple | None = None
    project_files: tuple = ()
    hidden_apps: tuple = ()
    file_type: str = ""

    def with_project_matches(self, home):
        if self.work_titles is not None or not self.search_terms() or self.kind=="应用":
            return self
        query = self.query_text()
        if any(char in query for char in "/\\*"):
            return self
        location = home / "projects.sqlite3"
        if not location.is_file():
            return replace(self,work_titles=())
        try:
            with closing(sqlite3.connect(location.resolve().as_uri()+"?mode=ro",uri=True,timeout=0.15)) as db:
                db.execute("BEGIN")
                matches = title_matches(db,query)
                files = project_filenames(db,self.search_terms())
        except sqlite3.OperationalError as error:
            if getattr(error,"sqlite_errorcode",0) not in {sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED,sqlite3.SQLITE_CANTOPEN}:
                raise
            return replace(self,work_titles=())
        rows = {}
        for quality,cover,pid,key,path,title,owner in matches:
            rows.setdefault("file:"+key,(title,owner))
        return replace(self,work_titles=tuple((key,*labels) for key,labels in rows.items()),project_files=files)

    def title_keys(self):
        return json.dumps([hit[0] for hit in self.work_titles],ensure_ascii=False)

    def query_text(self):
        query = search_input(self.text, len(self.text)).lower()
        if ":/" in query:
            query = query.replace("/", "\\")
        return query

    def search_terms(self):
        query = self.query_text()
        if not query or self.extension_pattern():
            return ()
        if not self.relevance or "\\" in query or "/" in query:
            return (query,)
        return tuple(dict.fromkeys(query.split()))

    def extension_pattern(self):
        match = re.fullmatch(r"\*\.([a-z0-9]{1,20})", self.text.strip().lower())
        return match[1] if match else ""

    def sorting(self):
        order = ORDER_BY[self.order]
        query = self.query_text()
        type_order = SEARCH_TYPE_ORDER if self.type_first else ""
        if not self.relevance or not query or self.extension_pattern():
            return type_order + order, ()
        exact = local_path(query)
        path_order = "CASE WHEN lower(path)=? THEN 0 ELSE 1 END, " if exact else ""
        # An exact program name and an exact search alias identify the same quality of match.
        # Break those ties using the user's launch history and the actual shortcut locations.
        preference = ""
        if self.preferred_apps:
            levels = " ".join(f"WHEN ? THEN {i}" for i in range(len(self.preferred_apps)))
            preference = f"CASE WHEN kind='应用' THEN CASE key {levels} ELSE {len(self.preferred_apps)} END ELSE {len(self.preferred_apps)} END, "
        roots = self.launch_desktops or tuple(desktop_directories(Path.home()))
        desktop_source = " OR ".join("(instr(lower(path),?)=1 AND instr(substr(path,?),char(92))=0)" for _ in roots) or "0"
        locations = []
        for root in roots:
            prefix = str(root).lower().rstrip("\\") + "\\"
            locations.extend((prefix,len(prefix)+1))
        menus = [str(p).lower().rstrip("\\")+"\\" for p in start_menu_directories()]
        menu_source = " OR ".join("instr(lower(path),?)=1" for _ in menus) or "0"
        title_rank = "WHEN key IN (SELECT value FROM json_each(?)) THEN 1 " if self.work_titles else ""
        windows_app = WINDOWS_APP_QUERIES.get(query)
        native_exact = "WHEN key=? THEN 0 " if windows_app else ""
        native_tie = "CASE WHEN key=? THEN 0 ELSE 1 END, " if windows_app else ""
        native_arg = (windows_app,) if windows_app else ()
        project_order = "CASE WHEN key IN (SELECT value FROM json_each(?)) THEN 0 ELSE 1 END, " if self.project_files else ""
        return (
            path_order + type_order + "CASE WHEN lower(name)=? THEN 0 "
            "WHEN kind='应用' AND instr(searchable, char(10)||'alias:'||?||char(10))>0 THEN 0 "
            + native_exact + title_rank + "WHEN instr(lower(name),?)=1 THEN CASE "
            "WHEN kind='文件' AND lower(name)=?||'.'||extension THEN 1 ELSE 2 END "
            "WHEN instr(lower(name),?)>0 THEN 3 ELSE 4 END, "
            + preference + native_tie + f"CASE WHEN kind='应用' AND key LIKE 'shortcut:%' AND ({desktop_source}) THEN 0 "
            f"WHEN kind='应用' AND key LIKE 'shortcut:%' AND ({menu_source}) THEN 1 "
            "WHEN kind='应用' AND key LIKE 'shortcut:%' THEN 2 WHEN kind='应用' THEN 3 ELSE 4 END, "
            "CASE WHEN lower(name)=? THEN 0 ELSE 1 END, " + project_order + order,
            ((query,) if exact else ()) + (query,query) + native_arg + ((self.title_keys(),) if self.work_titles else ())
            + (query, query, query, *self.preferred_apps, *native_arg, *locations, *menus, query)
            + ((json.dumps([key for key,names in self.project_files],ensure_ascii=False),) if self.project_files else ()),
        )

    def where(self):
        tests, values = [], []
        if self.file_type == "media":
            tests.append("kind='文件' AND category IN ('视频','音频')")
        elif self.file_type == "screenshots":
            tests.append("kind='文件' AND category='图片' AND (" +
                         " OR ".join("instr(lower(path),?)>0" for _ in range(6)) + ")")
            values.extend(("screenshot", "screen shot", "screen capture", "截图", "屏幕快照", "屏幕捕获"))
        if self.hidden_apps:
            tests.append("key NOT IN ("+",".join("?" for _ in self.hidden_apps)+")")
            values.extend(self.hidden_apps)
        if extension := self.extension_pattern():
            tests.extend(("kind = '文件'", "extension = ?"))
            values.append(extension)
        for col, val in (("kind", self.kind), ("category", self.category), ("extension", self.extension)):
            if val:
                tests.append(f"{col} = ?")
                values.append(val)
        terms = self.search_terms()
        if terms:
            match = " AND ".join("instr(searchable, ?) > 0" for term in terms)
            values.extend(terms)
            windows_app=WINDOWS_APP_QUERIES.get(self.query_text()) if self.relevance else None
            if windows_app:
                match = "(" + match + " OR key=?)"
                values.append(windows_app)
            if self.work_titles:
                match = "(" + match + " OR key IN (SELECT value FROM json_each(?)))"
                values.append(self.title_keys())
            tests.append(match)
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
        if self.desktop_prefixes:
            tests.append("kind = '应用' AND key LIKE 'shortcut:%'")
            tests.append("(" + " OR ".join("instr(lower(path),?)=1" for _ in self.desktop_prefixes) + ")")
            values.extend(self.desktop_prefixes)
        if self.keys:
            tests.append("key IN (" + ",".join("?" for _ in self.keys) + ")")
            values.extend(self.keys)
        return (" WHERE " + " AND ".join(tests) if tests else ""), values


COLUMNS = "key,name,kind,category,extension,path,target,preview,area,size,modified"
CREATE_SEARCH = """CREATE VIRTUAL TABLE search_trigrams USING
    fts5(searchable,content='entries',content_rowid='rowid',tokenize='trigram')"""


class Library:
    def __init__(self, catalog):
        self.catalog = catalog
        self.home = catalog.data
        self.location = catalog.data / "library.sqlite3"
        self.file_queue = catalog.data / "file-index-queue.sqlite3"
        self._shortcut_lock = Lock()
        self._inventory_due = 0
        self._registration_due = monotonic() + 180
        with closing(self.connect()) as db, db:
            enable_wal(db)
            db.execute("CREATE TABLE IF NOT EXISTS library_meta (key TEXT PRIMARY KEY, value TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS category_overrides (key TEXT PRIMARY KEY, category TEXT NOT NULL)")
        with closing(sqlite3.connect(self.file_queue)) as queue, queue:
            queue.execute("""CREATE TABLE IF NOT EXISTS pending (
                id INTEGER PRIMARY KEY AUTOINCREMENT, paths TEXT NOT NULL, bento INTEGER NOT NULL)""")

    def connect(self):
        return sqlite3.connect(self.location, timeout=20)

    def snapshot(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            meta = dict(db.execute("SELECT key,value FROM library_meta WHERE key NOT IN ('app_sources','app_targets')"))
            if meta.get("schema") != SCHEMA_VERSION:
                return meta, {}, ()
            groups = dict(((kind, category), count) for kind, category, count in db.execute(
                "SELECT kind,category,count(*) FROM entries GROUP BY kind,category"
            ))
            formats = tuple((category, extension) for category, extension in db.execute(
                "SELECT DISTINCT category,extension FROM entries WHERE kind='文件' ORDER BY extension"
            ))
        return meta, groups, formats

    def rebuild(self, progress, *, apps_only=False):
        progress("正在读取开始菜单和桌面快捷方式…" if apps_only else "正在筛选可直接打开的文件…")
        types = {} if apps_only else openable_types()
        shortcuts = {}
        potential_apps = {}
        fields = ("key TEXT PRIMARY KEY, name TEXT, kind TEXT, category TEXT, extension TEXT, "
                  "path TEXT, target TEXT, preview TEXT, area TEXT, size INTEGER, modified TEXT, searchable TEXT")
        with closing(self.connect()) as db, db, closing(self.catalog.connect()) as full:
            full.execute("BEGIN")
            source_meta = dict(full.execute("SELECT key,value FROM meta"))
            if not apps_only and not source_meta.get("time"):
                raise RuntimeError("Everything 目录尚未建立，请刷新索引。")
            db.execute("BEGIN IMMEDIATE")
            previous_schema = db.execute("SELECT value FROM library_meta WHERE key='schema'").fetchone()
            if apps_only and db.execute("SELECT 1 FROM library_meta WHERE key='catalog_time' AND value<>''").fetchone():
                return
            db.execute("DROP TABLE IF EXISTS search_trigrams")
            db.execute("DROP TABLE IF EXISTS entries")
            db.execute("DELETE FROM library_meta WHERE key='fts_cursor'")
            db.execute(f"CREATE TABLE entries ({fields})")
            overrides = dict(db.execute("SELECT key,category FROM category_overrides"))
            stored, batch = 0, []
            native = source_meta.get("index_mode") == "native"
            indexed_files = () if apps_only else full.execute(
                "SELECT path,name,extension,area,size,modified FROM files NOT INDEXED"
            )
            for path, name, extension, area, size, modified in indexed_files:
                if not native and (area in SYSTEM_AREAS or excluded(path)):
                    continue
                location_id = path.lower()
                if extension in LINK_EXTENSIONS:
                    shortcuts[location_id] = (path, area, modified)
                elif extension in EXECUTABLES:
                    if app := portable_program(path,name,area,size,modified):
                        potential_apps[location_id] = app
                entry = Entry("file:" + location_id, name, "文件", BROWSE_TYPES.get(extension, "其他"),
                              extension, path, "", path, area, size, modified)
                batch.append(entry.values())
                if len(batch) >= 4000:
                    self.insert(db, batch)
                    stored += len(batch)
                    batch.clear()
            self.insert(db, batch)
            stored += len(batch)
            roots = "" if apps_only else source_meta.get("roots", "")
            full.commit()
            if not apps_only:
                progress(f"已筛选 {stored:,} 个文件，正在识别快捷方式和应用…")
            app_sources = json.dumps([shortcuts,potential_apps],ensure_ascii=False)
            standard_links, signature = menu_snapshot(self.home)
            watched = set()
            stamp = package_registration_stamp()
            apps = self.resolve_apps(shortcuts,potential_apps,{} if native else types,overrides,standard_links,
                                     watched=watched,require_registration=bool(previous_schema))
            self.insert(db,apps)
            db.execute("CREATE INDEX entries_by_kind ON entries(kind,category,extension)")
            db.execute("CREATE INDEX entries_by_category ON entries(category,modified DESC,key)")
            db.execute("CREATE INDEX entries_by_modified ON entries(modified DESC,key)")
            db.execute("CREATE INDEX entries_by_name ON entries(name COLLATE NOCASE,key)")
            progress("正在建立快速搜索索引…")
            try:
                db.execute(CREATE_SEARCH)
            except sqlite3.OperationalError as error:
                if "no such module" not in str(error) and "no such tokenizer" not in str(error):
                    raise
            else:
                self._search_triggers(db)
                db.execute("INSERT INTO search_trigrams(search_trigrams) VALUES ('rebuild')")
            db.execute("ANALYZE entries")
            db.executemany("INSERT OR REPLACE INTO library_meta VALUES (?,?)", (
                ("schema", SCHEMA_VERSION), ("catalog_time", "" if apps_only else source_meta["time"]),
                ("scope", "apps" if apps_only else "full"),
                ("all_files", "1" if not apps_only else ""),
                ("index_mode", "none" if apps_only else source_meta.get("index_mode", "everything")),
                ("full_scan_time", source_meta.get("full_scan_time", "" if native else source_meta.get("time", ""))),
                ("native_stats", source_meta.get("native_stats", "{}")),
                ("native_selection", source_meta.get("native_selection", "[]")),
                ("time", datetime.now(timezone.utc).isoformat(timespec="seconds")),
                ("roots", roots), ("app_sources",app_sources), ("menu_signature",signature),
                ("app_inventory_digest",""),("app_targets",json.dumps(sorted(watched))),
                ("app_target_signature",target_signature(watched)),("app_package_stamp",stamp),
            ))
        return stored + len(apps)

    @staticmethod
    def insert(db, entries):
        db.executemany("INSERT OR IGNORE INTO entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", entries)

    @staticmethod
    def _search_ready(db):
        return db.execute("""SELECT count(*) FROM sqlite_master WHERE name IN
            ('search_trigrams','file_search_insert','file_search_delete')""").fetchone()[0] == 3

    @staticmethod
    def _search_triggers(db, *, migrating=False):
        # While backfilling, all keys below the committed cursor have postings.
        # Above it, the next batch observes the latest contents of entries.
        prefix = "partial_search" if migrating else "file_search"
        condition = ("{}.rowid <= (SELECT CAST(value AS INTEGER) FROM library_meta WHERE key='fts_cursor')"
                     if migrating else "{}.key GLOB 'file:*'")
        db.execute(f"""CREATE TRIGGER {prefix}_insert AFTER INSERT ON entries
            WHEN {condition.format('new')} BEGIN
                INSERT INTO search_trigrams(rowid,searchable) VALUES (new.rowid,new.searchable);
            END""")
        db.execute(f"""CREATE TRIGGER {prefix}_delete AFTER DELETE ON entries
            WHEN {condition.format('old')} BEGIN
                INSERT INTO search_trigrams(search_trigrams,rowid,searchable) VALUES ('delete',old.rowid,old.searchable);
            END""")

    @staticmethod
    def _discard_legacy_triggers(db):
        db.execute("DROP TRIGGER IF EXISTS file_search_insert")
        db.execute("DROP TRIGGER IF EXISTS file_search_delete")

    def migrate_search_batch(self, limit=512):
        with closing(self.connect()) as db, db:
            def needs_migration():
                return (not self._search_ready(db) and
                        db.execute("SELECT 1 FROM sqlite_master WHERE name='search_trigrams'").fetchone())
            if not needs_migration():
                return False
            db.execute("BEGIN IMMEDIATE")
            if not needs_migration():
                return False
            cursor = db.execute("SELECT value FROM library_meta WHERE key='fts_cursor'").fetchone()
            if cursor is None:
                self._discard_legacy_triggers(db)
                db.execute("DROP TABLE search_trigrams")
                db.execute(CREATE_SEARCH)
                db.execute("INSERT INTO library_meta VALUES ('fts_cursor','0')")
                self._search_triggers(db, migrating=True)
            after = int(cursor[0]) if cursor else 0
            rows = db.execute("SELECT rowid,searchable FROM entries WHERE rowid>? ORDER BY rowid LIMIT ?",
                              (after,limit)).fetchall()
            db.executemany("INSERT INTO search_trigrams(rowid,searchable) VALUES (?,?)",rows)
            if len(rows) == limit:
                db.execute("UPDATE library_meta SET value=? WHERE key='fts_cursor'", (rows[-1][0],))
                return True
            db.execute("DROP TRIGGER partial_search_insert")
            db.execute("DROP TRIGGER partial_search_delete")
            db.execute("DELETE FROM library_meta WHERE key='fts_cursor'")
            self._search_triggers(db)
            return False

    def sync_file_paths(self, paths, *, bento=False):
        paths = list(map(str, paths))
        if not paths:
            return
        # An independent commit survives even when the library writer is busy.
        with closing(sqlite3.connect(self.file_queue)) as queue, queue:
            ticket = queue.execute("INSERT INTO pending(paths,bento) VALUES (?,?)",
                                   (json.dumps(paths), bento)).lastrowid
        try:
            self._apply_next_file_job(ticket)
        except (sqlite3.Error, OSError):
            # The maintenance worker retries the committed ticket.
            return

    def _apply_next_file_job(self, ticket_requested=None):
        with closing(sqlite3.connect(self.file_queue)) as queue, queue:
            job = queue.execute("SELECT id,paths,bento FROM pending ORDER BY id LIMIT 1").fetchone()
            if not job or (ticket_requested is not None and job[0] != ticket_requested):
                return False
            ticket, paths, bento = job
            with closing(self.connect()) as db, db:
                db.execute("PRAGMA busy_timeout=50")
                db.execute("BEGIN IMMEDIATE")
                last = db.execute("SELECT value FROM library_meta WHERE key='last_file_job'").fetchone()
                if not last or ticket > int(last[0]):
                    if db.execute("SELECT 1 FROM sqlite_master WHERE name='entries'").fetchone():
                        if not self._search_ready(db):
                            self._discard_legacy_triggers(db)
                        self._apply_file_paths(db, list(map(Path,json.loads(paths))), bento)
                    db.execute("INSERT OR REPLACE INTO library_meta VALUES ('last_file_job',?)",(ticket,))
            # A crash here replays only the acknowledgement, never the change.
            queue.execute("DELETE FROM pending WHERE id=?", (ticket,))
            return True

    def _apply_file_paths(self, db, paths, bento):
        if db.execute("SELECT 1 FROM library_meta WHERE key='index_mode' AND value='native'").fetchone():
            from native_index import sync_paths
            sync_paths(self, db, paths)
            return
        all_files = db.execute("SELECT 1 FROM library_meta WHERE key='all_files' AND value='1'").fetchone()
        if bento:
            old, *renamed = paths
            key = "file:" + str(old).lower()
            row = db.execute(f"SELECT {COLUMNS} FROM entries WHERE key=?", (key,)).fetchone()
            if row:
                db.execute("DELETE FROM entries WHERE key=?", (key,))
                if renamed:
                    new = renamed[0]
                    ext = format_extension(str(new))
                    if all_files or ext in FILE_TYPES:
                        entry = replace(Entry(*row),key="file:"+str(new).lower(),name=new.name,extension=ext,
                                        path=str(new),preview=str(new),category=BROWSE_TYPES.get(ext, "其他"))
                        self.insert(db,[entry.values()])
            return
        from organizer_fs import physical
        for path in paths:
            ext = format_extension(str(path))
            if not all_files and ext not in FILE_TYPES:
                continue
            key = "file:" + str(path).lower()
            try:
                info = physical(path).stat()
            except FileNotFoundError:
                db.execute("DELETE FROM entries WHERE key=?", (key,))
                continue
            if S_ISREG(info.st_mode):
                try:
                    modified = datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()
                except (ValueError, OverflowError, OSError):
                    db.execute("DELETE FROM entries WHERE key=?", (key,))
                    logging.getLogger(__name__).warning("跳过修改时间无效的文件 %s", path)
                    continue
                entry = Entry(key,path.name,"文件",BROWSE_TYPES.get(ext, "其他"),ext,str(path),"",str(path),"整理收件箱",
                              info.st_size,modified)
                db.execute("DELETE FROM entries WHERE key=?", (key,))
                self.insert(db,[entry.values()])

    def maintain_search(self, stop):
        while not stop.is_set():
            try:
                pending = self._apply_next_file_job()
                migrating = self.migrate_search_batch()
            except (OSError,sqlite3.Error):
                stop.wait(5)
            else:
                stop.wait(0.01 if pending or migrating else 5)

    def resolve_apps(self, shortcuts, potential_apps, types, overrides, standard_links, *, watched=None, require_registration=False):
        shortcuts = {key:value for key,value in shortcuts.items() if os.path.isfile(value[0])}
        for key,path in standard_links.items():
            shortcuts.setdefault(key,(path,"开始菜单或桌面",""))
        inventory = windows_apps(
            [path for path, _, _ in shortcuts.values() if format_extension(path) == "lnk"], self.home
        )
        if watched is not None:
            if require_registration and inventory.get("appsError"):
                raise RuntimeError("Windows 应用列表暂时无法读取，请稍后重试。")
            for row in (*inventory.get("links",()), *inventory.get("apps",())):
                for field in ("target","shellTarget","AppID"):
                    path = os.path.expandvars(row.get(field) or "")
                    if local_path(path):
                        watched.add(path.lower())
        details = {row["path"].lower(): row for row in inventory.get("links", [])}
        entries, targets = {}, {}
        aliases = {}
        missing = []
        registered = {row["AppID"]:row for row in inventory.get("apps", []) if row.get("AppID")}
        menu_names = {}
        for row in registered.values():
            if row.get("Name") and row.get("shellTarget"):
                action = (row["shellTarget"].casefold(), (row.get("arguments") or "").strip())
                menu_names.setdefault(action, set()).add(row["Name"])

        def add(entry, identity, arguments=""):
            dedup = (identity.lower(), arguments.strip())
            if dedup in targets:
                key = targets[dedup]
                if entry.kind == "应用" and entry.name.casefold() != entries[key].name.casefold():
                    aliases.setdefault(key, set()).add(entry.name)
                return
            targets[dedup] = entry.key
            entries[entry.key] = entry

        desktop_roots={ntpath.normcase(str(path)):i for i,path in enumerate(desktop_directories(self.home))}
        for path, area, modified in sorted(shortcuts.values(), key=lambda item: (
            desktop_roots.get(ntpath.normcase(ntpath.dirname(item[0])),len(desktop_roots)), item[0].casefold()
        )):
            detail = details.get(path.lower(), {})
            name, extension = ntpath.splitext(ntpath.basename(path))
            if path.lower() in standard_links:
                name = detail.get("displayName") or name
            shortcut_type = extension.lower().lstrip(".")
            target = os.path.expandvars(detail.get("target") or "")
            arguments = detail.get("arguments") or ""
            # Shell folder labels can follow the helper's UI language. Start uses the registered display name.
            if detail.get("displayName") and path.lower() in standard_links:
                labels = menu_names.get((target.casefold(), arguments.strip()), set())
                if record := registered.get(detail.get("appId")):
                    labels = {record["Name"]} if record.get("Name") else labels
                if len(labels) == 1:
                    name = next(iter(labels))
            icon_file = (detail.get("icon") or "").rpartition(",")[0]
            if shortcut_type == "url":
                target, icon_file = read_internet_shortcut(path)
                if target.partition(":")[0].casefold() not in GAME_SCHEMES:
                    continue
            elif not target and (reg := registered.get(detail.get("appId"))):
                if shell_namespace_target(reg) or ("!" in reg["AppID"] and not local_path(reg["AppID"])):
                    target = VIRTUAL_PREFIX + reg["AppID"]
            elif shortcut_type == "appref-ms":
                target = path
            if ntpath.basename(target).lower() == "explorer.exe":
                if app := re.search(r"""shell:AppsFolder\\([^\s"']+)""", arguments, re.I):
                    target = VIRTUAL_PREFIX + app.group(1)
            if not target or HIDDEN_APP.search(name) or HIDDEN_APP.search(ntpath.basename(target)):
                continue
            if local_path(target) and not os.path.isfile(target):
                if (shortcut_type == "lnk" and path.lower() in standard_links and not arguments
                        and format_extension(target) == "exe" and name in menu_names.get((target.casefold(), ""), ())):
                    missing.append((path, name, target))
                continue
            if target.startswith("\\\\"):
                continue
            actual_type = format_extension(target) if local_path(target) else ""
            if actual_type in types:
                category = types[actual_type]
                add(Entry("shortcut:" + path.lower(), name, "文件", category, actual_type, path, target,
                          target, area, None, modified), target + "|shortcut", arguments)
                continue
            script_link = path.lower() in standard_links and actual_type in {"cmd", "bat"}
            console_link = path.lower() in standard_links and actual_type == "msc"
            if local_path(target) and not (script_link or console_link) and actual_type not in EXECUTABLES | LINK_EXTENSIONS:
                continue
            if local_path(target) and path.lower() not in standard_links and app_support_path(target):
                continue
            classification = app_group(name, target, arguments)
            if shortcut_type == "url" and classification == "浏览器":
                classification = OTHER_APP
            key = "shortcut:" + path.lower()
            icon_file = os.path.expandvars(icon_file).strip('"')
            preview = icon_file if local_path(icon_file) and os.path.isfile(icon_file) else ""
            if detail.get("packageIconId"):
                preview = VIRTUAL_PREFIX + detail["packageIconId"]
            elif not preview and (local_path(target) or target.startswith(VIRTUAL_PREFIX)):
                preview = target
            add(Entry(key, name, "应用", overrides.get(key, classification), "", path, target,
                      preview, area, None, modified), target, arguments)

        for row in inventory.get("apps", []):
            name = (row.get("Name") or "").strip()
            app_id = row.get("AppID") or ""
            if not name or not app_id or HIDDEN_APP.search(name) or HIDDEN_APP.search(ntpath.basename(app_id)):
                continue
            arguments = row.get("arguments") or ""
            resolved = row.get("shellTarget") or ""
            if ("!" in app_id and not local_path(app_id)) or shell_namespace_target(row):
                target = VIRTUAL_PREFIX + app_id
                identity = target
            elif local_path(resolved) and format_extension(resolved) in EXECUTABLES | {"msc"} and os.path.isfile(resolved):
                if HIDDEN_APP.search(ntpath.basename(resolved)):
                    continue
                target = resolved if not arguments and format_extension(resolved) in EXECUTABLES else VIRTUAL_PREFIX + app_id
                identity = resolved
            elif local_path(app_id) and format_extension(app_id) in EXECUTABLES and os.path.isfile(app_id):
                target = app_id if not arguments else VIRTUAL_PREFIX + app_id
                identity = app_id
            else:
                continue
            key = "app:" + target.lower()
            group = overrides.get(key, app_group(name, target))
            add(Entry(key, name, "应用", group, "", target, "", target, "开始菜单", None, ""), identity, arguments)
        verified = find_moved_programs(self.catalog, missing,
            lambda candidates: windows_apps(candidates,self.home,verify_moved=True),
            lambda path: local_path(path) and not app_support_path(path) and program_subsystem(path)==WINDOWS_GUI_SUBSYSTEM)
        for path, name in verified:
            key = "app:" + path.lower()
            add(Entry(key, name, "应用", overrides.get(key, app_group(name, path)), "", path, "",
                      path, "本机程序", None, ""), path)
        for path, filename, classification, area, size, modified in potential_apps.values():
            if watched is not None:
                watched.add(path.lower())
            if not os.path.isfile(path):
                continue
            name = ntpath.splitext(filename)[0]
            key = "app:" + path.lower()
            add(Entry(key, name, "应用", overrides.get(key, classification), "", path, "", path,
                      area, size, modified), path)
        return [entry.values(aliases.get(entry.key, ())) for entry in entries.values()]

    def _previous_app_sources(self, meta):
        if "app_sources" in meta:
            return json.loads(meta["app_sources"])
        shortcuts, programs = {}, {}
        if meta.get("scope")!="apps":
            # One-time upgrade of existing indexes. The next full rebuild refreshes this inventory.
            with closing(self.catalog.connect()) as full:
                extensions = sorted(LINK_EXTENSIONS | EXECUTABLES)
                marks = ",".join("?" for _ in extensions)
                rows = full.execute(f"SELECT path,name,extension,area,size,modified FROM files WHERE extension IN ({marks})",extensions)
                for path,name,extension,area,size,modified in rows:
                    if area in SYSTEM_AREAS or excluded(path):
                        continue
                    if extension in LINK_EXTENSIONS:
                        shortcuts[path.lower()] = (path,area,modified)
                    elif app := portable_program(path,name,area,size,modified):
                        programs[path.lower()] = app
        return shortcuts,programs

    def sync_shortcuts(self, source=None, *, force=False):
        with self._shortcut_lock:
            return self._sync_shortcuts(source, force)

    def _sync_shortcuts(self, source, force):
        with closing(self.connect()) as db, db:
            meta = dict(db.execute("SELECT key,value FROM library_meta"))
            if meta.get("schema")!=SCHEMA_VERSION:
                return False
            now = monotonic()
            records = None
            digest = meta.get("app_inventory_digest","")
            if source is not None and now >= self._inventory_due:
                self._inventory_due = now + 3
                try:
                    digest, records = source.application_files(digest)
                except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired):
                    # Keep the last successful inventory when the Everything instance is offline.
                    pass
            standard_links, signature = menu_snapshot(self.home)
            previous_targets = json.loads(meta.get("app_targets","[]"))
            target_changed = target_signature(previous_targets)!=meta.get("app_target_signature")
            menu_changed = meta.get("menu_signature")!=signature
            # Windows can change an application registration without changing a physical shortcut.
            stamp = package_registration_stamp()
            registrations_due = force or stamp != meta.get("app_package_stamp") or (source is not None and now >= self._registration_due)
            if records is None and not (menu_changed or target_changed or registrations_due):
                return False
            db.execute("BEGIN IMMEDIATE")
            meta = dict(db.execute("SELECT key,value FROM library_meta"))
            if meta.get("schema")!=SCHEMA_VERSION:
                return False
            shortcuts,programs = self._previous_app_sources(meta)
            if records is not None:
                shortcuts, programs = {}, {}
                for path,name,extension,area,size,modified in records:
                    if area in SYSTEM_AREAS or excluded(path):
                        continue
                    if extension in LINK_EXTENSIONS:
                        shortcuts[path.lower()] = (path,area,modified)
                    elif extension in EXECUTABLES:
                        if app := portable_program(path,name,area,size,modified):
                            programs[path.lower()] = app
            types = {} if meta.get("scope")=="apps" or meta.get("index_mode")=="native" else openable_types()
            overrides = dict(db.execute("SELECT key,category FROM category_overrides"))
            watched = set()
            apps = self.resolve_apps(shortcuts,programs,types,overrides,standard_links,watched=watched,require_registration=True)
            previous = {row[1]:row for row in db.execute(
                "SELECT rowid,* FROM entries WHERE kind='应用' OR key GLOB 'shortcut:*'")}
            new = {row[0]:row for row in apps}
            changed = {key for key in previous.keys() | new.keys()
                       if key not in new or key not in previous or previous[key][1:]!=new[key]}
            indexed = self._search_ready(db)
            if not indexed:
                self._discard_legacy_triggers(db)
            for key in changed:
                old = previous.get(key)
                if old:
                    if indexed:
                        db.execute("INSERT INTO search_trigrams(search_trigrams,rowid,searchable) VALUES ('delete',?,?)",
                                   (old[0],old[-1]))
                    db.execute("DELETE FROM entries WHERE key=?",(key,))
                if key in new:
                    cursor = db.execute("INSERT INTO entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",new[key])
                    if indexed:
                        db.execute("INSERT INTO search_trigrams(rowid,searchable) VALUES (?,?)",(cursor.lastrowid,new[key][-1]))
            if records is not None or "app_sources" not in meta:
                db.execute("INSERT OR REPLACE INTO library_meta VALUES ('app_sources',?)",(json.dumps([shortcuts,programs],ensure_ascii=False),))
            db.executemany("INSERT OR REPLACE INTO library_meta VALUES (?,?)",(
                ("menu_signature",signature),("app_inventory_digest",digest),("app_targets",json.dumps(sorted(watched))),
                ("app_target_signature",target_signature(watched)),("app_package_stamp",stamp)))
            self._registration_due = monotonic() + 180
            # Icon resource and shortcut arguments can change while the search row stays identical.
            return bool(changed) or menu_changed or target_changed

    def page(self, filters, page, limit):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            if filters.work_titles is None and filters.search_terms():
                home = getattr(self,"home",None) or Path(db.execute("PRAGMA database_list").fetchone()[2]).parent
                filters = filters.with_project_matches(home)
            clause, values = filters.where()
            if not db.execute("SELECT 1 FROM library_meta WHERE key='schema' AND value=?", (SCHEMA_VERSION,)).fetchone():
                return 0, 0, ()
            terms = filters.search_terms()
            indexed = tuple(term for term in terms if len(term)>=3 and "\0" not in term)
            order, order_values = filters.sorting()
            if (page == 0 and filters.relevance and not filters.kind and terms and not indexed
                    and any(len(term) == 2 or not term.isascii() for term in terms)):
                # Short terms cannot use the trigram index. Reuse matching row IDs for the count and ranking.
                rows = db.execute(
                    f"WITH matched AS MATERIALIZED (SELECT rowid FROM entries{clause}) "
                    f"SELECT {COLUMNS},(SELECT count(*) FROM matched) FROM matched "
                    f"JOIN entries ON entries.rowid=matched.rowid ORDER BY {order} LIMIT ?",
                    (*values, *order_values, limit),
                ).fetchall()
                return rows[0][-1] if rows else 0, 0, tuple(Entry(*row[:-1]) for row in rows)
            if indexed and self._search_ready(db):
                # Quoting keeps file names and quotes literal in the FTS expression.
                phrase = " AND ".join('"' + term.replace('"','""') + '"' for term in indexed)
                candidates = "SELECT rowid FROM search_trigrams WHERE search_trigrams MATCH ?"
                values.append(phrase)
                windows_app=WINDOWS_APP_QUERIES.get(filters.query_text())
                if windows_app:
                    candidates += " UNION SELECT rowid FROM entries WHERE key=?"
                    values.append(windows_app)
                if filters.work_titles:
                    candidates += " UNION SELECT rowid FROM entries WHERE key IN (SELECT value FROM json_each(?))"
                    values.append(filters.title_keys())
                clause += " AND rowid IN ("+candidates+")"
            count = db.execute("SELECT count(*) FROM entries" + clause, values).fetchone()[0]
            page = min(page, max(0, (count - 1) // limit))
            entries = db.execute(
                f"SELECT {COLUMNS} FROM entries{clause} ORDER BY {order} LIMIT ? OFFSET ?",
                (*values, *order_values, limit, page * limit),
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
                order, order_values = base.sorting()
                rows = db.execute(
                    f"SELECT {COLUMNS} FROM entries{query} ORDER BY {order} LIMIT ?",
                    (*params, *order_values, per_group),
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
                order, order_values = filters.sorting()
                for name, kind, category, extension, path, target, area, size, modified in db.execute(
                    f"SELECT name,kind,category,extension,path,target,area,size,modified FROM entries{clause} ORDER BY {order}",
                    (*values, *order_values)
                ):
                    writer.writerow(map(csv_text, (name, kind, category, extension, path, target, area,
                                                    size, local_date(modified) if modified else "")))
            os.replace(temp_path, destination)
        finally:
            if temp_path:
                temp_path.unlink(missing_ok=True)
