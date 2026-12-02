import json
import math
import ntpath
import os
import tempfile
import threading
from time import monotonic, time


THEMES = {
    "spotlight": (True, "#0a0a0a", "spotlight.prototype.css"),
    "timeline": (False, "#f6f4ef", "timeline.prototype.css"),
    "atlas": (True, "#0b0f17", "atlas.prototype.css"),
    "bento": (False, "#f4efe1", "bento.prototype.css"),
    "terminal": (True, "#0d0a05", "terminal.prototype.css"),
    "classic": (True, "#13131d", None),
}


class Preferences:
    def __init__(self, data):
        self.path = data / "preferences.json"
        self.lock = threading.Lock()
        self._notice_due = None

    def show_tray_notice(self, show):
        """Reserve, display and record one notice for this profile."""
        success = self.path.with_name("tray-last-notice")
        pending = self.path.with_name("tray-pending-notice")
        with self.lock:
            now = monotonic()
            if self._notice_due is None:
                delay = 0
                for stamp in (success, pending):
                    try:
                        last = float(stamp.read_text(encoding="ascii"))
                    except FileNotFoundError:
                        continue
                    if not math.isfinite(last):
                        raise ValueError("无效的托盘提示时间")
                    # A backwards clock jump waits at most one day in this session.
                    delay = max(delay, min(86400, 86400 - (time() - last)))
                self._notice_due = now + delay
            if now < self._notice_due:
                return

            # Reserve durably before calling WinForms. If the process dies between
            # the balloon and the rename, restart honours the ambiguous attempt.
            stage = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=self.path.parent,
                                                 delete=False) as stream:
                    stage = stream.name
                    stream.write(str(time()))
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(stage, pending)
            finally:
                if stage and os.path.exists(stage):
                    os.unlink(stage)
            try:
                show()
            except Exception:
                pending.unlink()
                raise
            self._notice_due = monotonic() + 86400
            os.replace(pending, success)

    def _read(self):
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            value = {}
        return self._validated(value, {"theme": "bento", "pinned": [], "recent": [], "launch_links": [], "pin_order": [],
                                       "win_key_launcher": False, "auto_refresh": True, "tray_reminders": False})

    @staticmethod
    def _validated(value, base):
        if not isinstance(value, dict):
            return base
        theme = value.get("theme")
        pins = value.get("pinned")
        if isinstance(theme, str) and theme in THEMES:
            base["theme"] = theme
        if isinstance(pins, list):
            base["pinned"] = list(dict.fromkeys(
                key for key in pins[:48] if isinstance(key, str) and 0 < len(key) <= 2048
                and key.startswith(("app:", "shortcut:", "file:"))
            ))
        for name,allowed,default in (("bento_layout",("grid","compact"),"grid"),("bento_motion",("system","reduced","full"),"system")):
            if value.get(name) in allowed:
                base[name]=value[name]
        if isinstance(value.get("bento_thumbs"),bool):
            base["bento_thumbs"]=value["bento_thumbs"]
        if isinstance(value.get("hidden_apps"),list):
            base["hidden_apps"]=list(dict.fromkeys(k for k in value["hidden_apps"] if isinstance(k,str)
                and k.startswith(("app:","shortcut:")) and len(k)<=2048))[:500]
        recent = value.get("recent")
        if isinstance(recent,list):
            base["recent"] = list(dict.fromkeys(
                key for key in recent[:24] if isinstance(key,str) and key.startswith(("app:", "shortcut:"))
                and len(key) <= 2048
            ))
        win_key = value.get("win_key_launcher")
        if isinstance(win_key,bool):
            base["win_key_launcher"] = win_key
        if isinstance(value.get("auto_refresh"), bool):
            base["auto_refresh"] = value["auto_refresh"]
        if isinstance(value.get("tray_reminders"), bool):
            base["tray_reminders"] = value["tray_reminders"]
        links = value.get("launch_links")
        if isinstance(links,list):
            base["launch_links"] = [
                {"kind":link["kind"],"target":link["target"],"name":link["name"],"folder":link.get("folder") is True}
                for link in links if isinstance(link,dict) and link.get("kind") in ("path","project")
                and isinstance(link.get("target"),str) and 0<len(link["target"])<=4096
                and isinstance(link.get("name"),str) and 0<len(link["name"])<=256
            ]
        order = value.get("pin_order",base.get("pin_order",[]))
        base["pin_order"] = Preferences.pin_order(base,order)
        return base

    @staticmethod
    def pin_order(prefs,order):
        members = list(prefs["pinned"])
        for link in prefs["launch_links"]:
            kind,target = Preferences.link_key(link["kind"],link["target"])
            members.append(kind+":"+(target.replace("\\","/") if kind=="path" else target))
        allowed = set(members)
        retained = dict.fromkeys(key for key in order if isinstance(key,str) and key in allowed) if isinstance(order,list) else {}
        return list(dict.fromkeys([*(key for key in members if key not in retained),*retained]))

    @staticmethod
    def link_key(kind,target):
        return kind,ntpath.normcase(target) if kind=="path" else target

    def set_link(self,kind,target,details=None):
        with self.lock:
            prefs = self._read()
            key = self.link_key(kind,target)
            links = [item for item in prefs["launch_links"] if self.link_key(item["kind"],item["target"])!=key]
            if details is not None:
                links.insert(0,{"kind":kind,"target":target,**details})
            prefs["launch_links"] = links
            prefs["pin_order"] = self.pin_order(prefs,prefs["pin_order"])
            self._write(prefs)
            return prefs

    def read(self):
        with self.lock:
            return self._read()

    def file_changed(self,old,new):
        match=lambda v: ntpath.normcase(v)==ntpath.normcase(old)
        with self.lock:
            prefs=self._read()
            def migrated(key):
                kind,sep,path=key.partition(":")
                if kind not in {"file","path"} or not match(path): return key
                if not new: return None
                return kind+sep+(new.lower().replace(chr(92),"/") if kind=="path" else new.lower())
            changed=False
            for name in ("pinned","pin_order"):
                keys=[k for original in prefs[name] if (k:=migrated(original)) is not None]
                changed |= keys!=prefs[name]
                prefs[name]=keys
            links=[]
            for link in prefs["launch_links"]:
                if link["kind"]=="path" and match(link["target"]):
                    changed=True
                    if not new: continue
                    link=dict(link,target=new,name=ntpath.basename(new))
                links.append(link)
            if changed:
                prefs["launch_links"]=links
                prefs["pin_order"]=self.pin_order(prefs,prefs["pin_order"])
                self._write(prefs)

    def set_file_pin(self,path,indexed,enabled):
        key="file:"+path.lower()
        path_id=self.link_key("path",path)
        with self.lock:
            prefs=self._read()
            links=prefs["launch_links"]
            other=[link for link in links if self.link_key(link["kind"],link["target"])!=path_id]
            exists=key in prefs["pinned"] or len(other)!=len(links)
            if enabled==exists:
                return prefs
            if not enabled:
                prefs["pinned"]=[pin for pin in prefs["pinned"] if pin!=key]
                prefs["launch_links"]=other
            elif indexed and len(key)<=2048 and len(prefs["pinned"])<48:
                prefs["pinned"].insert(0,key)
            else:
                links.insert(0,{"kind":"path","target":path,"name":ntpath.basename(path),"folder":False})
            prefs["pin_order"]=self.pin_order(prefs,prefs["pin_order"])
            return self._write(prefs)

    def save(self, value):
        with self.lock:
            updated = self._validated(value, self._read())
            return self._write(updated)

    def launched(self, key):
        with self.lock:
            prefs = self._read()
            prefs["recent"] = list(dict.fromkeys([key, *prefs["recent"]]))[:24]
            self._write(prefs)

    def _write(self, updated):
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", prefix="preferences-", suffix=".tmp",
                dir=self.path.parent, delete=False,
            ) as stream:
                temporary = stream.name
                json.dump(updated, stream, ensure_ascii=False, indent=2)
            os.replace(temporary, self.path)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
        return updated
