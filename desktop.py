import base64
import ctypes
import hmac
import json
import math
import ntpath
import os
import secrets
import shutil
import sqlite3
import struct
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, replace
from datetime import date, datetime, time, timezone
from functools import cached_property, lru_cache
from pathlib import Path

from cleanup import Cleanup, file_disk_usage, identity as file_identity, locked_directories, metadata_handle, rename_object
from mutation_policy import name_allowed, require_path
from search_recycle import SearchRecycle
from organizer import Organizer
from organizer_rules import project_roots
from cleanup_volumes import BROWSER_SETTINGS, browser_program, recycle_usage
from assets import AssetIndex
import native_index
from catalog import APP, PORTABLE_INSTANCE, Everything, EverythingExportError, EverythingUnavailable, drive_roots, local_date, read_source_options, save_source_options, size_text
from library import (
    APP_GROUPS, BROWSE_GROUPS, EXECUTABLES, FILE_GROUPS, FILE_TYPES, ORDER_BY, SCHEMA_VERSION, VIRTUAL_PREFIX,
    LibraryFilter, desktop_directories, format_extension, local_path, openable_types, search_input, shell_folder, windows_apps,
)
from thumbnails import FILE_RECALL_OR_OFFLINE, thumbnail
from media_preview import RASTER,audio_sample,can_read,media_duration,media_kind,render_media,video_frame
from project_playback import ProjectPlayback, identity
from preferences import THEMES, Preferences
from projects import DOCUMENTS, ENGINEERING, MODELS, Projects
from window_chrome import WindowChrome
from virtual_api import VirtualAPI
from virtual_index import VirtualIndex


PAGE_SIZE = 60
PREVIEW_BATCH = 10
SCREEN = APP / "interface"
WINDOW_TITLE = "IndexDesk · Everything"


def project_openable_types(extensions):
    source_types = extensions & (DOCUMENTS | ENGINEERING | MODELS)
    return source_types.union(openable_types(extensions - source_types))


@lru_cache(maxsize=192)
def preview_for(path, kind, modified):
    # Include the indexed modification time in the cache key.
    if not path:
        return None
    media = media_kind(path) if kind == "文件" else ""
    if media:
        return media_artwork(path, 320, modified)
    image = thumbnail(path, kind, 240, only_thumbnail=True) if kind == "文件" else None
    cover = bool(image)
    if image is None:
        image = thumbnail(path, kind, 104)
    return png_artwork(image,cover)


def png_artwork(image, cover=True):
    if not image:
        return None
    width, height = struct.unpack_from(">II", image, 16)
    return {"src":"data:image/png;base64,"+base64.b64encode(image).decode("ascii"),
            "cover":cover,"small":max(width,height)<112}


@lru_cache(maxsize=64)
def media_artwork(path, edge, modified):
    extension = format_extension(path)
    group = media_kind(path)
    if extension=="svg" and can_read(path):
        with open(path,"rb") as stream:
            svg = stream.read(768 * 1024 + 1)
        if len(svg)<=768 * 1024 and b"<svg" in svg[:4096]:
            return {"src":"data:image/svg+xml;base64,"+base64.b64encode(svg).decode("ascii"),
                    "cover":True,"small":True}
    if group == "音频":
        return png_artwork(render_media(path,edge))
    if group == "视频":
        return png_artwork(render_media(path,edge) or thumbnail(path,"文件",min(edge,256),only_thumbnail=True))
    if extension in RASTER:
        if edge <= 320:
            image = thumbnail(path,"文件",min(edge,256),only_thumbnail=True)
            if image:
                return png_artwork(image)
        image = project_image_bytes(path,edge,modified) or render_media(path,edge)
        if not image and edge > 320:
            image = thumbnail(path,"文件",256,only_thumbnail=True)
        return png_artwork(image)
    return png_artwork(thumbnail(path,"文件",min(edge,256),only_thumbnail=True))


@lru_cache(maxsize=40)
def project_image_bytes(path, edge, modified):
    attributes = ctypes.windll.kernel32.GetFileAttributesW(path)
    if attributes == -1 or attributes & FILE_RECALL_OR_OFFLINE or os.path.getsize(path) > 16 * 1024 * 1024:
        return None

    # The shell thumbnail handler can miss files in application data folders.
    import clr
    clr.AddReference("System.Drawing")
    from System.Drawing import Bitmap, Graphics, Image
    from System.Drawing.Imaging import ImageFormat
    from System.IO import MemoryStream
    try:
        source = Image.FromFile(path)
    except Exception:
        return None
    try:
        if source.Width * source.Height > 40_000_000:
            return None
        scale = min(1, edge / max(source.Width, source.Height))
        bitmap = Bitmap(max(1, round(source.Width * scale)), max(1, round(source.Height * scale)))
        stream = MemoryStream()
        try:
            graphics = Graphics.FromImage(bitmap)
            try:
                graphics.DrawImage(source, 0, 0, bitmap.Width, bitmap.Height)
            finally:
                graphics.Dispose()
            bitmap.Save(stream, ImageFormat.Png)
            return bytes(stream.ToArray())
        finally:
            stream.Dispose()
            bitmap.Dispose()
    finally:
        source.Dispose()


def preview_paths(item):
    if item.kind == "应用" and local_path(item.path) and format_extension(item.path) in {"lnk", "url"}:
        if item.preview and item.preview.startswith(VIRTUAL_PREFIX):
            # The shell can return a valid-looking blank page for an obsolete shortcut icon.
            return item.preview, item.path
        # Let Windows resolve the shortcut's complete icon reference, including its index.
        if item.preview and item.preview != item.path:
            return item.path, item.preview
        return (item.path,)
    return (item.preview,) if item.preview else ()


SYSTEM_PAGES = {
    "storage": ("Windows 存储设置", "系统临时文件|更新缓存|存储感知", "ms-settings:storagesense"),
    "home": ("Windows 设置", "系统设置|设置|settings|shezhi", "ms-settings:"),
    "bluetooth": ("蓝牙和设备", "蓝牙|bluetooth|lanya", "ms-settings:bluetooth"),
    "sound": ("声音设置", "声音|音量|扬声器|volume|sound|yinliang", "ms-settings:sound"),
    "display": ("显示设置", "显示|分辨率|屏幕|display|resolution|xianshi", "ms-settings:display"),
    "network": ("网络和 Internet", "网络|网络设置|wifi|以太网|network|wangluo", "ms-settings:network-status"),
    "apps": ("已安装的应用", "已安装应用|应用和功能|卸载程序|installed apps", "ms-settings:appsfeatures"),
    "accounts": ("账户信息", "我的账户|用户账户|账户|accounts", "ms-settings:yourinfo"),
    "startup": ("启动应用", "开机启动|启动项|startup|qidongxiang", "ms-settings:startupapps"),
    "power": ("电源和睡眠", "电源|睡眠设置|power|sleep|dianyuan", "ms-settings:powersleep"),
    "updates": ("Windows 更新", "系统更新|检查更新|windows update|gengxin", "ms-settings:windowsupdate"),
}


SYSTEM_LOCATIONS = {
    "recycle": ("回收站", "回收站|还原文件", "shell:RecycleBinFolder"),
    "computer": ("此电脑", "资源管理器|文件管理器|我的电脑|explorer", "shell:MyComputerFolder"),
    "desktop": ("桌面文件夹", "桌面|desktop|zhuomian", "shell:Desktop"),
    "downloads": ("下载文件夹", "下载|downloads|xiazai", "shell:Downloads"),
    "documents": ("文档文件夹", "我的文档|documents|wodewendang", "shell:Personal"),
}


