"""Local clips explicitly registered in the Kdenlive project bin."""
from collections import defaultdict
import hashlib
import ntpath
import os
import re
from xml.etree import ElementTree

from library import FILE_TYPES
from media_preview import can_read

SAMPLE_BYTES = 1_000_000
FULL_LIMIT = 2 * SAMPLE_BYTES
PROJECT_LIMIT = 32 * 1024 * 1024
MEDIA = {ext for ext, kind in FILE_TYPES.items() if kind in {"图片", "视频", "音频"}}
RECORD = "Kdenlive 素材箱记录"
RECOVERED = "与剪辑工程原素材上次记录的 SHA-256 完全一致"


def clip_records(project):
    if not can_read(project):
        return []
    try:
        with open(project, "rb") as stream:
            if os.fstat(stream.fileno()).st_size > PROJECT_LIMIT:
                return []
            data = stream.read(PROJECT_LIMIT + 1)
        if len(data) > PROJECT_LIMIT or b"\0" in data or re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", data, re.I):
            return []
        doc = ElementTree.fromstring(data)
    except (OSError, ValueError, LookupError, ElementTree.ParseError):
        return []
    if doc.tag != "mlt":
        return []
    entries = {entry.get("producer") for entry in doc.findall("./playlist[@id='main_bin']/entry")}
    clips = []
    for node in doc:
        if node.tag not in {"producer", "chain"} or node.get("id") not in entries:
            continue
        fields = {p.get("name"): (p.text or "").strip() for p in node.findall("property")}
        if fields.get("mlt_service") not in {"avformat", "avformat-novalidate", "qimage", "pixbuf"}:
            continue
        path = fields.get("resource", "")
        if fields.get("kdenlive:proxy", "") not in {"", "-"}:
            path = fields.get("kdenlive:originalurl") or fields.get("kdenlive:original.resource", "")
        if (not path or path.startswith(("//", "\\\\")) or
                re.match(r"^[A-Za-z][A-Za-z0-9+.-]+:", path) or
                ntpath.splitext(path)[1][1:].lower() not in MEDIA):
            continue
        size = fields.get("kdenlive:file_size", "")
        digest = fields.get("kdenlive:file_hash", "").lower()
        size = int(size) if re.fullmatch(r"[0-9]{1,18}", size) else 0
        if not re.fullmatch(r"[0-9a-f]{32}", digest):
            digest = ""
        clips.append((path, doc.get("root", ""), size, digest))
    return sorted(set(clips))


def editor_hash(path, expected_size):
    if not can_read(path):
        return ""
    try:
        with open(path, "rb") as stream:
            before = os.fstat(stream.fileno())
            if before.st_size != expected_size:
                return ""
            # Same checksum as ProjectClip::getFileHash in Kdenlive.
            if expected_size > FULL_LIMIT:
                data = stream.read(SAMPLE_BYTES)
                stream.seek(-SAMPLE_BYTES, os.SEEK_END)
                data += stream.read(SAMPLE_BYTES)
            else:
                data = stream.read(expected_size)
            after = os.fstat(stream.fileno())
            if (len(data) != min(expected_size, FULL_LIMIT) or
                    before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns or
                    before.st_size != after.st_size or not os.path.samestat(after, os.stat(path))):
                return ""
            return hashlib.md5(data, usedforsecurity=False).hexdigest()
    except OSError:
        return ""


def record_label(original):
    return RECORD + " · 与「" + ntpath.basename(original) + "」的大小和完整文件指纹相符"


def still_matches(project, path, evidence):
    for original, _, size, digest in clip_records(project):
        if digest and 0 < size <= FULL_LIMIT and record_label(original) == evidence and editor_hash(path, size) == digest:
            return True
    return False


def local_origins(project, original, root, resolve):
    if original.startswith(("/", "\\")):
        return []
    target = resolve(project, original)
    paths = [target] if target else []
    if re.match(r"^[A-Za-z]:[\\/]", root) and not ntpath.isabs(original):
        saved = resolve(project, ntpath.join(root, original))
        if saved and ntpath.normcase(saved) not in {ntpath.normcase(p) for p in paths}:
            paths.append(saved)
    return paths


def declares(project, origin, size, native, resolve):
    return any(n == size and h == native and any(ntpath.normcase(p) == origin for p in
               local_origins(project, original, root, resolve))
               for original, root, n, h in clip_records(project))


def editor_members(raw, members, eligible, resolve, previous_links, records):
    missing = defaultdict(lambda: defaultdict(set))
    known = set()
    rows = []
    for pid, _, project, role, *_ in members:
        if role != "anchor" or not project.lower().endswith(".kdenlive"):
            continue
        for original, root, size, digest in clip_records(project):
            # A project moved between operating systems can retain a Unix absolute path.
            # Its checksum remains meaningful, but that path has no Windows drive.
            paths = local_origins(project, original, root, resolve)
            live = [p for p in paths if matches_record(p, size, digest)]
            if len(live) == 1:
                path = live[0]
                known.add((pid, ntpath.normcase(path)))
                if size and digest:
                    records[pid, ntpath.normcase(path), project].add((size, digest))
                rows.append((pid, ntpath.normcase(path), path, "reference", RECORD+" · 工程引用的素材", project, 1))
                continue
            if len(live) > 1:
                continue
            if paths:
                origin=next((p for p in paths if (ntpath.normcase(project),ntpath.normcase(p)) in previous_links),paths[-1])
                if size and digest:
                    records[pid, ntpath.normcase(origin), project].add((size, digest))
                rows.append((pid, ntpath.normcase(origin), origin, "reference",
                             RECORD+" · 原路径缺失或文件已变化", project, 0))
            if digest and 0 < size <= FULL_LIMIT:
                missing[size][digest].add((pid, project, original))
    for size, hashes in missing.items():
        for path, area in raw.execute("SELECT path,area FROM files WHERE size=?", (size,)):
            if ntpath.splitext(path)[1][1:].lower() not in MEDIA or not eligible(path, area):
                continue
            key = ntpath.normcase(path)
            for pid, project, original in sorted(hashes.get(editor_hash(path, size), ())):
                if (pid, key) not in known:
                    rows.append((pid, key, path, "suggested", record_label(original), project, 1))
    return rows


def matches_record(path, size, digest):
    try:
        if not can_read(path) or not os.path.isfile(path):
            return False
        actual_size=os.path.getsize(path)
        return (not size or actual_size==size) and (not digest or editor_hash(path,actual_size)==digest)
    except OSError:
        return False
