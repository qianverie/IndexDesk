import json
import os
import tempfile
import threading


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

    def _read(self):
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            value = {}
        return self._validated(value, {"theme": "spotlight", "pinned": []})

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
                and key.startswith(("app:", "shortcut:"))
            ))
        return base

    def read(self):
        with self.lock:
            return self._read()

    def save(self, value):
        with self.lock:
            updated = self._validated(value, self._read())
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
