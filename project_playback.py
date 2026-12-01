"""Serve just the selected project media to the embedded player, including byte seeks."""
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import os
import re
import secrets
import threading

from media_preview import can_read, media_kind


MEDIA_TYPES = {
    "mp4":"video/mp4", "m4v":"video/mp4", "mov":"video/quicktime", "webm":"video/webm",
    "mkv":"video/x-matroska", "wmv":"video/x-ms-wmv", "avi":"video/x-msvideo", "flv":"video/x-flv",
    "mp3":"audio/mpeg", "wav":"audio/wav", "m4a":"audio/mp4", "aac":"audio/aac", "flac":"audio/flac",
    "ogg":"audio/ogg", "opus":"audio/ogg", "wma":"audio/x-ms-wma", "amr":"audio/amr",
    "aif":"audio/aiff", "aiff":"audio/aiff",
    "ape":"audio/x-ape", "mid":"audio/midi", "midi":"audio/midi",
    "mpeg":"video/mpeg", "mpg":"video/mpeg", "m2ts":"video/mp2t", "3gp":"video/3gpp",
    "rmvb":"application/vnd.rn-realmedia-vbr", "vob":"video/mpeg",
}


def byte_range(header, size):
    if header is None:
        return 0, size
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip(), re.ASCII)
    if not match or size == 0:
        raise ValueError("invalid range")
    start, end = match.groups()
    if not start and end and int(end) > 0:
        return max(0, size-int(end)), size
    if start:
        first = int(start)
        stop = min(size, int(end)+1) if end else size
        if first < stop:
            return first, stop
    raise ValueError("unsatisfiable range")


def identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


class MediaRequest(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # URLs are private to the currently open preview.

    def do_HEAD(self):
        self.serve_media(False)

    def do_GET(self):
        self.serve_media(True)

    def serve_media(self, send_body):
        player = self.server.player
        entry = player.entry(self.path)
        if not entry or self.headers.get("Host") != self.server.authority:
            self.send_error(404)
            return
        path, signature, content_type = entry
        try:
            if not can_read(path):
                raise OSError()
            stream = open(path, "rb")
        except OSError:
            self.send_error(410)
            return
        with stream:
            if identity(os.fstat(stream.fileno())) != signature:
                self.send_error(410)
                return
            size = signature[2]
            header = self.headers.get("Range")
            try:
                start, stop = byte_range(header, size)
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206 if header is not None else 200)
            self.send_header("Content-Type", content_type)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(stop-start))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "sandbox; default-src 'none'")
            if header is not None:
                self.send_header("Content-Range", f"bytes {start}-{stop-1}/{size}")
            with suppress(OSError):
                self.end_headers()
                if send_body:
                    stream.seek(start)
                    remaining = stop-start
                    while remaining and player.entry(self.path) is entry:
                        block = stream.read(min(128*1024, remaining))
                        if not block:
                            break
                        self.wfile.write(block)
                        remaining -= len(block)


class ProjectPlayback:
    def __init__(self):
        self._lock = threading.Lock()
        self._server = None
        self._files = {}

    def open(self, path):
        extension = Path(path).suffix.lower().lstrip(".")
        if extension not in MEDIA_TYPES or media_kind(path) not in {"音频","视频"} or not can_read(path):
            raise ValueError("请先将这份视频或音频保存到本机。")
        signature = identity(os.stat(path))
        token = "/" + secrets.token_urlsafe(32)
        with self._lock:
            if self._server is None:
                server = ThreadingHTTPServer(("127.0.0.1", 0), MediaRequest)
                server.authority = f"127.0.0.1:{server.server_port}"
                server.player = self
                threading.Thread(target=server.serve_forever, daemon=True, name="project-player").start()
                self._server = server
            self._files[token] = (path, signature, MEDIA_TYPES[extension])
            return {"token":token, "url":f"http://{self._server.authority}{token}"}

    def entry(self, token):
        with self._lock:
            return self._files.get(token)

    def release(self, token):
        with self._lock:
            self._files.pop(token, None)

    def close(self):
        with self._lock:
            server, self._server = self._server, None
            self._files.clear()
        if server is not None:
            server.shutdown()
            server.server_close()