class Desktop(VirtualAPI):
    @cached_property
    def _virtual(self):
        return VirtualIndex(self._catalog.data)

    def __init__(self, catalog, library, source):
        self._catalog, self._library, self._source = catalog, library, source
        self._picked_index_tool = None
        self._everything_connected = False
        self._source_revision = 0
        self._window = None
        self._tray = None
        self.start_hotkeys = None
        self._previews = ThreadPoolExecutor(max_workers=5, thread_name_prefix="previews")
        self._lock = threading.Lock()
        self._job = {"status": "idle", "message": "", "id": 0}
        self._roots_pending = False
        self._preferences = Preferences(catalog.data)
        self._appearance = self._preferences.read()["theme"]
        self._chrome = WindowChrome()
        self._projects = Projects(catalog)
        self._playback = ProjectPlayback()
        self._projects.initialize()
        self._organizer = Organizer(catalog.data, source, self._projects, self._organizer_keep)
        self._cleanup = Cleanup(catalog.data, os.environ["LOCALAPPDATA"], self._cleanup_protection, catalog)
        self._cleanup_copy_jobs = {}
        self._assets = AssetIndex(library,self._projects)
        self._asset_job = {"state":"idle","done":0,"total":0,"revision":0,"message":""}
        self._project_status = {"state":"idle","revision":0,"message":""}
        self._queued_project_scan = None
        self._disk_search_secret = secrets.token_bytes(32)

    def summary(self, check_connection=False):
        meta, groups, formats = self._library.snapshot()
        mode = meta.get("index_mode", "everything" if meta.get("catalog_time") else "none")
        ready = meta.get("schema") == SCHEMA_VERSION and meta.get("scope") != "apps"
        if ready and meta.get("catalog_time"):
            ready = (bool(meta.get("all_files")) and
                     meta["catalog_time"] == self._catalog.metadata().get("time"))
            if ready and (self._catalog.data / "native-roots.json").is_file():
                saved = native_index.root_options(self._catalog.data)
                if saved["preferNative"]:
                    ready = mode == "native" and saved["roots"] == json.loads(meta.get("native_selection", "[]"))
        if check_connection:
            with self._lock:
                source = self._source
                job_id = self._job["id"] if self._job["status"] != "running" else None
            connected = source.has_tool() and source.probe()
            with self._lock:
                if source is self._source and self._job["id"] == job_id:
                    self._everything_connected = connected
        for app in self._library.find(self._preferences.read().get("hidden_apps", [])).values():
            label = (app.kind, app.category)
            if app.kind == "应用" and groups.get(label):
                groups[label] -= 1
        with self._lock:
            source_info = self._source_info()
        return {
            "ready": ready,
            "appsReady": meta.get("schema") == SCHEMA_VERSION,
            "indexMode": mode,
            "counts": {"files": sum(n for (kind, _), n in groups.items() if kind == "文件"),
                       "apps": sum(n for (kind, _), n in groups.items() if kind == "应用"),
                       "projects": self._projects.count()},
            "nativeStats": json.loads(meta.get("native_stats", "{}")),
            **source_info,
            "groups": [{"kind": kind, "name": category, "count": groups.get((kind, category), 0)}
                       for kind, categories in (("文件", BROWSE_GROUPS), ("应用", APP_GROUPS))
                       for category in categories],
            "formats": formats,
            "roots": meta.get("roots", ""),
            "updated": local_date(meta["time"]) if meta.get("time") else "",
            "fullScanTime": meta.get("full_scan_time", "" if mode == "native" else meta.get("catalog_time", "")),
            "catalogTime": meta.get("catalog_time", ""),
        }

    def _source_info(self):
        return {"source": self._source.instance, "indexTool": str(self._source.es_path or ""),
                "sourceRevision": self._source_revision, "everythingConnected": self._everything_connected}

    def _filter(self, values):
        kind = values.get("kind", "")
        category = values.get("category", "")
        order = values.get("order", "最近修改")
        categories = tuple((*BROWSE_GROUPS, *APP_GROUPS, "应用"))
        relevance = values.get("launcherRank") is True or values.get("typeFirst") is True
        text = search_input(values.get("text", ""),400)
        preferred, desktops = (), ()
        if relevance and text.strip():
            prefs = self._preferences.read()
            preferred = tuple(dict.fromkeys(key for key in (*prefs["pinned"], *prefs["recent"])
                                            if key.startswith(("shortcut:","app:"))))
            desktops = tuple(desktop_directories(self._catalog.data))
        filters = LibraryFilter(kind if kind in {"文件", "应用"} else "",
                             category if category in BROWSE_GROUPS or category in APP_GROUPS else "",
                             str(values.get("extension", ""))[:20], text,
                             order if order in ORDER_BY else "最近修改",
                             self._boundary(values.get("dateFrom")), self._boundary(values.get("dateUntil")),
                             tuple(name for name in values.get("hidden", []) if name in categories)[:len(categories)],
                             str(values.get("folder", "")).replace("/", "\\")[:32767], self._keys(values.get("keys", [])),
                             file_type=values.get("fileType", ""),
                             desktop_prefixes=tuple(str(path).lower().rstrip("\\") + "\\"
                                                    for path in desktop_directories(self._catalog.data))
                             if values.get("desktopOnly") is True else (),
                             relevance=relevance, type_first=values.get("typeFirst") is True,
                             preferred_apps=preferred, launch_desktops=desktops, hidden_apps=tuple(self._preferences.read().get("hidden_apps",())))
        return filters.with_project_matches(self._catalog.data)

    @staticmethod
    def _boundary(value):
        if not value:
            return ""
        try:
            return datetime.combine(date.fromisoformat(value), time.min).astimezone(timezone.utc).isoformat()
        except (ValueError, TypeError):
            return ""

    @staticmethod
    def _keys(keys):
        return tuple(dict.fromkeys(key for key in keys[:600] if isinstance(key, str) and len(key) <= 2048))

    @staticmethod
    def _entry(item):
        entry = asdict(item)
        entry["sizeText"] = size_text(item.size) if item.size is not None else ""
        entry["dateText"] = local_date(item.modified) if item.modified else ""
        entry["locatable"] = local_path(item.path)
        entry["shortcut"] = item.key.startswith("shortcut:")
        entry["preview"] = bool(preview_paths(item))
        return entry

    def page(self, values, page):
        filters = self._filter(values)
        count, page, items = self._library.page(filters, max(0, int(page)), PAGE_SIZE)
        labels = {key: {"workTitle":title,"workProject":owner} for key,title,owner in filters.work_titles or ()}
        for key,owners in filters.project_files:
            labels.setdefault(key,{})["projectNames"] = owners
        return {"items": [{**self._entry(item),**labels.get(item.key,{})} for item in items],
                "count": count, "page": page, "pageSize": PAGE_SIZE}

    def related(self, values):
        if not self.summary()["ready"]:
            return []
        return [{"kind": kind, "name": category, "count": count,
                 "items": [self._entry(item) for item in items]}
                for kind, category, count, items in self._library.related(self._filter(values))]

    def subgroups(self, values):
        if not self.summary()["ready"]:
            return {"folders": [], "formats": []}
        return self._library.subgroups(self._filter(values))

    def activity(self, days=364, values=None):
        if not self.summary()["ready"]:
            return []
        return self._library.activity(self._filter(values or {}), min(371, max(1,int(days))))

    def chronology(self, values):
        if not self.summary()["ready"]:
            return {"days": [], "heat": []}
        filters = self._filter(values)
        return {"days":self._library.dated_groups(filters), "heat":self._library.activity(filters,364)}

    def breakdown(self, level, values):
        if level not in ("type","folder") or not self.summary()["ready"]:
            return []
        filters = self._filter(values)

        def pack(groups):
            return [{**item,"modified":local_date(item["modified"]) if item["modified"] else "",
                     "samples":[self._entry(entry) for entry in item["samples"]]}
                    for item in groups]

        groups = pack(self._library.breakdown(filters,level))
        if level == "type":
            image_group = next((item for item in groups if item["name"] == "图片"),None)
            if image_group:
                image_filters = replace(filters,kind="文件",category="图片")
                image_group["folders"] = pack(self._library.breakdown(image_filters,"folder",12))[:8]
            archives = next((item for item in groups if item["name"] == "压缩文件"),None)
            if archives:
                archive_filters = replace(filters,kind="文件",category="压缩文件",order="从大到小")
                archives["highlights"] = [self._entry(item) for item in self._library.take(archive_filters,3)]
        return groups

    def daily_entries(self, values, day, offset=0, limit=8, balanced=False):
        return [self._entry(item) for item in self._library.daily_entries(
            self._filter(values),str(day),max(0,int(offset)),max(1,min(60,int(limit))),bool(balanced),
        )]

    def insights(self):
        if not self.summary()["ready"]:
            return {"largest": [], "older": [], "duplicates": []}
        result = self._library.insights()
        return {"largest": [self._entry(item) for item in result["largest"]],
                "older": [self._entry(item) for item in result["older"]],
                "duplicates": [{**row, "items":[self._entry(item) for item in row["items"]]} for row in result["duplicates"]]}

    def dashboard(self, compact=False):
        empty = {"totals":[], "activity":[], "recent":[],"apps":[],"pins":[],"links":[],"recentApps":[],"pinOrder":[]}
        if not compact:
            empty.update(audio=None,insights={})
        if not self.summary()["appsReady"]:
            return empty
        recent=self._library.take(LibraryFilter(kind="文件"),3)
        prefs = self._preferences.read()
        keys = list(dict.fromkeys(prefs["pinned"] + prefs["recent"]))
        saved = self._library.find(keys)
        recent_apps = [saved[key] for key in prefs["recent"] if key in saved and saved[key].kind=="应用"]
        _, _, shortcuts = self._library.page(self._filter({"kind":"应用","desktopOnly":True}),0,120)
        def available(item):
            return all(not local_path(path) or os.path.exists(path) for path in (item.path,item.target) if path)
        def launchable(items):
            return [self._entry(item) for item in items if available(item) and item.key not in prefs.get("hidden_apps",[])]
        pins=[]
        for key in prefs["pinned"]:
            if key in prefs.get("hidden_apps",[]): continue
            if key in saved:
                pins.append({**self._entry(saved[key]),"available":available(saved[key])})
            else:
                path=key.partition(":")[2]
                pins.append({"key":key,"path":path,"name":ntpath.basename(path) or path,
                             "category":"当前不可用","available":False})
        result={"totals":self._library.grouped_totals(LibraryFilter()),"activity":self.activity(7,{"kind":"文件"}),
                "recent":[self._entry(item) for item in recent if item.modified],
                "recentApps":launchable(recent_apps),"apps":launchable(shortcuts),"pinOrder":prefs["pin_order"],
                "pins":pins,
                "links":self._launch_links(prefs["launch_links"])}
        if compact == "bento" or not compact:
            audio=self._library.take(LibraryFilter(kind="文件",category="音频"),1)
            result["audio"]=self._entry(audio[0]) if audio else None
            if not compact:
                result["insights"]=self.insights()
        return result

    def preferences(self):
        return self._preferences.read()

    def sync_shortcuts(self):
        changed = self._library.sync_shortcuts(self._source if self._everything_connected else None)
        if changed:
            preview_for.cache_clear()
        return changed

    def launcher_items(self):
        pins = self._preferences.read()["pinned"]
        entries = self._library.find(pins)
        count, _, shortcuts = self._library.page(self._filter({"desktopOnly": True}), 0, 120)
        return {
            "pinned": [self._entry(entries[key]) for key in pins if key in entries],
            "desktop": [self._entry(entry) for entry in shortcuts], "desktopCount": count,
        }

    def save_preferences(self, value):
        if isinstance(value,dict):
            value = {key:entry for key,entry in value.items() if key!="launch_links"}
            if isinstance(value.get("pinned"),list):
                keys = self._keys(value["pinned"][:48])
                entries = self._library.find(keys)
                existing=set(self._preferences.read()["pinned"])
                value["pinned"] = [key for key in keys if key in entries or key in existing]
        result=self._preferences.save(value)
        if isinstance(value,dict) and "tray_reminders" in value:
            self._sync_tray()
        if result["win_key_launcher"] and self.start_hotkeys:
            self.start_hotkeys()
        return result

    def _launch_links(self,links):
        projects = {row["id"]:row for row in self._projects.list()} if any(link["kind"]=="project" for link in links) else {}
        usable = openable_types({format_extension(link["target"]) for link in links if link["kind"]=="path" and not link["folder"]})
        result = []
        for link in links:
            target,kind = link["target"],link["kind"]
            if kind=="project":
                project = projects.get(target)
                name = project["title"] if project else link["name"]
                path = project["anchor"] if project else ""
                group,available,action = "项目",project is not None,"open"
            else:
                project = None
                path,name = target,link["name"]
                available = local_path(path) and os.path.exists(path)
                group = "文件夹" if link["folder"] else FILE_TYPES.get(format_extension(path),"文件")
                action = "open" if link["folder"] or format_extension(path) in usable else "locate"
            result.append({"name":name,"category":group,"path":path,"link":kind,"target":target,
                           "project":project,"available":available,"action":action,
                           "access":self._disk_access(path) if available and kind=="path" else None})
        return result

    def pin_link(self,kind,target,enabled,access=None):
        if kind not in ("project","path") or not isinstance(target,str) or not 0<len(target)<=4096 or not isinstance(enabled,bool):
            raise ValueError("无效的固定项。")
        details = None
        if enabled:
            if kind=="path":
                target = self._disk_path(target,access)
                details = {"name":ntpath.basename(target) or target,"folder":os.path.isdir(target)}
            else:
                project = next((row for row in self._projects.list() if row["id"]==target),None)
                if not project:
                    raise ValueError("该项目已不存在。")
                details = {"name":project["title"],"folder":False}
        return self._launch_links(self._preferences.set_link(kind,target,details)["launch_links"])

    def pin_result_file(self,target,enabled,access=None):
        path=self._project_assignment_path(target,access)
        if not isinstance(enabled,bool) or not local_path(path) or len(path)>4096 or not os.path.isfile(path):
            raise ValueError("该文件当前不可用。")
        prefs=self._preferences.set_file_pin(path,access is None,enabled)
        return {"pinned":prefs["pinned"],"pinOrder":prefs["pin_order"],"links":self._launch_links(prefs["launch_links"])}

    def open_pinned_path(self,target):
        key = self._preferences.link_key("path",str(target))
        link = next((entry for entry in self._preferences.read()["launch_links"]
                     if entry["kind"]=="path" and self._preferences.link_key("path",entry["target"])==key),None)
        if link is None:
            raise ValueError("固定项已移动或当前不可用。")
        chosen, = self._launch_links([link])
        if not chosen["available"]:
            raise ValueError("固定项已移动或当前不可用。")
        self.disk_file_action(chosen["action"],chosen["path"],self._disk_access(chosen["path"]))

    def set_chrome(self, theme):
        if theme in THEMES:
            self._appearance = theme
            self._style_window()

    def window_action(self, action):
        if action == "minimize":
            self._window.minimize()
        elif action == "maximize":
            if self._chrome.zoomed():
                self._window.restore()
            else:
                self._window.maximize()
        elif action == "close":
            self._window.destroy()
        return self._chrome.zoomed()

    def window_gesture(self, direction):
        if not self._window or not self._window.native:
            return
        from System import Action
        self._window.native.BeginInvoke(Action(lambda: self._chrome.gesture(direction)))

    def previews(self, keys):
        batch = keys[:PREVIEW_BATCH]
        items = self._library.find([key for key in batch if isinstance(key,str)])

        def load(item):
            for path in preview_paths(item):
                try:
                    image = preview_for(path, item.kind, item.modified)
                except (OSError, ValueError):
                    continue
                if image:
                    return item.key, image
            return item.key, None

        def load_disk(request):
            path = request.get("path")
            if not isinstance(path,str):
                return "", None
            try:
                path = self._disk_path(path,request.get("access"))
                if media_kind(path) and can_read(path) and os.path.isfile(path):
                    return "disk:"+path, media_artwork(path,320,os.stat(path).st_mtime_ns)
            except (OSError,ValueError):
                pass
            return "disk:"+path, None

        results = dict(self._previews.map(load,items.values()))
        results.update(self._previews.map(load_disk,(item for item in batch if isinstance(item,dict))))
        return results

    def _item(self, key):
        item = self._library.find([str(key)]).get(str(key))
        if item is None:
            raise ValueError("此项目已从文件库移除。")
        return item

    def _cleanup_protection(self):
        paths = {}
        with closing(self._projects.connect()) as db:
            for path, title in db.execute("""SELECT anchor,title FROM project UNION
                    SELECT m.path,p.title FROM member m JOIN project p ON p.id=m.project_id"""):
                if path:
                    paths.setdefault(Path(path), set()).add(title)
        prefs = self._preferences.read()
        for link in prefs["launch_links"]:
            if link["kind"] == "path":
                paths.setdefault(Path(link["target"]), set()).add("已固定")
        for entry in self._library.find(prefs["pinned"]).values():
            for path in (entry.path, entry.target):
                if path and local_path(path):
                    paths.setdefault(Path(path), set()).add("已固定")
        return {path:sorted(names) for path,names in paths.items()}

    @staticmethod
    def _cleanup_sources(rows):
        totals={}
        for row in rows:
            if row.get("scope") not in ("system","software") or not row.get("owner"):
                continue
            key=row["scope"],row["owner"]
            if key not in totals:
                totals[key]={"scope":key[0],"owner":key[1],"eligibleCount":0,"eligibleBytes":0,
                             "reviewCount":0,"reviewBytes":0,"unknownReviewCount":0,"protectedCount":0}
            group=totals[key]
            if row["kind"]=="cache" and row.get("id") and isinstance(row.get("allocated"),int):
                group["eligibleCount"]+=1
                group["eligibleBytes"]+=row["allocated"]
            elif row["kind"]=="review":
                group["reviewCount"]+=1
                if row.get("allocated") is None:
                    group["unknownReviewCount"]+=1
                else:
                    group["reviewBytes"]+=row["allocated"]
            else:
                group["protectedCount"]+=1
        return sorted(totals.values(),key=lambda g:(g["scope"],-g["eligibleBytes"],-g["reviewBytes"],g["owner"]))

    def cleanup_scan(self):
        with self._cleanup.lock:
            return self._cleanup_report()

    def _cleanup_report(self):
        rows = self._cleanup.scan()
        ctx = self._cleanup.context()
        known = {Path(r["path"]) for r in rows}
        group_roots = {Path(r["path"]) for r in rows if r.get("group")}
        def reported(path):
            return path in known or any(parent in group_roots for parent in path.parents)
        drives=[root[:2].upper() for root in drive_roots()]
        counts,stamp,reports=self._catalog.cleanup_inventory(drives)
        rules=self._cleanup.sources()
        for path in reports:
            if reported(path):
                continue
            rule=rules.match(path)
            if rule and rule["action"]=="review" and path.is_file():
                rows.append(self._cleanup.describe(path,ctx))
                known.add(path)
        if self.summary()["ready"]:
            hints = self._library.insights()
            examples = [*hints["largest"], *hints["older"]]
            for group in hints["duplicates"]:
                examples.extend(group["items"])
            with closing(self._catalog.connect()) as db:
                ranked = [Path(row[0]) for row in db.execute("SELECT path FROM files ORDER BY size DESC LIMIT 30")]
            for path in [*ranked, *(Path(item.path) for item in examples)]:
                if not reported(path) and path.is_file() and not self._cleanup.is_vault_path(path):
                    row = self._cleanup.describe(path,ctx)
                    if row["kind"] != "cache":
                        rows.append(row)
                    known.add(path)
        kept = [{"path":str(p),"name":p.name} for p in sorted(ctx[1])]
        bins,issues=recycle_usage(drives)
        for row in [*rows,*kept]:
            row["access"] = self._disk_access(row["path"])
        sources=self._cleanup_sources(rows)
        indexed_apps=[]
        try:
            with closing(self._library.connect()) as db:
                db.execute("BEGIN")
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='entries'").fetchone():
                    indexed_apps=db.execute("SELECT DISTINCT name,COALESCE(NULLIF(target,''),path) FROM entries WHERE kind='应用' AND name IS NOT NULL").fetchall()
                else:
                    rules.coverage.inventory_issues.append("应用索引尚未建立，仅核对 Windows 安装记录。")
        except sqlite3.Error as exc:
            rules.coverage.inventory_issues.append("无法读取索引里的应用名称 · "+str(exc))
        for row in rows:
            if row.get("scope")=="software" and row["owner"].endswith(" 崩溃报告"):
                owner=row["owner"]
                rules.coverage.location("software",owner,Path(row["path"]).parent,
                    "按全盘索引核对已登记程序的 Crashpad 转储",owner.removesuffix(" 崩溃报告")).checked()
        packages=[]
        if self._cleanup.local==Path(os.environ["LOCALAPPDATA"]):
            try:
                menu=windows_apps([],self._cleanup.data)
                packages=menu.get("apps") or []
                if menu.get("appsError"):rules.coverage.inventory_issues.append("无法核对开始菜单的软件包 · "+menu["appsError"])
            except (ValueError,OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
                rules.coverage.inventory_issues.append("无法核对开始菜单的软件包 · "+str(exc))
        audit=rules.coverage.report(rows,rules.volumes.registered,indexed_apps,packages)
        for key,(name,_,url) in BROWSER_SETTINGS.items():
            if browser_program(key):
                for source in sources:
                    if source["scope"]=="software" and source["owner"] in (name+" 网页缓存",name+" 脚本编译缓存"):
                        source["manager"]={"key":key,"name":name,"url":url}
        return {"rows":rows, "held":[*self._cleanup.held(),*self._search_journal().rows()], "kept":kept,
                "sources":sources,
                "coverage":{"audit":audit,"drives":drives,"indexedDrives":list(counts),"indexedCount":sum(counts.values()),
                            "indexedAt":local_date(stamp) if stamp else "", "recycle":bins,
                            "issues":list(dict.fromkeys([*self._cleanup.scan_issues,*issues]))}}

    def cleanup_inspect(self,path,access):
        selected = Path(self._disk_path(path,access))
        row=dict(self._cleanup.describe(selected,self._cleanup.context()),access=access)
        if not row.get("group"):
            row.update(file_disk_usage(selected))
        return row

    def cleanup_open_browser(self,key):
        program=browser_program(key)
        if not program:
            raise ValueError("找不到该浏览器。")
        subprocess.Popen([program])

    def cleanup_entry(self,key):
        path = self._item(key).path
        return self.cleanup_inspect(path,self._disk_access(path))

    def cleanup_keep(self,path,access,enabled):
        if not isinstance(enabled,bool):
            raise ValueError("无效操作")
        if enabled:
            path = self._disk_path(path,access)
        elif not isinstance(access,str) or not hmac.compare_digest(self._disk_access(path),access):
            raise ValueError("无效路径")
        self._cleanup.keep(path,enabled)

    def cleanup_copies(self,path,access,ticket):
        selected = Path(self._disk_path(path,access))
        cancel = threading.Event()
        with self._lock:
            if self._cleanup_copy_jobs:
                raise ValueError("已有副本核验在运行")
            self._cleanup_copy_jobs[ticket] = cancel
        try:
            result = self._cleanup.copies(selected,cancel)
            result["matches"] = [{"path":p,"access":self._disk_access(p)} for p in result["matches"]]
            return result
        except InterruptedError:
            return {"matches":[],"skipped":0,"cancelled":True}
        finally:
            with self._lock:
                del self._cleanup_copy_jobs[ticket]

    def cleanup_stop_copies(self,ticket):
        with self._lock:
            if ticket in self._cleanup_copy_jobs:
                self._cleanup_copy_jobs[ticket].set()

    def _cleanup_locations(self,results):
        if not results:
            return results
        rows={r["id"]:r for r in self._cleanup.held({r["id"] for r in results})}
        for result in results:
            row=rows.get(result["id"],{})
            for key in ("heldCount","heldBytes","unknownCount","unknownBytes"):
                if key in row:
                    result[key]=row[key]
        return results

    def cleanup_apply(self,ids,action):
        if not isinstance(ids,list) or not all(isinstance(k,str) and len(k)==32 for k in ids):
            raise ValueError("无效清单")
        if action=="move":
            return self._cleanup_locations(self._cleanup.move(ids))
        if action=="clean":
            # Only finalize entries that this invocation staged. Older quarantine entries stay separate.
            with self._cleanup.lock:
                moved=self._cleanup.move(ids)
                staged=[r["id"] for r in moved if r["ok"]]
                finished=self._cleanup.finish(staged,"recycle") if staged else []
                for row in finished:
                    if not row["ok"]:
                        row["reason"]=("已核验留在隔离区。" if row.get("heldCount") else "位置待查，已保留记录。")+row["reason"]
                return [*finished,*self._cleanup_locations([r for r in moved if not r["ok"]])]
        if action=="export":
            folder=self.organizer_choose_folder()
            if not folder:
                return self._cleanup_locations([{"id":key,"ok":False,"reason":"已取消选择目录"} for key in ids])
            return self._cleanup.finish(ids,action,folder)
        return self._cleanup.finish(ids,action)

    def storage_volumes(self):
        volumes = []
        for root in drive_roots():
            try:
                usage = shutil.disk_usage(root)
            except OSError:
                continue
            if usage.total:
                volumes.append({"drive": root[:2], "total": usage.total, "free": usage.free,
                                "used": usage.total - usage.free})
        return volumes

    def browse_locations(self):
        prefs=self._preferences.read()
        folders=[("pinned",link["name"],link["target"]) for link in prefs["launch_links"]
                 if link["kind"]=="path" and link.get("folder")]
        order={ntpath.normcase(key[5:]):index for index,key in enumerate(prefs["pin_order"]) if key.startswith("path:")}
        folders.sort(key=lambda folder:order.get(ntpath.normcase(folder[2]),len(prefs["pin_order"])))
        known=(("downloads","下载文件夹","{374DE290-123F-4565-9164-39C4925E467B}","Downloads"),
               ("desktop","桌面文件夹","Desktop","Desktop"),("documents","文档文件夹","Personal","Documents"))
        for key,name,value,default in known:
            path=str(shell_folder(value, Path.home()/default))
            folders.append((key,name,path))
        folders.extend(("drive",volume["drive"]+" 盘",volume["drive"]+"\\") for volume in self.storage_volumes())
        locations={}
        for key,name,path in folders:
            identity=ntpath.normcase(ntpath.normpath(path))
            if identity in locations:
                entry=locations[identity]
                entry["aliases"].append(key)
                if key=="drive" or entry["id"]=="pinned":
                    entry["id"]=key
                continue
            if local_path(path) and Path(path).is_dir():
                locations[identity]={"id":key,"aliases":[key],"name":name,"path":path,"access":self._disk_access(path)}
        return list(locations.values())

    def storage_groups(self):
        return self._catalog.storage_groups()

    def storage_extensions(self, drive="", revision=""):
        mounted = [volume["drive"] for volume in self.storage_volumes()]
        return self._catalog.storage_extensions(str(drive),str(revision),mounted)

    def storage_files(self, drive="", category="", cursor=None, revision="", extension=None):
        mounted = [volume["drive"] for volume in self.storage_volumes()]
        result = self._catalog.storage_files(str(drive),str(category),cursor,str(revision),mounted,extension)
        for item in result["items"]:
            item["access"] = self._disk_access(item["path"])
        return result

    def system_pages(self):
        rows = [{"id": key, "name": name, "aliases": aliases.split("|"), "group": group}
                for entries, group in ((SYSTEM_PAGES, "系统设置"), (SYSTEM_LOCATIONS, "常用位置"))
                for key, (name, aliases, _) in entries.items()]
        rows.append({"id":"cleanup","name":"空间清理","group":"文件管理","aliases":["磁盘清理","缓存","隔离区","cleanup"]})
        rows.append({"id": "session", "name": "电源与会话选项…", "group": "系统操作",
                     "aliases": ["电源菜单", "关机", "重启", "注销", "shutdown", "restart"]})
        return rows

    def open_system_page(self, key):
        if key in SYSTEM_PAGES:
            os.startfile(SYSTEM_PAGES[key][2])
        elif key in SYSTEM_LOCATIONS:
            explorer = Path(os.environ["WINDIR"]) / "explorer.exe"
            subprocess.Popen([str(explorer), SYSTEM_LOCATIONS[key][2]])
        elif key == "session":
            powershell = Path(os.environ["WINDIR"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            # Show the Windows-owned chooser. Only the user can confirm a session action there.
            subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-STA", "-Command",
                            "$ErrorActionPreference='Stop'; (New-Object -ComObject Shell.Application).ShutdownWindows()"],
                           check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            raise ValueError("没有这个系统入口")

    def open_item(self, key):
        item = self._item(key)
        if item.path.startswith(VIRTUAL_PREFIX):
            subprocess.Popen(["explorer.exe", item.path])
        else:
            if item.kind == "应用" and local_path(item.path) and format_extension(item.path) in EXECUTABLES:
                os.startfile(item.path, cwd=str(Path(item.path).parent))
            else:
                os.startfile(item.path)
            self._cleanup.observed(item.path)
        if item.kind == "应用":
            try:
                self._preferences.launched(item.key)
            except OSError:
                pass

    def locate(self, key):
        item = self._item(key)
        if not local_path(item.path):
            raise ValueError("此应用由 Windows 管理，没有可以定位的文件路径。")
        subprocess.Popen(["explorer.exe", "/select,", item.path])

    def copy_path(self, key):
        return self._clipboard(self._item(key).path)

    def copy_items(self, keys):
        keys = self._keys(keys)
        entries = self._library.find(keys)
        paths = "\r\n".join(entries[key].path for key in keys if key in entries)
        if not paths:
            return ""
        return self._clipboard(paths)

    def _clipboard(self, path):
        form = getattr(self._window, "native", None)
        if form is None:
            raise OSError("原生剪贴板不可用")

        def copy():
            from System.Windows.Forms import Clipboard
            Clipboard.SetText(path)

        from System import Action
        form.Invoke(Action(copy))
        return path

    def assign(self, key, category):
        with self._lock:
            if self._job["status"] == "running":
                raise RuntimeError("文件库正在刷新，完成后可调整分类。")
            self._library.set_category(self._item(key), category)

    def export(self, values):
        import webview
        chosen = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename="文件库.csv",
                                                 file_types=("CSV (*.csv)",))
        if not chosen:
            return False
        destination = Path(chosen if isinstance(chosen, str) else chosen[0])
        self._library.export(destination, self._filter(values))
        return True

    def disk_search(self, text, offset=0, limit=PAGE_SIZE, exact_path=False, directory=None, access=None):
        offset = max(0,int(offset))
        limit = max(1,min(PAGE_SIZE,int(limit)))
        search = (self._catalog.native_search if self._catalog.metadata().get("index_mode") == "native"
                  and (directory is not None or not self._everything_connected)
                  else self._source.search)
        if directory is not None:
            parent=self._disk_path(directory,access)
            if not Path(parent).is_dir():
                raise ValueError("目录已移动或当前不可用。")
            rows,more=search(str(text)[:240],offset,limit,parent=parent)
        elif exact_path is True:
            rows, more = search(str(text),offset,1,exact_path=True)
        else:
            rows, more = search(str(text)[:240],offset,limit)
        items = self._disk_results(rows)
        return {"items":items,"nextOffset":offset+limit if more else None}

    def _disk_results(self, rows):
        items = [row for row in rows if local_path(row["path"])]
        usable = openable_types({format_extension(item["path"]) for item in items if not item["folder"]})
        for item in items:
            path = item["path"]
            extension = format_extension(path)
            item["category"] = "文件夹" if item["folder"] else FILE_TYPES.get(extension,"文件")
            item["openable"] = item["folder"] or extension in usable
            item["access"] = self._disk_access(path)
            if not item["folder"] and (access:=self._file_mutation_token(path)):
                item["mutationAccess"]=access
        return items

    def _disk_access(self, path):
        return hmac.digest(self._disk_search_secret,path.encode("utf8"),"sha256").hex()

    def _mutation_access(self, path, signature):
        value=json.dumps([path,signature],ensure_ascii=True).encode("ascii")
        return hmac.digest(self._disk_search_secret,b"mutation\0"+value,"sha256").hex()

    def _file_mutation_token(self,path):
        file=Path(path)
        try:
            require_path(file)
            with metadata_handle(file) as handle:
                return self._mutation_access(path,file_identity(handle)[0])
        except (OSError,ValueError):
            return None

    def _disk_path(self, path, access):
        selected = str(path)
        if not local_path(selected) or not isinstance(access,str) or not access.isascii() or not hmac.compare_digest(
            self._disk_access(selected),access
        ) or not os.path.exists(selected):
            raise ValueError("该路径已失效，请重新搜索。")
        return selected

    def disk_file_action(self, action, path, access):
        selected = self._disk_path(path,access)
        if action == "locate":
            subprocess.Popen(["explorer.exe","/select,",selected])
        elif action == "copy":
            self._clipboard(selected)
        elif action == "open":
            extension = format_extension(selected)
            if not (os.path.isdir(selected) or openable_types({extension})):
                raise ValueError("可以定位该文件，再选择打开方式。")
            os.startfile(selected)
            self._cleanup.observed(selected)
        else:
            raise ValueError("未知的文件操作。")

    def bento_project_action(self,pid,action,value=""):
        return self._projects.display_action(pid,action,value)

    def bento_hidden_apps(self):
        keys=self._preferences.read().get("hidden_apps",[])
        items=self._library.find(keys)
        return [{"id":key,"title":items[key].name if key in items else ntpath.basename(key.partition(":")[2]) or key}
                for key in keys]

    def bento_archived_projects(self):
        return self._projects.archived()

    def bento_library_mutation_access(self,key):
        item=self._item(key)
        if item.kind=="文件" and (access:=self._file_mutation_token(item.path)):
            return access
        raise ValueError("文件受保护或当前无法核实身份")

    def _guard_search_path(self,path):
        require_path(path)
        if project_roots(self._projects,path.parents) or self._projects.owners_for_files([str(path)]):
            raise ValueError("已关联工程的文件受保护")

    def _search_journal(self):
        return SearchRecycle(self._cleanup,self._guard_search_path)

    def bento_restore_search(self,key):
        return self._search_journal().restore(key)

    def bento_shell_action(self,action,source,key,access=None,value="",mutation_access=None):
        if source=="project":
            with closing(self._projects.connect()) as db:
                row=db.execute("SELECT anchor FROM project WHERE id=?",(key,)).fetchone()
            if not row: raise ValueError("项目已移除")
            path=row[0]
        elif source=="disk":
            path=self._disk_path(key,access)
        elif source=="pinnedPath":
            if not any(row["kind"]=="path" and row["target"]==key for row in self._preferences.read()["launch_links"]):
                raise ValueError("固定项已变更")
            path=key
        elif source=="library":
            item=self._item(key)
            path=item.path
        else: raise ValueError("无效的项目来源")
        if action in {"native","readonlyMenu"}:
            import windows_shell
            command=windows_shell.readonly_menu()
            if command not in {"locate","copy"}:
                return
            action=command
        if action=="locate" and local_path(path):
            subprocess.Popen(["explorer.exe","/select,",path])
            return True
        if action=="copy": return self._clipboard(path)
        if action=="elevate" and source=="library" and item.kind=="应用" and local_path(path) and Path(path).suffix.lower() in (".exe",".lnk"):
            return os.startfile(path,"runas")
        if action not in {"rename","recycle"}:
            raise ValueError("未知的文件操作")
        if (source!="disk" and (source!="library" or item.kind!="文件")) or not isinstance(mutation_access,str) or not mutation_access.isascii():
            raise ValueError("请重新搜索文件以核验身份")
        old=Path(path)
        require_path(old)
        if action=="rename":
            if not isinstance(value,str) or not name_allowed(value):
                raise ValueError("请输入有效的文件名称")
            new=old.with_name(value)
            require_path(new)
        else:
            new=None
        with self._cleanup.lock, locked_directories(old.parent):
            with metadata_handle(old,exclusive=True) as handle:
                self._guard_search_path(old)
                signature,amount=file_identity(handle)
                if not hmac.compare_digest(self._mutation_access(path,signature),mutation_access):
                    raise ValueError("文件自搜索后已被替换或修改")
                if action=="rename":
                    require_path(new)
                    if str(old)==str(new):
                        return str(old)
                    rename_object(handle,new)
                else:
                    journal=self._search_journal()
                    journal_key,staged=journal.stage(old,handle,signature,amount)
            if action=="recycle":
                journal.submit(journal_key,old,staged,signature)
        self._library.sync_file_paths([old,new] if action=="rename" else [old], bento=True)
        self._preferences.file_changed(str(old), str(new) if action=="rename" else None)
        return str(new) if action=="rename" else True

    def _organizer_keep(self, days):
        from time import time as now
        prefs=self._preferences.read()
        keep={Path(link["target"]) for link in prefs["launch_links"] if link["kind"]=="path"}
        keep.update(Path(k[5:]) for k in prefs["pinned"] if k.startswith("file:"))
        with self._cleanup.db() as db:
            keep.update(Path(r[0]) for r in db.execute("SELECT path FROM keep UNION SELECT path FROM history WHERE last>=?",(now()-days*86400,)))
        return keep

    def _organizer_index(self,result):
        try:
            self._library.sync_file_paths(self._organizer.affected_paths(result["id"]))
        except (OSError,sqlite3.Error) as error:
            result["issues"].append({"path":"文件库索引","detail":"文件操作已记录，请更新索引："+str(error)})
        return result

    def organizer_scan(self, duplicates=False):
        return self._organizer.scan(duplicates is True)

    def organizer_workspace(self, source="desktop", days=0, grouping="project"):
        with self._organizer.lock:
            snap = self._organizer.scan(source_name=source, days=days, grouping=grouping)
            reserved = set()
            groups = [{**group, "items":self._organizer.detail(group["id"], reserved)} for group in snap["proposals"]]
            return {**snap, "proposals":groups}

    def organizer_targets(self, selection):
        with self._organizer.lock:
            reserved = set()
            return {row["id"]: row["target"] for group, ids in selection.items()
                    for row in self._organizer.detail(group, reserved, set(ids))}

    def organizer_history(self):
        return self._organizer.history()

    def organizer_execute(self, selection, recycle_groups=()):
        return self._organizer_index(self._organizer.apply_selection(selection, recycle_groups))

    def organizer_open_destination(self, group=None, batch=None):
        with self._organizer.lock:
            if batch:
                record = next((r for r in self._organizer.history() if r["id"] == batch), None)
                if not record or group not in record["destinations"]:
                    raise ValueError("此归档位置已失效")
                value = group
            else:
                value = self._organizer.proposals[group]["dest"] if group else self._organizer.config()["archive"]
            folder = Path(value)
            from organizer_fs import safe_directory
            safe_directory(folder)
            require_path(folder, file=False)
            if not folder.is_dir():
                raise ValueError("首次整理时会创建此文件夹")
            os.startfile(folder)

    def organizer_detail(self, group):
        return self._organizer.detail(group)

    def organizer_apply(self, group, selection):
        return self._organizer_index(self._organizer.apply(group, selection))

    def organizer_undo(self, batch):
        return self._organizer_index(self._organizer.undo(batch))

    def organizer_dismiss(self, group=None):
        self._organizer.dismiss(group)

    def organizer_config(self, values=None):
        return self._organizer.editable_config() if values is None else self._organizer.configure(values)

    def organizer_choose_folder(self):
        import webview
        found = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return found[0] if found else None

    def organizer_thumbnail(self, group, item):
        from organizer_win32 import locked_directories as reserve_directories
        with self._organizer.lock:
            path = self._organizer.thumbnail_path(group, item)
            if not path or format_extension(str(path)) not in RASTER:
                return None
            with reserve_directories(path.parent), metadata_handle(path, reserve_name=True, add_member=1):
                if self._organizer.thumbnail_path(group, item) == path:
                    return png_artwork(project_image_bytes(str(path), 400, path.stat().st_mtime_ns))
        return None

    def project_status(self):
        with self._lock:
            return {**self._project_status,"readingFrames":self._asset_job["state"]=="running"}

    def scan_projects(self, force=False, after_refresh=False):
        with self._lock:
            if self._project_status["state"] == "running":
                if force or after_refresh:
                    self._queued_project_scan = bool(force or self._queued_project_scan)
                return dict(self._project_status)
            self._project_status.update(state="running",message="")
            result = dict(self._project_status)
        threading.Thread(target=self._scan_projects,args=(bool(force),),daemon=True).start()
        return result

    def _scan_projects(self, force):
        def media_progress(examined,new_results,action="正在核对素材内的项目信息"):
            with self._lock:
                if new_results:self._project_status["revision"]+=1
                self._project_status["message"]=f"{action} · 已检查 {examined:,} 个文件" if examined else action+"…"
        while True:
            try:
                updated = self._projects.scan(force,media_progress,
                    lambda n,changed:media_progress(n,changed,"正在比对散图与项目原图"),
                    lambda n,changed:media_progress(n,changed,"正在比对视频与项目原片"))
                updated = self._assets.refresh_project_links() or updated
                state, message = "done", ""
            except Exception as error:
                updated = False
                state, message = "error", str(error)
            with self._lock:
                if updated:
                    self._project_status["revision"] += 1
                if self._queued_project_scan is None:
                    self._project_status.update(state=state,message=message)
                    break
                force, self._queued_project_scan = self._queued_project_scan, None
        self.scan_assets()

    def asset_status(self):
        with self._lock:
            job = dict(self._asset_job)
        return {**job,**self._assets.counts()}

    def scan_assets(self):
        with self._lock:
            if self._asset_job["state"] == "running":
                return
            self._asset_job.update(state="running",done=0,total=0,message="")
        threading.Thread(target=self._scan_assets,daemon=True).start()

    def _scan_assets(self):
        def progress(done,total):
            with self._lock:
                self._asset_job.update(done=done,total=total)
                self._asset_job["revision"] += 1
        try:
            count = self._assets.scan(progress)
            changed = self._assets.refresh_project_links()
        except Exception as error:
            with self._lock:
                self._asset_job.update(state="error",message=str(error))
        else:
            with self._lock:
                if changed:
                    self._project_status["revision"] += 1
                    self._asset_job["revision"] += 1
                self._asset_job.update(state="done",exhausted=count==0)

    def asset_search(self, text, offset=0, limit=PAGE_SIZE, browse=False):
        entries,next_offset = self._assets.search(str(text)[:240],max(0,int(offset)),max(1,min(PAGE_SIZE,int(limit))),browse is True)
        projects = self._projects.owners_for_files((item.path for item,_,_ in entries),include_ocr=True)
        results = []
        for item,seconds,line in entries:
            owners = projects.get(os.path.normcase(item.path),[])
            results.append({**self._entry(item),"snippet":line,"seconds":seconds,
                            "projects":owners,"project":owners[0] if owners else None})
        return {"items":results,"nextOffset":next_offset}

    def asset_preview(self,key,seconds):
        item = self._item(key)
        seconds = float(seconds)
        if not self._assets.matching_frame(item,seconds):
            return None
        artwork = png_artwork(video_frame(item.path,seconds)) if seconds>=0 else media_artwork(
            item.path,1400,os.stat(item.path).st_mtime_ns
        )
        return artwork["src"] if artwork else None

    def search_projects(self, text, all_matches=False):
        return self._projects.search(search_input(text,240), all_matches is True)

    def list_projects(self):
        return self._projects.list()

    def remember_project(self, project_id, key=""):
        self._projects.remember_project(project_id,key)

    def last_project_visit(self):
        return self._projects.last_visit()

    def recent_project_visits(self):
        return self._projects.recent_visits()

    def pending_project_review(self):
        return self._projects.pending_review()

    def project_review_queue(self, deferred=False, after=0, project_id="", key="", scope="all"):
        return self._projects.review_queue(deferred,after,project_id,key,scope)

    def defer_project_copies(self, project_id, digest, keys):
        token=self._projects.defer_copies(project_id,digest,keys)
        with self._lock:
            self._project_status["revision"]+=1
        return token

    def review_project_file(self, project_id, key, decision, copy_digest=None):
        token = self._projects.review(project_id,key,decision,copy_digest)
        with self._lock:
            self._project_status["revision"] += 1
        return token

    def undo_project_review(self, token):
        self._projects.undo_review(token)
        with self._lock:
            self._project_status["revision"] += 1

    def project_details(self, project_id):
        members = self._projects.detail(project_id)
        types = project_openable_types({format_extension(item["path"]) for item in members
                                        if item["present"] and item["role"] != "root"})
        for item in members:
            item["openable"] = bool(item["present"] and item["role"] != "root"
                                    and item["decision"] != "excluded" and format_extension(item["path"]) in types)
        return members

    def project_decision(self, project_id, key, decision):
        self._projects.decide(project_id,key,decision)
        with self._lock:
            self._project_status["revision"] += 1

    def _project_assignment_path(self,key,access):
        if access is None:
            item = self._item(key)
            if item.kind != "文件":
                raise ValueError("请选择要归入项目的文件。")
            return item.path
        return self._disk_path(key,access)

    def project_create_and_attach(self,title,directory,key,access=None):
        path=self._project_assignment_path(key,access)
        pid=self._projects.create_and_attach(title,directory,path)
        with self._lock:
            self._project_status["revision"]+=1
        self.scan_projects(after_refresh=True)
        return pid

    def pick_project_directory(self,key,access=None):
        import webview
        path=self._project_assignment_path(key,access)
        selected=self._window.create_file_dialog(webview.FileDialog.FOLDER,directory=str(Path(path).parent),allow_multiple=False)
        return selected[0] if selected else ""

    def project_attach(self, project_id, key, access=None):
        attached = self._projects.attach(project_id,self._project_assignment_path(key,access))
        if attached:
            with self._lock:
                self._project_status["revision"] += 1
        return attached

    def project_detach(self, project_id, key):
        if self._projects.detach(project_id,key):
            with self._lock:
                self._project_status["revision"] += 1

    def locate_project_file(self, project_id, key):
        path = self._projects.file(project_id,key)
        subprocess.Popen(["explorer.exe", "/select,", path])

    def project_file_location(self, project_id, key):
        path = Path(self._projects.file(project_id,key))
        if not local_path(str(path)):
            raise ValueError("此位置请使用资源管理器查看。")
        directory = str(path.parent)
        info = path.stat()
        member, = self._disk_results([{"path":str(path), "name":path.name, "folder":False,
                                       "sizeText":size_text(info.st_size)}])
        return {"path":directory, "name":path.parent.name or directory, "access":self._disk_access(directory),
                "member":member}

    def open_project_root(self,project_id):
        os.startfile(self._projects.directory(project_id))

    def open_project_source(self, project_id, key):
        path = self._projects.file(project_id,key)
        if not project_openable_types({format_extension(path)}):
            raise ValueError("请在文件所在目录打开此格式。")
        os.startfile(path)
        self._cleanup.observed(path)

    def project_image(self, project_id, key, large=False):
        path = self._projects.file(project_id,key)
        if not media_kind(path):
            return None
        image = media_artwork(path,1040 if large else 320,os.stat(path).st_mtime_ns)
        return image["src"] if image else None

    def compare_project_pictures(self,project_id,key):
        return self._projects.compare_pictures(project_id,key)

    def file_playback(self,key):
        item=self._item(key)
        if item.kind != "文件" or item.category != "音频":
            raise ValueError("请选择文件库中的音频。")
        return self._playback.open(item.path)

    def project_playback(self, project_id, key):
        return self._playback.open(self._projects.file(project_id,key))

    def release_project_playback(self, token):
        self._playback.release(token)

    def project_media_sample(self, token, seconds=None):
        entry = self._playback.entry(token)
        if not entry:
            raise ValueError("预览已关闭。")
        path, signature, _ = entry
        if not can_read(path) or identity(os.stat(path)) != signature:
            raise ValueError("文件已变化，请重新打开预览。")
        if seconds is None:
            return media_duration(path)
        seconds = float(seconds)
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("请选择有效的预览时间。")
        if media_kind(path) == "视频":
            frame = png_artwork(video_frame(path,seconds,1040))
            return frame["src"] if frame else None
        sample = audio_sample(path,seconds)
        return "data:audio/wav;base64,"+base64.b64encode(sample).decode("ascii") if sample else None

    def project_cover(self, project_id, key):
        path = self._projects.file(project_id,key)
        if format_extension(path) in {"jpg","jpeg","png","webp"}:
            modified = os.stat(path).st_mtime_ns
            image = preview_for(path,"文件",modified)
            return image["src"] if image and image["cover"] and not image["small"] else None
        return None

    def job(self):
        with self._lock:
            return dict(self._job)

    def index_settings(self):
        meta = self._catalog.metadata()
        defaults = native_index.default_roots(self._catalog.data)
        discovered = {Path(row["path"]) for row in defaults if row.get("manual") is False}
        roots = native_index.root_options(self._catalog.data)["roots"]
        # Older saved rows have no provenance. Keep a newly discovered path
        # removable when it may have been added by the user before git init.
        for row in roots:
            if Path(row["path"]) in discovered:
                row.setdefault("manual", True)
        return {"roots": roots, "drives": drive_roots(), "defaultRoots": [row["path"] for row in defaults],
                "mode": meta.get("index_mode", "everything" if meta.get("time") else "none"),
                "stats": json.loads(meta.get("native_stats", "{}"))}

    def pick_index_root(self):
        import webview
        folders = self._window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=False)
        return (folders if isinstance(folders, str) else folders[0]) if folders else None

    def save_index_roots(self, roots):
        with self._lock:
            native_index.save_roots(self._catalog.data, roots)
            if self._job["status"] == "running":
                self._roots_pending = True
                return dict(self._job)
        return self.refresh("")

    def pick_index_tool(self):
        import webview
        files = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False,
                                                file_types=("Everything 命令行工具 (*.exe)",))
        if not files:
            return None
        path = Path(files if isinstance(files, str) else files[0])
        if path.name.lower() != "es.exe" or not local_path(str(path)) or not path.is_file():
            raise ValueError("请选择本机的 es.exe 文件。")
        with self._lock:
            self._picked_index_tool = str(path)
        return str(path)

    def configure_index_source(self, instance, path, verify=False):
        # Null keeps a field; an empty string selects the default instance or automatic tool lookup.
        if path is not None and not isinstance(path, str):
            raise ValueError("请选择本机的 es.exe 文件。")
        with self._lock:
            source = self._source
            # An untouched connection verifies the running source, including CLI overrides.
            # For edits, merge the untouched field with its latest value on disk.
            stored = {} if instance is None and path is None else read_source_options(source.data)
            current_instance = stored.get("instance", source.instance)
            active_tool = str(source.es_path or "")
            current_tool = stored.get("es", active_tool)
            next_instance = current_instance if instance is None else instance
            next_tool = current_tool if path is None else path
            if (not verify and next_instance == current_instance == source.instance
                    and next_tool == current_tool == active_tool):
                return self._source_info()
            if self._job["status"] == "running":
                raise ValueError("正在读取索引，请在本次更新结束后保存。")
            if next_instance not in ("", PORTABLE_INSTANCE, current_instance, source.instance):
                raise ValueError("请选择可用的 Everything 实例。")
            if path and path not in (current_tool, active_tool):
                if path != self._picked_index_tool or not Path(path).is_file():
                    raise ValueError("所选工具已失效，请重新选择 es.exe。")
            candidate = Everything(source.data, next_instance, next_tool or None)
            if verify or next_tool:
                candidate.start()
            if instance is not None or path is not None:
                save_source_options(source.data, instance, path)
            self._source = self._organizer.source = candidate
            self._source_revision += 1
            self._everything_connected = bool(verify or next_tool)
            self._picked_index_tool = None
            return self._source_info()

    def refresh(self, instance, rebuild_only=False, automatic=False, explicit_connection=False):
        with self._lock:
            if self._job["status"] == "running":
                return dict(self._job)
            # Older UI clients can send the instance they saw before a settings save.
            source = self._source
            self._job = {"status": "running", "message": "正在读取本机目录…",
                         "id": self._job["id"] + 1, "automatic": bool(automatic),
                         "source": source.instance, "sourceRevision": self._source_revision}
            result = dict(self._job)
        threading.Thread(target=self._refresh, args=(source, bool(rebuild_only), bool(explicit_connection)), daemon=True).start()
        return result

    def _progress(self, message):
        with self._lock:
            self._job["message"] = message

    def _refresh(self, source, rebuild_only, explicit_connection=False):
        while True:
            try:
                with native_index.index_writer(self._catalog.data):
                    message = self._refresh_once(source, rebuild_only, explicit_connection)
                result = dict(status="done", appsReady=True, message=message)
            except Exception as error:
                result = dict(status="error", message=str(error))
            with self._lock:
                if not self._roots_pending:
                    self._job.update(result)
                    return
                self._roots_pending = False
                rebuild_only = explicit_connection = False

    def _refresh_once(self, source, rebuild_only, explicit_connection):
        meta = self._catalog.metadata()
        has_snapshot = bool(meta.get("time"))
        if not has_snapshot and not self.summary()["appsReady"]:
            self._library.rebuild(self._progress, apps_only=True)
            with self._lock:
                self._job["appsReady"] = True
        try:
            result = native_index.update_catalog(self._catalog, source, self._progress, rebuild_only, explicit_connection)
        except EverythingUnavailable:
            self._everything_connected = False
            raise
        except EverythingExportError:
            self._everything_connected = source.probe()
            raise
        self._everything_connected = result == "everything" or (source.has_tool() and source.probe())
        snapshot = self._library.snapshot()[0] if result == "cached" else {}
        rebuilt = (result != "cached" or rebuild_only or snapshot.get("catalog_time") != meta.get("time")
                   or not snapshot.get("all_files"))
        if rebuilt:
            self._library.rebuild(self._progress)
            self.scan_projects(after_refresh=True)
        else:
            self._library.sync_shortcuts(force=True)
        preview_for.cache_clear()
        media_artwork.cache_clear()
        project_image_bytes.cache_clear()
        return "文件库已更新" if rebuilt else "保留已有文件快照，本机应用已更新"

    def _style_window(self):
        form = self._window.native
        if form is not None:
            from System import Action

            def configure():
                self._chrome.attach(form)
                handle = ctypes.c_void_p(form.Handle.ToInt64())
                dark = ctypes.c_int(THEMES[self._appearance][0])
                no_border = ctypes.c_uint(0xfffffffe)
                dwm = ctypes.windll.dwmapi
                dwm.DwmSetWindowAttribute(handle,20,ctypes.byref(dark),ctypes.sizeof(dark))
                dwm.DwmSetWindowAttribute(handle,34,ctypes.byref(no_border),ctypes.sizeof(no_border))

            if form.InvokeRequired:
                form.Invoke(Action(configure))
            else:
                configure()

    def _close(self):
        if self.job()["status"] == "running":
            return self._window.create_confirmation_dialog("关闭文件库", "刷新仍在进行。是否关闭窗口？")
        return True

    def _sync_tray(self):
        form=self._window.native if self._window else None
        if form is None or form.IsDisposed:
            return
        from System import Action
        from tray import InboxTray

        def update():
            if self._preferences.read()["tray_reminders"]:
                if self._tray is None:
                    self._tray=InboxTray(form,SCREEN/"IndexDesk.ico",self._organizer.desktop_suggestions,self._preferences)
            elif self._tray is not None:
                self._tray.dispose()
                self._tray=None

        if form.InvokeRequired:
            form.Invoke(Action(update))
        else:
            update()

    def page_html(self, launcher=False, organizer=False):
        html = (SCREEN / "index.html").read_text(encoding="utf-8")
        css = (SCREEN / "theme.css").read_text(encoding="utf-8")
        script = "const initialLauncherRequest = " + json.dumps(launcher) + ";\n"
        script += "const initialOrganizerRequest = " + json.dumps(organizer) + ";\n"
        script += (SCREEN / "app.js").read_text(encoding="utf-8")
        modules = SCREEN / "themes"
        style_sources = {}
        for theme, (_, _, prototype) in THEMES.items():
            if prototype is None:
                continue
            style_sources[theme] = (modules / prototype).read_text(encoding="utf-8")
            css_file = modules / f"{theme}.css"
            if css_file.is_file():
                style_sources[theme] += "\n" + css_file.read_text(encoding="utf-8")
        script += "\nconst prototypeStyles = " + json.dumps(style_sources, ensure_ascii=False).replace("</", "<\\/") + ";\n"
        script += (SCREEN / "core.js").read_text(encoding="utf-8")
        script += "\n" + (SCREEN / "project-player.js").read_text(encoding="utf-8")
        script += "\n" + (SCREEN / "projects.js").read_text(encoding="utf-8")
        script += "\n" + (SCREEN / "cleanup.js").read_text(encoding="utf-8")
        script += "\n" + (SCREEN / "virtual-tree.js").read_text(encoding="utf-8")
        for theme in THEMES:
            module = modules / f"{theme}.js"
            if module.is_file():
                script += "\n" + module.read_text(encoding="utf-8")
        html = html.replace("INITIAL_THEME", self._appearance)
        html = html.replace("/* SCREEN_CSS */", css).replace("/* SCREEN_SCRIPT */", script)
        return html

    def run(self, start_hook=None, background=False, launcher=False, organizer=False):
        import webview
        html = self.page_html(launcher, organizer)
        webview.settings.update(ALLOW_FILE_URLS=False, SHOW_DEFAULT_MENUS=False,
                                OPEN_DEVTOOLS_IN_DEBUG=False)
        self._window = webview.create_window(WINDOW_TITLE, html=html,
                                             width=1120, height=700, min_size=(960, 600),
                                             background_color=THEMES[self._appearance][1], text_select=True,
                                             frameless=True, easy_drag=False,
                                             hidden=background, focus=not background)
        self._window.expose(*self._virtual_methods())
        self._window.expose(self.organizer_workspace,self.organizer_targets,self.organizer_execute,self.organizer_open_destination,self.organizer_history)
        self._window.expose(self.organizer_scan,self.organizer_detail,self.organizer_apply,self.organizer_undo,
                            self.organizer_dismiss,self.organizer_config,self.organizer_choose_folder,self.organizer_thumbnail)
        self._window.expose(self.cleanup_scan,self.cleanup_inspect,self.cleanup_entry,self.cleanup_keep,self.cleanup_copies,self.cleanup_stop_copies,self.cleanup_apply)
        self._window.expose(self.system_pages, self.open_system_page, self.storage_volumes, self.browse_locations,
                            self.storage_groups, self.storage_extensions, self.storage_files)
        self._window.expose(self.summary, self.page, self.previews, self.open_item, self.locate,
                            self.copy_path, self.assign, self.export, self.job, self.refresh,
                            self.preferences, self.save_preferences, self.sync_shortcuts, self.launcher_items, self.set_chrome, self.related,
                            self.subgroups, self.copy_items, self.activity, self.insights, self.dashboard,
                            self.chronology, self.daily_entries, self.breakdown, self.window_action, self.window_gesture,
                            self.pin_link, self.pin_result_file, self.open_pinned_path)
        self._window.expose(self.project_status, self.scan_projects, self.list_projects, self.project_details,
                            self.remember_project, self.last_project_visit, self.recent_project_visits, self.pending_project_review,
                            self.project_review_queue, self.review_project_file, self.undo_project_review, self.defer_project_copies,
                            self.project_decision, self.locate_project_file, self.project_file_location, self.project_cover,
                            self.project_image, self.compare_project_pictures, self.open_project_source, self.search_projects,
                            self.file_playback,self.project_playback,self.release_project_playback,self.project_media_sample,
                            self.project_attach,self.project_create_and_attach,self.pick_project_directory,
                            self.project_detach,self.open_project_root)
        self._window.expose(self.bento_shell_action,self.bento_project_action,self.bento_archived_projects,self.bento_hidden_apps)
        self._window.expose(self.bento_library_mutation_access,self.bento_restore_search)
        self._window.expose(self.disk_search,self.disk_file_action,self.pick_index_tool,self.configure_index_source)
        self._window.expose(self.index_settings, self.pick_index_root, self.save_index_roots)
        self._window.expose(self.asset_status,self.scan_assets,self.asset_search,self.asset_preview)
        if background:
            self._window.events.before_show += lambda: self._chrome.guard_activation(
                self._window.native,lambda:not self._window.focus)
        self._window.events.shown += self._style_window
        self._window.events.loaded += self._sync_tray
        self._window.events.closing += self._close
        stop_search = threading.Event()
        threading.Thread(target=self._library.maintain_search, args=(stop_search,),
                         name="file-index-maintenance", daemon=True).start()
        try:
            webview.start(start_hook, gui="edgechromium", private_mode=True, icon=str(SCREEN / "IndexDesk.ico"))
        finally:
            stop_search.set()
            self._playback.close()
            self._previews.shutdown(wait=False, cancel_futures=True)
