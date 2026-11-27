import base64
import ctypes
import json
import os
import struct
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, replace
from datetime import date, datetime, time, timezone
from functools import lru_cache
from pathlib import Path

from catalog import APP, PORTABLE_INSTANCE, Everything, local_date, size_text
from library import APP_GROUPS, FILE_GROUPS, ORDER_BY, SCHEMA_VERSION, VIRTUAL_PREFIX, LibraryFilter, local_path
from thumbnails import thumbnail
from preferences import THEMES, Preferences
from window_chrome import WindowChrome


PAGE_SIZE = 60
PREVIEW_BATCH = 10
SCREEN = APP / "interface"
WINDOW_TITLE = "IndexDesk · Everything"


@lru_cache(maxsize=192)
def preview_for(path, kind, modified):
    # Include the indexed modification time in the cache key.
    if not path:
        return None
    image = thumbnail(path, kind, 240, only_thumbnail=True) if kind == "文件" else None
    cover = bool(image)
    if image is None:
        image = thumbnail(path, kind, 104)
    if not image:
        return None
    width, height = struct.unpack_from(">II", image, 16)
    return {"src": "data:image/png;base64," + base64.b64encode(image).decode("ascii"),
            "cover": cover, "small": max(width, height) < 112}


class Desktop:
    def __init__(self, catalog, library, source):
        self._catalog, self._library, self._source = catalog, library, source
        self._window = None
        self._previews = ThreadPoolExecutor(max_workers=5, thread_name_prefix="previews")
        self._lock = threading.Lock()
        self._job = {"status": "idle", "message": "", "id": 0}
        self._preferences = Preferences(catalog.data)
        self._appearance = self._preferences.read()["theme"]
        self._chrome = WindowChrome()

    def summary(self):
        meta, groups, formats = self._library.snapshot()
        return {
            "ready": meta.get("schema") == SCHEMA_VERSION,
            "groups": [{"kind": kind, "name": category, "count": groups.get((kind, category), 0)}
                       for kind, categories in (("文件", FILE_GROUPS), ("应用", APP_GROUPS))
                       for category in categories],
            "formats": formats,
            "roots": meta.get("roots", ""),
            "updated": local_date(meta["time"]) if meta.get("time") else "",
            "source": self._source.instance,
        }

    def _filter(self, values):
        kind = values.get("kind", "")
        category = values.get("category", "")
        order = values.get("order", "最近修改")
        categories = tuple((*FILE_GROUPS, *APP_GROUPS, "应用"))
        return LibraryFilter(kind if kind in {"文件", "应用"} else "",
                             category if category in FILE_GROUPS or category in APP_GROUPS else "",
                             str(values.get("extension", ""))[:20], str(values.get("text", ""))[:400],
                             order if order in ORDER_BY else "最近修改",
                             self._boundary(values.get("dateFrom")), self._boundary(values.get("dateUntil")),
                             tuple(name for name in values.get("hidden", []) if name in categories)[:len(categories)],
                             str(values.get("folder", ""))[:2048], self._keys(values.get("keys", [])))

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
        entry["preview"] = bool(item.preview)
        return entry

    def page(self, values, page):
        count, page, items = self._library.page(self._filter(values), max(0, int(page)), PAGE_SIZE)
        return {"items": [self._entry(item) for item in items], "count": count, "page": page, "pageSize": PAGE_SIZE}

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
            self._filter(values),str(day),max(0,min(200_000,int(offset))),max(1,min(60,int(limit))),bool(balanced),
        )]

    def insights(self):
        if not self.summary()["ready"]:
            return {"largest": [], "older": [], "duplicates": []}
        result = self._library.insights()
        return {"largest": [self._entry(item) for item in result["largest"]],
                "older": [self._entry(item) for item in result["older"]],
                "duplicates": [{**row, "items":[self._entry(item) for item in row["items"]]} for row in result["duplicates"]]}

    def dashboard(self):
        empty = {"totals":[], "activity":[], "recent":[], "audio":None,"apps":[],"insights":{}}
        if not self.summary()["ready"]:
            return empty
        photos = self._library.take(LibraryFilter(kind="文件",category="图片"), 4)
        videos = self._library.take(LibraryFilter(kind="文件",category="视频"), 2)
        recent = sorted(photos+videos, key=lambda entry:entry.modified, reverse=True)
        if videos and photos:
            recent = [videos[0], *[item for item in recent if item.key != videos[0].key]]
        audio = self._library.take(LibraryFilter(kind="文件",category="音频"), 1)
        pins = self._preferences.read()["pinned"]
        saved = self._library.find(pins)
        pinned = [saved[key] for key in pins if key in saved and saved[key].kind == "应用"]
        apps = self._library.take(LibraryFilter(kind="应用",order="名称 A–Z"), 24)
        launcher = list(pinned)
        names = {item.name.casefold() for item in launcher}
        for item in apps:
            if len(launcher) >= 6:
                break
            if item.name.casefold() not in names:
                launcher.append(item)
                names.add(item.name.casefold())
        return {"totals":self._library.grouped_totals(LibraryFilter()),"activity":self.activity(7),
                "recent":[self._entry(item) for item in recent[:3]],
                "audio":self._entry(audio[0]) if audio else None,
                "apps":[self._entry(item) for item in launcher[:6]],
                "insights":self.insights()}

    def preferences(self):
        return self._preferences.read()

    def save_preferences(self, value):
        if isinstance(value, dict) and isinstance(value.get("pinned"),list):
            keys = self._keys(value["pinned"][:48])
            entries = self._library.find(keys)
            value = {**value, "pinned":[key for key in keys if key in entries and entries[key].kind == "应用"]}
        return self._preferences.save(value)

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
        items = self._library.find([str(key) for key in keys[:PREVIEW_BATCH]])

        def load(item):
            try:
                return item.key, preview_for(item.preview, item.kind, item.modified)
            except (OSError, ValueError):
                return item.key, None

        return dict(self._previews.map(load, items.values()))

    def _item(self, key):
        item = self._library.find([str(key)]).get(str(key))
        if item is None:
            raise ValueError("此项目已从文件库移除。")
        return item

    def open_item(self, key):
        item = self._item(key)
        if item.path.startswith(VIRTUAL_PREFIX):
            subprocess.Popen(["explorer.exe", item.path])
        else:
            os.startfile(item.path)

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
        if self._window and self._window.native:
            form = self._window.native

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

    def job(self):
        with self._lock:
            return dict(self._job)

    def refresh(self, instance, rebuild_only=False):
        instance = str(instance)
        with self._lock:
            if self._job["status"] == "running":
                return dict(self._job)
            self._job = {"status": "running", "message": "正在读取 Everything 索引…", "id": self._job["id"] + 1}
            result = dict(self._job)
        threading.Thread(target=self._refresh, args=(instance, bool(rebuild_only)), daemon=True).start()
        return result

    def _progress(self, message):
        with self._lock:
            self._job["message"] = message

    def _refresh(self, instance, rebuild_only):
        try:
            with closing(self._catalog.connect()) as db:
                has_snapshot = db.execute("SELECT 1 FROM meta WHERE key='time'").fetchone()
            if not rebuild_only or not has_snapshot:
                source = Everything(self._source.data, instance, self._source.es_path)
                self._catalog.refresh(source, self._progress)
                (source.data / "source.json").write_text(json.dumps({"instance": instance}), encoding="utf-8")
                self._source = source
            self._library.rebuild(self._progress)
            preview_for.cache_clear()
        except Exception as error:
            with self._lock:
                self._job.update(status="error", message=str(error))
        else:
            with self._lock:
                self._job.update(status="done", message="文件库已更新")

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

    def run(self, start_hook=None):
        import webview
        html = (SCREEN / "index.html").read_text(encoding="utf-8")
        css = (SCREEN / "theme.css").read_text(encoding="utf-8")
        script = (SCREEN / "app.js").read_text(encoding="utf-8")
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
        for theme in THEMES:
            module = modules / f"{theme}.js"
            if module.is_file():
                script += "\n" + module.read_text(encoding="utf-8")
        html = html.replace("INITIAL_THEME", self._appearance)
        html = html.replace("/* SCREEN_CSS */", css).replace("/* SCREEN_SCRIPT */", script)
        webview.settings.update(ALLOW_FILE_URLS=False, SHOW_DEFAULT_MENUS=False,
                                OPEN_DEVTOOLS_IN_DEBUG=False)
        self._window = webview.create_window(WINDOW_TITLE, html=html,
                                             width=1336, height=860, min_size=(840, 600),
                                             background_color=THEMES[self._appearance][1], text_select=True,
                                             frameless=True, easy_drag=False)
        self._window.expose(self.summary, self.page, self.previews, self.open_item, self.locate,
                            self.copy_path, self.assign, self.export, self.job, self.refresh,
                            self.preferences, self.save_preferences, self.set_chrome, self.related,
                            self.subgroups, self.copy_items, self.activity, self.insights, self.dashboard,
                            self.chronology, self.daily_entries, self.breakdown, self.window_action, self.window_gesture)
        self._window.events.shown += self._style_window
        self._window.events.closing += self._close
        try:
            webview.start(start_hook, gui="edgechromium", private_mode=True)
        finally:
            self._previews.shutdown(wait=False, cancel_futures=True)
