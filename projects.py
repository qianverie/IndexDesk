"""Read-only discovery of local projects and their file relationships."""
import hashlib
import json
import ntpath
import os
import re
import sqlite3
import unicodedata
import threading
import uuid
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from urllib.parse import unquote, urlsplit

from blend_dependencies import LABELS as BLEND_LABELS, PARSER_VERSION, bundled_blender_asset, expand_tiles, read_blend_paths
from catalog import enable_wal
from creative_projects import discover_creative
import kdenlive_media
from artwork_projects import discover_artwork
from manifest_projects import discover_manifests, MODEL_SUPPORT, plain_local
from project_media_tags import associations,project_names,read_clues,sync_media_tags
from project_image_matches import file_stamp, preview as picture_preview, sync_pictures, valid_pair
import project_video_matches as video_matches
from library import BROWSE_GROUPS, FILE_TYPES, SYSTEM_AREAS, excluded, local_path, shell_folder
from media_preview import can_read
from markdown_assets import document_references
from source_projects import discover_source_roots, git_marker
from node_assets import project_media
from work_titles import title_matches
from workflow_sources import CHOICE as WORKFLOW_CHOICE, PREFIX as WORKFLOW_PREFIX, current_claim, discover_workflows
from preferences import Preferences
from web_assets import FONT_FORMATS, WEB_FONT, asset_url, indexed_pages, web_declarations

MODELS = {"obj", "gltf"}
ENGINEERING = {"blend", "psd", "kra", "xcf", "aep", "prproj", "kdenlive", "rpp"}
OUTPUTS = {"png", "jpg", "jpeg", "webp", "svg", "mp4", "mov", "mkv", "zip", "7z", "pdf"}
IMAGES = {"png", "jpg", "jpeg", "webp"}
DOCUMENTS = {"md", "markdown"}
DEPENDENCY_PARSERS = MODELS | {"mtl", "blend", "rpp"}
MODEL_BUFFER = "模型缓冲区"
MODEL_MATERIAL = "OBJ 声明的材质"
SUPPORT_REFERENCES = {MODEL_BUFFER, MODEL_MATERIAL, WEB_FONT, *MODEL_SUPPORT, *(BLEND_LABELS[key] for key in (b"LI",b"VF",b"CF"))}
PARSERS = DEPENDENCY_PARSERS | DOCUMENTS
SCAN_VERSION = "18"
ASSET_EXTENSIONS = {extension for extension,kind in FILE_TYPES.items()
                    if kind in {"图片","视频","音频","三维与 CAD","压缩文件"}} | {"bin","mtl"}
MEDIA_TYPES = {"图片","视频","音频"}
MEDIA_FOLDER = re.compile(
    r"(?:v\d{1,3})?(?:assets?|textures?|renders?|outputs?|exports?|media|footage|"
    r"previews?|models?|screenshots?|captures?|references?|素材|贴图|纹理|截图|录屏|预览|参考图|模型|渲染|输出|导出)(?:\d{1,4})?"
)
ANONYMOUS_MEDIA = re.compile(
    r"(?:\d{1,22}|[0-9a-f]{16,64}|(?:untitled|image|photo|img|dscn?|pxl|vid|mov|"
    r"frame|render|preview|snapshot|screenshot|screenrecording|capture|texture|tex|"
    r"albedo|normal|roughness|diffuse|untitledimage|未命名|新建|截图|屏幕截图|录屏|素材|贴图)(?:\d{1,24})?)"
)
SHARED_FOLDERS = {"desktop","downloads","documents","users","pictures","videos","music","工程项目","临时文件","temp"}
FOLDER_HOURS = 48
FINGERPRINT_SAMPLE = 32 * 1024
PARSE_VERSION = "2"
MAX_TEXT_SIZE = 8 * 1024 * 1024
REAPER_PATH = re.compile(r"""(?:"([^"]*)"|'([^']*)'|`([^`]*)`|([^\s"'`]+))(?=\s|$)""")
ROLE = re.compile(r"[ _.-]*(?:[-_ .](?:v\d+[\d.]*|final|draft|preview|cover|export|assets?|notes?)|需求|草图|预览图?|封面|成品|图标包|素材包|策划|录屏|说明|最终版|初稿|[-_ .][Rr]\d+)$", re.I)
GENERIC = {"readme", "license", "changelog", "index", "main", "scene", "untitled", "document", "setup", "model", "截图", "参考图", "新建", "未命名", "最终版"}
NOISE = {"steamapps", "epic games", "windowsapps", "appdata", "desktop-runtime", "app.asar.unpacked", "3rdparty", "thirdparty", "aicache"}


def check_project_root(db, project_id, root, inboxes):
    shared = {Path.home(), *map(Path, inboxes)}
    for key, folder in (("Desktop", "Desktop"), ("{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"),
                        ("Personal", "Documents"), ("My Pictures", "Pictures"), ("My Music", "Music"),
                        ("My Video", "Videos")):
        shared.add(shell_folder(key, Path.home() / folder))
    if public := os.environ.get("PUBLIC"):
        shared.update((Path(public), shell_folder("Common Desktop", Path(public) / "Desktop", public=True)))
    if root == Path(root.anchor) or root in shared or root.name.casefold() in GENERIC | SHARED_FOLDERS:
        raise ValueError("公共目录或收件箱不能用作工程专属目录")
    for kind, anchor in db.execute("SELECT kind,anchor FROM project WHERE id<>? AND anchor<>''", (project_id,)):
        other = Path(anchor)
        if root == (other.parent if kind == "候选项目" else other):
            raise ValueError("此目录与其他工程共用")


def change_clock(stream,info):
    if os.name!="nt":
        return info.st_ctime_ns
    import ctypes
    import msvcrt
    basic=(ctypes.c_longlong*5)()
    handle=ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
    if ctypes.windll.kernel32.GetFileInformationByHandleEx(handle,0,ctypes.byref(basic),ctypes.sizeof(basic)):
        return basic[3] or None
    return None


def ext(path):
    return ntpath.splitext(path)[1][1:].lower()


def project_name(path):
    stem = ntpath.splitext(ntpath.basename(path))[0]
    result = stem
    while shortened := ROLE.sub("", result).strip(" _.-"):
        if shortened == result:
            break
        result = shortened
    return result


def name_key(name):
    return re.sub(r"[\W_]", "", name.casefold())


def distinctive(name):
    return (len(name) >= 5 or len(re.findall(r"[\u3400-\u9fff]", name)) >= 3) and name not in GENERIC and not name.isdigit()


def index_timestamp(value):
    try:
        value = datetime.fromisoformat(value)
    except (TypeError,ValueError):
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()


def label_project_locations(projects):
    by_title = defaultdict(list)
    for project in projects:
        by_title[project["title"].casefold()].append(project)
    for group in by_title.values():
        if len(group)<2:
            continue
        paths = {p["anchor"]:Path(p["anchor"]).parts for p in group if p["anchor"]}
        for project in group:
            parts = paths.get(project["anchor"])
            if not parts:
                continue
            for length in range(1,len(parts)+1):
                tail = parts[-length:]
                if all(other==parts or other[-length:]!=tail for other in paths.values()):
                    project["locationLabel"] = ntpath.join(*tail)
                    break
    return projects


def frame_phrase(value):
    phrase = re.sub(r"[\W_]+"," ",unicodedata.normalize("NFKC",value).casefold()).strip()
    return re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])","",phrase)


def resolve_reference(source, value, uri=False):
    value = value.strip().strip('"').strip("'")
    if not value or value.startswith(("#", "//", "\\\\")):
        return ""
    if uri and not local_path(value.replace("/", "\\")):
        try:
            parsed = urlsplit(value)
        except ValueError:
            return ""
        if parsed.netloc or parsed.scheme:
            if parsed.scheme != "file" or parsed.netloc:
                return ""
        value = unquote(parsed.path)
        if re.match(r"^/[A-Za-z]:/", value):
            value = value[1:]
    elif uri:
        value = unquote(value.split("#",1)[0].split("?",1)[0])
    value = value.replace("/", "\\")
    drive, relative = ntpath.splitdrive(value)
    if (drive and not local_path(value)) or ":" in relative or "\0" in value:
        return ""
    path = ntpath.normpath(ntpath.join(ntpath.dirname(source), value))
    return path if local_path(path) else ""


def wavefront_fields(value):
    return re.findall(r'"([^"]*)"|\'([^\']*)\'|([^\s]+)', value)


def texture_path(value):
    if not value.startswith("-"):
        return value
    tokens = [next(part for part in token if part) for token in wavefront_fields(value) if any(token)]
    sizes = {"-mm": 2, "-blendu": 1, "-blendv": 1, "-boost": 1, "-cc": 1,
             "-texres": 1, "-clamp": 1, "-bm": 1, "-imfchan": 1, "-type": 1, "-colorspace": 1}
    while tokens and tokens[0].startswith("-"):
        option = tokens.pop(0).lower()
        if option in {"-o", "-s", "-t"}:
            for _ in range(3):
                if not tokens or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?", tokens[0], re.I):
                    break
                tokens.pop(0)
        elif option in sizes:
            del tokens[:sizes[option]]
        else:
            return ""
    return " ".join(tokens)


def reaper_references(text):
    """Read the external files declared by sources on REAPER timeline items."""
    chunks = []
    for line in text.splitlines():
        fields = line.strip().split(None, 1)
        if not fields:
            continue
        key = fields[0]
        if not chunks:
            if key != "<REAPER_PROJECT":
                return
            chunks.append(key)
        elif key == ">":
            chunks.pop()
            if not chunks:
                return
        elif key.startswith("<"):
            chunks.append(key)
        elif key == "FILE" and chunks[-1] == "<SOURCE" and "<ITEM" in chunks and len(fields) == 2:
            match = REAPER_PATH.match(fields[1])
            if not match:
                continue
            value = next(group for group in match.groups() if group is not None)
            extension = ext(value)
            kind = FILE_TYPES.get(extension)
            if extension == "rpp":
                yield value, "REAPER 子工程", False
            elif kind in MEDIA_TYPES:
                yield value, f"REAPER 源{kind}", False
            elif extension in {"mid", "midi", "kar"}:
                yield value, "REAPER 源 MIDI", False


def parse(path, text):
    extension = ext(path)
    if extension in DOCUMENTS:
        yield from document_references(text)
        return
    if extension == "rpp":
        yield from reaper_references(text)
        return
    if extension == "gltf":
        data = json.loads(text)
        if isinstance(data, dict):
            for field, role in (("buffers", MODEL_BUFFER), ("images", "模型贴图")):
                records = data.get(field)
                if isinstance(records, list):
                    for item in records:
                        if isinstance(item, dict) and isinstance(item.get("uri"), str):
                            yield item["uri"], role, True
        return
    for line in text.splitlines():
        fields = line.partition("#")[0].split(None, 1)
        if len(fields) < 2:
            continue
        key, value = fields
        if extension == "obj" and key == "mtllib":
            materials = re.findall(r'(?:^|\s)(?:"([^"]+\.mtl)"|([^"]+?\.mtl))(?=\s|$)', value, re.I)
            for quoted, unquoted in materials:
                yield (quoted or unquoted).strip(), MODEL_MATERIAL, False
        if extension == "mtl" and (key.lower().startswith("map_") or key.lower() in {"bump", "disp", "decal", "refl", "norm"}):
            yield texture_path(value), "材质声明的贴图", False


# m is a candidate row. A byte-identical copy with its own established project
# remains discoverable in details. Independent evidence still warrants review.
OTHER_PROJECT_FOR_COPY = """CASE WHEN m.role='duplicate' AND m.present=1
    AND NOT EXISTS (SELECT 1 FROM member extra WHERE extra.project_id=m.project_id
        AND extra.key=m.key AND extra.present=1 AND extra.role<>'duplicate')
    THEN (SELECT owner.title FROM member asset JOIN project owner ON owner.id=asset.project_id
        LEFT JOIN decision choice ON choice.project_id=asset.project_id AND choice.key=asset.key
        WHERE asset.key=m.key AND asset.project_id<>m.project_id AND asset.present=1
            AND choice.value IS NOT 'excluded' AND (asset.role IN
                ('reference','manual','anchor','documentation','manifest') OR
                (choice.value='confirmed' AND NOT EXISTS (SELECT 1 FROM member copy
                    WHERE copy.project_id=asset.project_id AND copy.key=asset.key AND copy.role='duplicate' AND copy.present=1)))
        ORDER BY owner.title,owner.id LIMIT 1) END"""

PENDING_MEMBER = f"""m.present=1 AND m.role IN ('recovered','duplicate','ocr','folder','suggested','metadata','visual')
    AND ({OTHER_PROJECT_FOR_COPY}) IS NULL
    AND NOT EXISTS (SELECT 1 FROM decision d WHERE d.project_id=m.project_id AND d.key=m.key)
    AND NOT EXISTS (SELECT 1 FROM member a WHERE a.project_id=m.project_id AND a.key=m.key
        AND a.role NOT IN ('recovered','duplicate','ocr','folder','suggested','metadata','visual'))"""

REVIEW_QUEUE = f"""WITH candidates AS (
    SELECT m.*,p.title,p.anchor,w.position,f.digest,
        row_number() OVER (PARTITION BY m.project_id,m.key ORDER BY CASE m.role
            WHEN 'recovered' THEN 1 WHEN 'duplicate' THEN 2 WHEN 'metadata' THEN 3
            WHEN 'visual' THEN 4 WHEN 'ocr' THEN 5 WHEN 'folder' THEN 6 ELSE 7 END,m.source) AS evidence_rank
    FROM member m JOIN project p ON p.id=m.project_id
    LEFT JOIN deferred_review w ON w.project_id=m.project_id AND w.key=m.key
    LEFT JOIN fingerprint f ON f.key=m.key AND m.role='duplicate'
    WHERE {PENDING_MEMBER}
), queue AS (SELECT * FROM candidates WHERE evidence_rank=1)"""


class Projects:
    def __init__(self, catalog):
        self.catalog = catalog
        self.path = catalog.data / "projects.sqlite3"
        self._review_lock = threading.Lock()
        self._last_review = None

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def initialize(self):
        with closing(self.connect()) as db, db:
            enable_wal(db)
            db.executescript("""
                CREATE TABLE IF NOT EXISTS project_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS project (id TEXT PRIMARY KEY, title TEXT, kind TEXT, anchor TEXT, modified TEXT);
                CREATE TABLE IF NOT EXISTS project_display (id TEXT PRIMARY KEY, label TEXT, archived INTEGER DEFAULT 0);
                CREATE VIEW IF NOT EXISTS visible_project AS
                    SELECT p.id,coalesce(d.label,p.title) AS title,p.kind,p.anchor,p.modified
                    FROM project p LEFT JOIN project_display d USING(id) WHERE coalesce(d.archived,0)=0;
                CREATE TABLE IF NOT EXISTS member (
                    project_id TEXT, key TEXT, path TEXT, role TEXT, evidence TEXT, source TEXT,
                    present INTEGER, PRIMARY KEY(project_id,key,role,source)
                );
                CREATE INDEX IF NOT EXISTS member_by_file ON member(key);
                CREATE TABLE IF NOT EXISTS editor_origin (
                    project_id TEXT, key TEXT, anchor TEXT, size INTEGER, native TEXT, sample TEXT, digest TEXT,
                    PRIMARY KEY(project_id,key,anchor,size,native)
                );
                CREATE TABLE IF NOT EXISTS workflow_origin (
                    project_id TEXT, key TEXT, path TEXT, role TEXT, evidence TEXT, source TEXT, proof TEXT,
                    PRIMARY KEY(project_id,key)
                );
                CREATE INDEX IF NOT EXISTS workflow_origin_by_file ON workflow_origin(key);
                CREATE TABLE IF NOT EXISTS work_title (
                    project_id TEXT, key TEXT, source TEXT, title TEXT, PRIMARY KEY(project_id,key,source,title)
                );
                CREATE TABLE IF NOT EXISTS decision (
                    project_id TEXT, key TEXT, value TEXT, PRIMARY KEY(project_id,key)
                );
                CREATE TABLE IF NOT EXISTS deferred_review (
                    position INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL, key TEXT NOT NULL,
                    UNIQUE(project_id,key)
                );
                CREATE TABLE IF NOT EXISTS fingerprint (
                    key TEXT PRIMARY KEY, signature TEXT NOT NULL, sample TEXT NOT NULL, digest TEXT
                );
                CREATE TABLE IF NOT EXISTS parse_cache (
                    key TEXT PRIMARY KEY, signature TEXT NOT NULL, refs TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS media_tag_cache (
                    key TEXT PRIMARY KEY,size INTEGER,modified TEXT,signature TEXT NOT NULL,tags TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS picture_cache (
                    key TEXT PRIMARY KEY,size INTEGER,modified TEXT,stamp TEXT,revision TEXT NOT NULL,hits TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS video_match_cache (
                    key TEXT PRIMARY KEY,size INTEGER,modified TEXT,stamp TEXT,revision TEXT NOT NULL,hits TEXT NOT NULL
                );
            """)
            db.execute("CREATE TABLE IF NOT EXISTS video_source_timeline (path TEXT PRIMARY KEY, stamp TEXT NOT NULL, frames BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS video_edit_timeline (path TEXT PRIMARY KEY, stamp TEXT NOT NULL, frames BLOB NOT NULL)")
            dependencies = ",".join("'" + label.replace("'", "''") + "'" for label in sorted(SUPPORT_REFERENCES))
            db.execute(f"""CREATE VIEW IF NOT EXISTS project_search_files AS
                SELECT DISTINCT m.key,p.title AS project FROM member m JOIN project p ON p.id=m.project_id
                LEFT JOIN decision d ON d.project_id=m.project_id AND d.key=m.key
                WHERE m.present=1 AND m.role<>'root' AND d.value IS NOT 'excluded'
                  AND (m.role IN ('manual','anchor','documentation') OR d.value='confirmed'
                       OR (m.role='reference' AND m.evidence NOT IN ({dependencies})))""")

    def _cached_refs(self, path, cache, updates):
        key = ntpath.normcase(path)
        if key in updates:
            return updates[key][1]
        binary = ext(path)=="blend"
        try:
            before = os.stat(path)
            parser = PARSER_VERSION if binary else PARSE_VERSION
            if ext(path) in DOCUMENTS:
                parser = "markdown-3"
            if ext(path) in {"html","htm","js","mjs","css"}:
                parser = "web-2"
            signature = f"{parser}:{before.st_size}:{before.st_mtime_ns}"
            if key in cache and cache[key]["signature"] == signature:
                decoded = json.loads(cache[key]["refs"])
                result = decoded if isinstance(decoded,dict) else {"refs":decoded}
            elif binary:
                refs,notice = read_blend_paths(path)
                result = {"refs":refs,"notice":notice}
                if not notice.startswith("已"):
                    return result
            elif before.st_size > MAX_TEXT_SIZE or not can_read(path):
                return {"refs":()}
            else:
                with open(path, "rb") as stream:
                    raw = stream.read(MAX_TEXT_SIZE + 1)
                if len(raw) > MAX_TEXT_SIZE:
                    return {"refs":()}
                encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
                try:
                    text = raw.decode(encoding)
                except UnicodeDecodeError:
                    text = raw.decode("gb18030", errors="replace")
                if "\0" in text:
                    return {"refs":()}
                if ext(path) in {"html","htm","js","mjs","css"}:
                    result=web_declarations(ext(path),text)
                else:
                    result = {"refs":[(target, role) for value,role,uri in parse(path,text)
                                       if value and (target := resolve_reference(path,value,uri))]}
            after = os.stat(path)
            if (before.st_size,before.st_mtime_ns) != (after.st_size,after.st_mtime_ns):
                return {"refs":(),"notice":"工程文件在读取时发生变化"}
        except (OSError,ValueError,RecursionError):
            return {"refs":()}
        updates[key] = (signature,result)
        return result

    def scan(self, force=False, on_media_scan=None, on_picture_scan=None, on_video_scan=None):
        from native_index import index_writer
        with index_writer(self.catalog.data, "project-scan-job.sqlite3"):
            return self._scan(force, on_media_scan, on_picture_scan, on_video_scan)

    def _scan(self, force, on_media_scan, on_picture_scan, on_video_scan):
        changed=self._scan_projects(force)
        with closing(self.catalog.connect()) as raw, closing(self.connect()) as db:
            raw.execute("BEGIN")
            media_changed=sync_media_tags(raw,db,self._eligible,lambda title:distinctive(name_key(title)),
                                         change_clock,force,on_media_scan)
            pictures_changed=sync_pictures(raw,db,self._eligible,ANONYMOUS_MEDIA,name_key,SUPPORT_REFERENCES,
                                           force,on_picture_scan)
            videos_changed=sync_pictures(raw,db,self._eligible,ANONYMOUS_MEDIA,name_key,SUPPORT_REFERENCES,
                                         force,on_video_scan,videos=True)
        return changed or media_changed or pictures_changed or videos_changed

    def _scan_projects(self,force):
        self.initialize()
        with closing(self.catalog.connect()) as raw, closing(self.connect()) as db:
            raw.execute("BEGIN")
            stamp = raw.execute("SELECT value FROM meta WHERE key='time'").fetchone()
            if not stamp:
                return False
            stamp = SCAN_VERSION + ":" + stamp[0]
            previous = db.execute("SELECT value FROM project_meta WHERE key='snapshot'").fetchone()
            if previous and previous[0] == stamp and not force:
                return False
            pinned={link["target"] for link in Preferences(self.catalog.data).read()["launch_links"] if link["kind"]=="project"}
            curated={ntpath.normcase(anchor) for pid,anchor,reviewed in db.execute("""
                SELECT p.id,p.anchor,EXISTS(SELECT 1 FROM member m WHERE m.project_id=p.id AND m.role='manual')
                    OR EXISTS(SELECT 1 FROM decision d WHERE d.project_id=p.id) FROM project p
                """) if reviewed or pid in pinned}
            candidates, named_files = self._indexed_files(raw,curated)
            cache = {row["key"]: row for row in db.execute("SELECT * FROM parse_cache")}
            updates = {}
            previous_refs = {(pid,key,ntpath.normcase(source)) for pid,key,source in db.execute(
                "SELECT project_id,key,source FROM member WHERE role='reference'")}
            previous_links = {(source,key) for _,key,source in previous_refs}
            projects, members = self._discover(candidates, named_files, cache, updates, previous_links)
            editor_records = defaultdict(set)
            members.extend(kdenlive_media.editor_members(raw,members,self._eligible,resolve_reference,previous_links,editor_records))
            work_titles = set()
            code_projects, code_members = self._source_projects(raw,candidates,cache,updates,previous_links,work_titles)
            projects.extend(code_projects)
            members.extend(code_members)
            creative_projects, creative_members = discover_creative(raw,self._eligible,projects,ANONYMOUS_MEDIA,index_timestamp)
            projects.extend(creative_projects)
            members.extend(creative_members)
            art,art_members = discover_artwork(raw,self._eligible,projects,ANONYMOUS_MEDIA,resolve_reference,previous_links,cache,updates)
            projects.extend(art)
            members.extend(art_members)
            fingerprints = {row["key"]: tuple(row)[1:] for row in db.execute("SELECT * FROM fingerprint")}
            checked = {}
            existing_manifests = {pid for pid, in db.execute("SELECT id FROM project WHERE id GLOB 'cubism:*' OR id GLOB 'delivery:*'")}
            packages, package_members = discover_manifests(raw,self._eligible,
                lambda path:self._fingerprint(path,fingerprints,checked,full=True),existing_manifests)
            projects.extend(packages)
            members.extend(package_members)
            excluded_refs = set(map(tuple,db.execute("SELECT project_id,key FROM decision WHERE value='excluded'")))
            editor_history = {tuple(row[:5]):tuple(row[5:]) for row in db.execute("SELECT * FROM editor_origin")}
            seen_editor = {}
            members.extend(self._duplicate_members(raw,members,fingerprints,checked,previous_refs,excluded_refs,
                                                  editor_records,editor_history,seen_editor))
            manual = defaultdict(set)
            for key,project_id in db.execute("SELECT key,project_id FROM member WHERE role='manual' AND present=1"):
                manual[key].add(project_id)
            members.extend(self._folder_members(raw,projects,members,candidates,manual))
            workflows,workflow_members,origins=discover_workflows(raw,self._eligible,cache,updates)
            projects.extend(workflows)
            members.extend(workflow_members)
            with db:
                db.execute("DELETE FROM member WHERE role NOT IN ('manual','ocr','metadata','visual')")
                assigned = db.execute("SELECT project_id,key,path FROM member WHERE role='manual'").fetchall()
                db.executemany("UPDATE member SET present=? WHERE project_id=? AND key=? AND role='manual'",
                               ((os.path.isfile(path),project_id,key) for project_id,key,path in assigned))
                db.execute("DELETE FROM project WHERE kind<>'手动项目'")
                db.execute("DELETE FROM parse_cache")
                db.execute("DELETE FROM fingerprint")
                db.execute("DELETE FROM editor_origin")
                db.executemany("INSERT INTO editor_origin VALUES (?,?,?,?,?,?,?)",
                               ((*key,*proof) for key,proof in seen_editor.items()))
                db.executemany("INSERT INTO fingerprint VALUES (?,?,?,?)",
                               ((key,*value) for key,value in checked.items()))
                db.executemany("INSERT INTO project VALUES (?,?,?,?,?)", projects)
                db.executemany("INSERT OR IGNORE INTO member VALUES (?,?,?,?,?,?,?)", members)
                db.execute("DELETE FROM work_title")
                db.executemany("INSERT INTO work_title VALUES (?,?,?,?)", work_titles)
                db.execute("DELETE FROM workflow_origin")
                db.executemany("INSERT INTO workflow_origin VALUES (?,?,?,?,?,?,?)",origins)
                self._workflow_members(db)
                db.executemany("INSERT INTO parse_cache VALUES (?,?,?)",
                               ((key, sig, json.dumps(refs,ensure_ascii=False)) for key,(sig,refs) in updates.items()))
                db.execute("INSERT OR REPLACE INTO project_meta VALUES ('snapshot',?)",(stamp,))
        return True

    @staticmethod
    def _workflow_members(db,key=None):
        if key is not None:
            db.execute("""DELETE FROM member WHERE key=? AND project_id GLOB 'workflow|*'
                AND role IN ('reference','suggested') AND source=path""",(key,))
        db.execute("""INSERT OR IGNORE INTO member
            SELECT w.project_id,w.key,w.path,w.role,w.evidence,w.path,1 FROM workflow_origin w
            WHERE NOT EXISTS (SELECT 1 FROM member c JOIN project p ON p.id=c.project_id
                WHERE c.key=w.key AND c.role='manual' AND c.evidence=? AND c.project_id GLOB 'workflow|*')"""
            +(" AND w.key=?" if key is not None else ""),
            (WORKFLOW_CHOICE,key) if key is not None else (WORKFLOW_CHOICE,))

    @staticmethod
    def _indexed_files(raw,curated=()):
        candidates, names = [], defaultdict(list)
        formats = sorted(PARSERS | ENGINEERING | OUTPUTS)
        for path, extension, area, modified in raw.execute(
            "SELECT path,extension,area,modified FROM files WHERE extension IN (" + ",".join("?" for _ in formats) + ")", formats
        ):
            if not Projects._eligible(path,area):
                continue
            if extension=="blend" and ntpath.normcase(path) not in curated and bundled_blender_asset(path):
                continue
            if extension in MODELS | DOCUMENTS | ENGINEERING:
                candidates.append((path, extension, modified))
            if extension in DOCUMENTS | OUTPUTS:
                name = name_key(project_name(path))
                if distinctive(name):
                    names[name].append((path, extension, modified))
        return candidates, names

    @staticmethod
    def _eligible(path, area):
        if not local_path(path) or area in SYSTEM_AREAS or (area != "本地扫描目录" and excluded(path)):
            return False
        folded = ntpath.normcase(path)
        return "\\plugins\\marketplaces\\" not in folded and not NOISE.intersection(folded.split("\\")[:-1])

    @staticmethod
    def _fingerprint(path, cache, checked, full=False):
        key = ntpath.normcase(path)
        if not can_read(path):
            return None
        try:
            with open(path,"rb") as stream:
                stat = os.fstat(stream.fileno())
                if not stat.st_size and not full:
                    return None
                clock = change_clock(stream,stat)
                signature = f"{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}:{stat.st_dev}:{stat.st_ino}:{clock}"
                saved = checked.get(key) or cache.get(key)
                if clock is not None and saved and saved[0]==signature and (not full or saved[2]):
                    checked[key] = saved
                    return saved[2 if full else 1]
                sample = hashlib.blake2b(digest_size=16)
                sample.update(stream.read(FINGERPRINT_SAMPLE))
                if stat.st_size > FINGERPRINT_SAMPLE:
                    stream.seek(max(FINGERPRINT_SAMPLE,stat.st_size-FINGERPRINT_SAMPLE))
                    sample.update(stream.read(FINGERPRINT_SAMPLE))
                digest = None
                if full:
                    stream.seek(0)
                    digest = hashlib.file_digest(stream,"sha256").hexdigest()
                after = os.fstat(stream.fileno())
                if ((stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns) != (after.st_size,after.st_mtime_ns,after.st_ctime_ns)
                        or change_clock(stream,after)!=clock or not os.path.samestat(stat,os.stat(path))):
                    return None
        except OSError:
            return None
        partial=sample.hexdigest()
        checked[key] = (signature,partial,digest)
        return digest if full else partial

    def _duplicate_members(self, raw, members, cache, checked, previous_refs, excluded_refs,
                           editor_records,editor_history,seen_editor):
        # Group declared sources by size, sample and full digest. Keep the last verified
        # fingerprint while the same project still declares a now-missing path.
        sources = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
        known = {(project_id,key) for project_id,key,_,role,_,_,_ in members if role in {"anchor","reference"}}
        for project_id,key,path,role,_,source,available in members:
            if role!="reference" or ext(path) not in ASSET_EXTENSIONS:
                continue
            editor = ext(source)=="kdenlive"
            if available:
                if not self._fingerprint(path,cache,checked,full=True):
                    continue
                signature,sample,digest = checked[key]
                size = int(signature.split(":",1)[0])
                if editor:
                    for n,native in editor_records[project_id,key,source]:
                        if n==size and kdenlive_media.editor_hash(path,size)==native:
                            seen_editor[project_id,key,source,size,native] = (sample,digest)
            elif editor:
                for size,native in editor_records[project_id,key,source]:
                    identity = (project_id,key,source,size,native)
                    if identity in editor_history:
                        sample,digest = seen_editor[identity] = editor_history[identity]
                        if (project_id,key) not in excluded_refs:
                            sources[size][sample][digest].add((project_id,path,False,True))
                continue
            elif (project_id,key,ntpath.normcase(source)) in previous_refs and key in cache and cache[key][2]:
                signature,sample,digest = checked[key] = cache[key]
                size = int(signature.split(":",1)[0])
            else:
                continue
            if (project_id,key) in excluded_refs:
                continue
            if not size:
                continue
            sources[size][sample][digest].add((project_id,path,available,editor))

        for size,samples in sources.items():
            for path,area in raw.execute("SELECT path,area FROM files WHERE size=?",(size,)):
                if ext(path) not in ASSET_EXTENSIONS or not self._eligible(path,area):
                    continue
                sample = self._fingerprint(path,cache,checked)
                if sample not in samples:
                    continue
                digest = self._fingerprint(path,cache,checked,full=True)
                key = ntpath.normcase(path)
                for project_id,origin,present,editor in samples[sample].get(digest,()):
                    if present and (project_id,key) in known:
                        continue
                    role = "duplicate" if present else "recovered"
                    reason = "与引用素材的文件内容完全一致" if present else "与原路径上次记录的 SHA-256 完全一致"
                    if editor and not present:
                        reason = kdenlive_media.RECOVERED
                    yield project_id,key,path,role,reason,origin,1

    def _discover(self, candidates, named_files, cache, updates, previous_links=()):
        projects, members = [], []
        groups = defaultdict(list)
        exists = {}
        def present(path):
            key = ntpath.normcase(path)
            if key not in exists:
                exists[key] = os.path.isfile(path)
            return exists[key]

        parsed = {}
        def references(source):
            if ext(source) not in PARSERS:
                return ()
            key = ntpath.normcase(source)
            if key not in parsed:
                parsed[key] = self._cached_refs(source,cache,updates)
            pairs = parsed[key]["refs"]
            if ext(source)=="blend":
                return tuple(ref for target,reason in pairs for ref in expand_tiles(target,reason))
            return pairs

        for path, extension, modified in candidates:
            if extension in DOCUMENTS and name_key(Path(path).stem) in GENERIC | {"agents", "skill"}:
                continue
            refs = references(path)
            if extension in DOCUMENTS and not any(
                ext(target) in OUTPUTS | IMAGES | ENGINEERING | MODELS | {"mtl"} and
                (present(target) or (ntpath.normcase(path),ntpath.normcase(target)) in previous_links)
                for target,_ in refs
            ):
                continue
            if extension in MODELS and not refs:
                continue
            if not present(path):
                continue
            kind = "模型资源包" if extension in MODELS else "候选项目"
            title = project_name(path)
            parent = ntpath.normcase(ntpath.dirname(path))
            # Documents and engineering files with the same name can describe the same local project.
            key = f"{kind}|{parent}|{name_key(title) or ntpath.normcase(path)}"
            groups[key].append((path,title,kind,modified))

        # A named document plus a matching output in another directory can suggest a project without an engineering file.
        named_anchors = {name_key(records[0][1]) for records in groups.values()}
        for name, records in named_files.items():
            if name in named_anchors:
                continue
            docs = [(p,m) for p,e,m in records if e in DOCUMENTS and project_name(p)!=Path(p).stem and present(p)]
            if len(docs) != 1:
                continue
            path, modified = docs[0]
            if any(e in OUTPUTS and ntpath.dirname(p).casefold()!=ntpath.dirname(path).casefold() and present(p) for p,e,_ in records):
                groups["文档线索|"+ntpath.normcase(path)].append((path,project_name(path),"候选项目",modified))

        kinds = {}
        by_title = defaultdict(int)
        for key, records in groups.items():
            path, title, kind, _ = records[0]
            title_key = name_key(title)
            if kind == "候选项目" and not key.startswith("文档线索|"):
                engineering = any(ext(record[0]) in ENGINEERING for record in records)
                named_output = distinctive(title_key) and any(
                    extension in OUTPUTS and ntpath.dirname(other).casefold() != ntpath.dirname(path).casefold()
                    and present(other)
                    for other,extension,_ in named_files.get(title_key,())
                )
                if not engineering and not named_output:
                    kind = "资料包"
            kinds[key] = kind
            if kind == "候选项目":
                by_title[title_key] += 1
        for key, records in groups.items():
            ordered = sorted(records,key=lambda x:(ext(x[0]) in ENGINEERING,x[3],x[0]),reverse=True)
            anchor,title,_,modified = ordered[0]
            kind = kinds[key]
            projects.append((key,title,kind,anchor,modified))
            known = set()
            for path, _, _, _ in ordered:
                reason = "工程文件" if ext(path) in ENGINEERING else "提供本地文件线索的文档" if ext(path) in DOCUMENTS else "声明材质或贴图的模型"
                if ext(path)=="blend":
                    reason = parsed.get(ntpath.normcase(path),{}).get("notice") or reason
                members.append((key,ntpath.normcase(path),path,"anchor",reason,"",1))
                known.add(ntpath.normcase(path))
            seen = set()
            pending = [(path,0) for path,_,_,_ in ordered]
            while pending:
                source,depth = pending.pop()
                source_key=ntpath.normcase(source)
                if source_key in seen:
                    continue
                seen.add(source_key)
                for target, reason in references(source):
                    target_key = ntpath.normcase(target)
                    if target_key == source_key:
                        continue
                    available = present(target)
                    members.append((key,target_key,target,"reference",reason,source,int(available)))
                    known.add(target_key)
                    if available and depth < 3 and ext(target) in DEPENDENCY_PARSERS:
                        pending.append((target,depth+1))
            title_key = name_key(title)
            if kind == "候选项目" and by_title[title_key] == 1:
                for path, _, _ in named_files.get(title_key,()):
                    path_key = ntpath.normcase(path)
                    if path_key not in known and present(path):
                        members.append((key,path_key,path,"suggested","文件名与项目名相符",anchor,1))
        return projects, members

    def _source_projects(self,raw,candidates,cache,updates,previous_links,work_titles):
        projects, members = [], []
        readmes = defaultdict(list)
        for path,extension,modified in candidates:
            if extension not in DOCUMENTS or not re.fullmatch(r"readme(?:[-_.][a-z0-9-]+)?",ntpath.splitext(ntpath.basename(path))[0],re.I):
                continue
            folder = ntpath.dirname(path)
            readmes[ntpath.normcase(folder)].append((path,modified))

        roots=list(discover_source_roots(raw,self._eligible))
        # The directory walker prunes .git, recording its parent as a candidate
        # so a Git-only workspace can be recognized without indexing Git objects.
        native = raw.execute("SELECT 1 FROM sqlite_master WHERE name='native_git'").fetchone()
        if native:
            known = {root[0] for root in roots}
            for folder, modified in raw.execute("SELECT folder,modified FROM native_git"):
                key = ntpath.normcase(folder)
                head = Path(folder) / ".git" / "HEAD"
                if (key not in known and self._eligible(str(Path(folder) / "source.marker"), "本地扫描目录")
                        and plain_local(head) and git_marker(str(head), "head")):
                    roots.append((key, folder, ntpath.basename(folder), (str(head), modified), []))
        root_keys={root[0] for root in roots}
        for key,folder,title,git,manifests in roots:
            project_id = "源码|"+key
            docs = readmes[key] + readmes[ntpath.join(key,"docs")]
            times = [stamp for _,stamp in docs] + [stamp for _,stamp,_ in manifests]
            if git:
                times.append(git[1])
            projects.append((project_id,title,"代码项目",folder,max(times,default="")))
            reason = "Git 仓库根目录" if git else "构建清单与源码结构匹配"
            evidence = git[0] if git else (manifests[0][0] if manifests else "")
            members.append((project_id,key,folder,"root",reason,evidence,1))
            for path,_,name in manifests:
                members.append((project_id,ntpath.normcase(path),path,"manifest",name+" 构建清单","",1))
                if ntpath.basename(path).lower()=="package.json":
                    titles = set()
                    for target,label,source,available in project_media(folder,path,self._eligible,root_keys-{key},previous_links,titles):
                        members.append((project_id,ntpath.normcase(target),target,"reference",label,source,available))
                    work_titles.update((project_id,*row) for row in titles)
            for path,_ in docs:
                if not os.path.isfile(path):
                    continue
                members.append((project_id,ntpath.normcase(path),path,"documentation","项目 README","",1))
                for target,label in self._cached_refs(path,cache,updates)["refs"]:
                    if ext(target) in OUTPUTS | DOCUMENTS or FILE_TYPES.get(ext(target)) in MEDIA_TYPES:
                        if ntpath.normcase(target)!=ntpath.normcase(path) and self._eligible(target,""):
                            members.append((project_id,ntpath.normcase(target),target,"reference",label,path,int(os.path.isfile(target))))
        for key,page in indexed_pages(raw,root_keys,self._eligible):
            members.extend(self._web_members(page,key,cache,updates,work_titles))
        if native and root_keys:
            # Attribute source files to the nearest recognized workspace. Nested
            # projects keep their own files and build manifests retain their specific role.
            owners = {key: key for key in root_keys}
            known = {(pid, key) for pid,key,*_ in members}
            extensions = BROWSE_GROUPS["代码"].split()
            placeholders = ",".join("?" for _ in extensions)
            for path, key in raw.execute(f"SELECT path,path_fold FROM files WHERE extension IN ({placeholders})", extensions):
                folder = ntpath.dirname(key)
                parents = []
                while folder not in owners and ntpath.dirname(folder) != folder:
                    parents.append(folder)
                    folder = ntpath.dirname(folder)
                owner = owners.get(folder)
                for parent in parents:
                    owners[parent] = owner
                if owner and ("源码|" + owner, key) not in known:
                    members.append(("源码|" + owner, key, path, "reference", "项目目录内的代码", "", 1))
        return projects,members

    def _web_members(self,page,root_key,cache,updates,work_titles):
        page_data=self._cached_refs(page,cache,updates)
        base=page_data.get("base","")
        def resolve(source,base_href,value):
            return resolve_reference(source,asset_url(source,base_href,value),True)
        def owned(path):
            return ntpath.normcase(path).startswith(root_key+ntpath.sep) and self._eligible(path,"") and can_read(path)
        def collect(data,field,label,origin,url_source,base_href):
            for value in data.get(field,()):
                target=resolve(url_source,base_href,value)
                extension=ext(target)
                asset=extension in FONT_FORMATS if label==WEB_FONT else FILE_TYPES.get(extension) in MEDIA_TYPES
                if asset and self._eligible(target,"") and os.path.isfile(target):
                    if field=="catalog":
                        work_titles.update(("源码|"+root_key,ntpath.normcase(target),origin,name)
                                           for name in data.get("titles",{}).get(value,()))
                    yield ("源码|"+root_key,ntpath.normcase(target),target,"reference",label,origin,1)

        yield from collect(page_data,"media","页面中嵌入的媒体",page,page,base)
        yield from collect(page_data,"catalog","页面素材清单",page,page,base)
        for href in page_data.get("scripts",()):
            script=resolve(page,base,href)
            if ext(script) in {"js","mjs"} and owned(script):
                data=self._cached_refs(script,cache,updates)
                yield from collect(data,"catalog","页面脚本中的素材清单",script,page,base)

        styles=[(page,base,page_data)]
        visited=set()
        while styles:
            source,base_href,data=styles.pop()
            yield from collect(data,"fonts",WEB_FONT,source,source,base_href)
            yield from collect(data,"graphics","页面样式中的素材",source,source,base_href)
            for href in data.get("styles",()):
                css=resolve(source,base_href,href)
                key=ntpath.normcase(css)
                if ext(css)=="css" and key not in visited and owned(css):
                    visited.add(key)
                    styles.append((css,"",self._cached_refs(css,cache,updates)))

    def _folder_members(self, raw, projects, members, candidates, manual):
        labels = {project_id:name_key(title) for project_id,title,kind,_,_ in projects if kind=="候选项目"}
        anchors = {ntpath.normcase(path):index_timestamp(modified)
                   for path,extension,modified in candidates if extension in ENGINEERING}
        roots = defaultdict(set)
        versions = defaultdict(list)
        known = set()
        for project_id,_,kind,anchor,_ in projects:
            folder = anchor if kind in {"代码项目","创作项目"} else ntpath.dirname(anchor)
            roots[ntpath.normcase(folder)].add(project_id)
        for project_id,key,path,role,_,_,available in members:
            if available:
                known.add(key)
            if role=="anchor" and project_id in labels and anchors.get(key) is not None:
                folder = ntpath.dirname(path)
                if ntpath.basename(folder):
                    versions[ntpath.normcase(folder),project_id].append((anchors[key],path))
                    roots[ntpath.normcase(folder)].add(project_id)

        for folder,project_ids in roots.items():
            local = {project_id:versions[folder,project_id] for project_id in project_ids if (folder,project_id) in versions}
            if not local:
                continue
            display = ntpath.dirname(next(iter(local.values()))[0][1])
            prefix = display.rstrip(ntpath.sep)+ntpath.sep
            root_name = name_key(ntpath.basename(folder))
            private = (len(project_ids)==1 and root_name not in SHARED_FOLDERS and
                       not re.fullmatch(r"20\d{2}(?:0[1-9]|1[0-2])?",root_name) and folder.count(ntpath.sep)>=2)
            rows = raw.execute("""
                SELECT path,extension,area,modified FROM files
                WHERE path COLLATE NOCASE>=? AND path COLLATE NOCASE<?
            """,(prefix,prefix[:-1]+"]"))
            for path,extension,area,modified in rows:
                key = ntpath.normcase(path)
                if key in known or FILE_TYPES.get(extension) not in MEDIA_TYPES or extension in ENGINEERING:
                    continue
                parts = key[len(prefix):].split(ntpath.sep)
                if len(parts)>3 or not ANONYMOUS_MEDIA.fullmatch(name_key(ntpath.splitext(parts[-1])[0])):
                    continue
                directories = parts[:-1]
                if any(ntpath.join(folder,*directories[:depth]) in roots for depth in range(1,len(parts))):
                    continue
                candidates_here = []
                for project_id,files in local.items():
                    label = labels[project_id]
                    dedicated = len(project_ids)==1 and distinctive(label) and label==root_name
                    first = name_key(directories[0]) if directories else ""
                    named_subdir = (bool(first) and distinctive(label) and first.startswith(label) and
                                    (first==label or MEDIA_FOLDER.fullmatch(first[len(label):])))
                    if named_subdir and all(MEDIA_FOLDER.fullmatch(name_key(part)) for part in directories[1:]):
                        area_reason = "位于以项目命名的素材目录"
                    elif dedicated and all(MEDIA_FOLDER.fullmatch(name_key(part)) for part in directories):
                        area_reason = "位于项目专属目录"
                    elif private and directories and all(MEDIA_FOLDER.fullmatch(name_key(part)) for part in directories):
                        area_reason = "位于工程旁的素材目录"
                    else:
                        continue
                    candidates_here.append((project_id,files,area_reason))
                if len(candidates_here)!=1:
                    continue
                project_id,files,area_reason = candidates_here[0]
                if manual.get(key,set())-{project_id} or not self._eligible(path,area):
                    continue
                stamp = index_timestamp(modified)
                if stamp is None:
                    continue
                nearest,source = min(files,key=lambda version:abs(stamp-version[0]))
                hours = abs(stamp-nearest)/3600
                if hours<=FOLDER_HOURS and os.path.isfile(path):
                    delta = "不到 1 小时" if hours<1 else f"约 {hours:.0f} 小时"
                    yield project_id,key,path,"folder",f"{area_reason} · 与工程修改时间相距{delta}",source,1

    def update_frame_links(self, frames):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            titles = defaultdict(list)
            for project_id,title,kind in db.execute("SELECT id,title,kind FROM project"):
                phrase = frame_phrase(title)
                compact = phrase.replace(" ","")
                if compact in GENERIC | {"newproject","untitledproject","projecttemplate","新建项目","测试项目","我的项目"}:
                    continue
                if len(re.findall(r"[\u3400-\u9fff]",phrase)) >= 4 or (
                    len(compact) >= 8 and len(re.findall(r"[a-z]",phrase)) >= 4
                ):
                    titles[phrase].append((project_id,kind))

            existing = {tuple(row) for row in db.execute("SELECT * FROM member WHERE role='ocr'")}
            inferred = set()
            if titles:
                patterns = {}
                for title in titles:
                    start = r"(?<![a-z0-9])" if title[0].isascii() else ""
                    end = r"(?![a-z0-9])" if title[-1].isascii() else ""
                    patterns[title] = re.compile(start + re.escape(title) + end)
                matcher = re.compile("|".join(pattern.pattern for pattern in patterns.values()))
                verified = defaultdict(set)
                for key,project_id in db.execute("""
                    SELECT m.key,m.project_id FROM member m JOIN project p ON p.id=m.project_id
                    LEFT JOIN decision d ON d.project_id=m.project_id AND d.key=m.key
                    WHERE m.present=1 AND d.value IS NOT 'excluded'
                      AND (m.role IN ('anchor','reference','manual') OR d.value='confirmed')
                """):
                    verified[key].add(project_id)
                for path,occurrences in groupby(frames,key=lambda row:row[0]):
                    matches = {}
                    for _,seconds,text in occurrences:
                        for line in text.splitlines():
                            phrase = frame_phrase(line)
                            if not matcher.search(phrase):
                                continue
                            for title,pattern in patterns.items():
                                if pattern.search(phrase):
                                    for project_id,kind in titles[title]:
                                        matches.setdefault(project_id,(kind,seconds,line))
                    if len(matches)!=1:
                        continue
                    project_id,(kind,seconds,line) = matches.popitem()
                    key = ntpath.normcase(path)
                    if kind not in {"候选项目","代码项目"} or verified.get(key,set())-{project_id} or not os.path.isfile(path):
                        continue
                    at = f" · {int(seconds)//60}:{seconds%60:04.1f}" if seconds>=0 else ""
                    evidence = "画面文字"+at+"｜"+ " ".join(line.split())[:180]
                    inferred.add((project_id,key,path,"ocr",evidence,"",1))

            db.executemany("DELETE FROM member WHERE project_id=? AND key=? AND role='ocr'",
                           ((row[0],row[1]) for row in existing-inferred))
            db.executemany("INSERT INTO member VALUES (?,?,?,?,?,?,?)",inferred-existing)
            return existing!=inferred

    def for_files(self, paths, include_ocr=False):
        return {key:owners[0] for key,owners in self.owners_for_files(paths,include_ocr).items()}

    def owners_for_files(self, paths, include_ocr=False):
        keys = tuple(dict.fromkeys(ntpath.normcase(path) for path in paths))
        if not keys:
            return {}
        with closing(self.connect()) as db:
            rows = db.execute(f"""
                SELECT m.key,m.path AS member_path,p.*,m.role='ocr' AND d.value IS NOT 'confirmed' AS tentative
                FROM member m JOIN project p ON p.id=m.project_id
                LEFT JOIN decision d ON d.project_id=m.project_id AND d.key=m.key
                WHERE m.key IN ({','.join('?' for _ in keys)}) AND m.present=1
                    AND d.value IS NOT 'excluded' AND (m.role IN ('anchor','reference','manual','documentation','manifest')
                        OR d.value='confirmed' OR (? AND m.role='ocr'))
                ORDER BY tentative,(m.role='manual') DESC,(d.value IS 'confirmed') DESC,CASE p.kind WHEN '候选项目' THEN 0 WHEN '代码项目' THEN 1 ELSE 2 END,p.modified DESC,p.id
            """,(*keys,include_ocr))
            matched = {}
            seen = set()
            for row in rows:
                relation = (row["key"],row["id"])
                if relation in seen:
                    continue
                seen.add(relation)
                project = dict(row)
                key = project.pop("key")
                project["matchedFile"] = {"key":key,"name":ntpath.basename(project.pop("member_path"))}
                matched.setdefault(key,[]).append(project)
            return matched

    def search(self, text, all_matches=False):
        query = text.strip()
        if len(query)>1 and query[0]==query[-1]=='"':
            query = query[1:-1].strip()
        query = ntpath.normcase(query)
        terms = (query,) if ntpath.isabs(query) else tuple(dict.fromkeys(query.split()))
        if not terms:
            return []
        # Date is a tie-breaker. Consider every matching owner before taking the first five.
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            projects = {p["id"]:dict(p) for p in db.execute("SELECT * FROM visible_project ORDER BY modified DESC,title,id")}
            ranks = {}
            for pid,project in projects.items():
                title = project["title"].lower()
                anchor = ntpath.normcase(project["anchor"])
                if query in (title,anchor):
                    ranks[pid] = (0,)
                elif all(term in title for term in terms):
                    ranks[pid] = (3,query not in title)
                elif all(term in title or term in anchor for term in terms):
                    ranks[pid] = (6,)

            # Terms may come from the project and one member. Two unrelated files
            # cannot combine their names to manufacture a match.
            condition = " AND ".join(
                "(instr(lower(p.title),?) OR instr(lower(p.anchor),?) OR instr(m.key,?) OR instr(lower(m.path),?))"
                for _ in terms
            )
            rows = db.execute("""
                SELECT m.project_id,m.key,m.path,m.present,m.role,d.value FROM member m
                JOIN visible_project p ON p.id=m.project_id
                LEFT JOIN decision d ON d.project_id=m.project_id AND d.key=m.key
                WHERE m.role<>'root' AND d.value IS NOT 'excluded' AND """+condition,
                tuple(term for term in terms for _ in range(4)))
            for item in rows:
                pid = item["project_id"]
                project = projects[pid]
                title = project["title"].lower()
                name = ntpath.basename(item["path"])
                folded = name.lower()
                remaining = [term for term in terms if term not in title]
                hits = sum(term in folded for term in remaining)
                path = ntpath.normcase(item["path"])
                if path==query and ntpath.normcase(project["anchor"])==query:
                    project["matchedFile"] = {"key":item["key"],"name":name}
                    continue
                if query==path:
                    match = 1
                elif ("\\" in query and path.endswith("\\"+query)) or (remaining and folded==" ".join(remaining)):
                    match = 2
                elif hits:
                    match = 4
                elif remaining and any(term in path for term in remaining):
                    # A directory substring identifies the project, but no specific card.
                    if pid not in ranks:
                        ranks[pid] = (7,)
                    continue
                else:
                    continue
                if item["role"]=="manual" or item["value"]=="confirmed":
                    ownership = 0
                elif item["role"] in {"anchor","reference","documentation","manifest"}:
                    ownership = 1
                else:
                    ownership = 2
                rank = (match,not item["present"],ownership,-hits,len(name))
                previous = ranks.get(pid)
                if previous is None or rank<previous or (rank==previous and item["key"]<project["matchedFile"]["key"]):
                    ranks[pid] = rank
                    project["matchedFile"] = {"key":item["key"],"name":name}
                    if item["role"]=="visual" and ownership==2:
                        project["matchedFile"]["visualClue"]=True
                        if ext(name) in video_matches.FORMATS:project["matchedFile"]["videoClue"]=True
            for quality,cover,pid,key,path,title,owner in title_matches(db,query):
                rank = (2 if quality==0 else 3,quality,cover,len(title))
                if pid not in ranks or rank < ranks[pid]:
                    ranks[pid] = rank
                    projects[pid]["matchedFile"] = {"key":key,"name":ntpath.basename(path),"title":title}
            ordered = sorted(ranks,key=ranks.get)
            return label_project_locations([projects[pid] for pid in (ordered if all_matches else ordered[:5])])

    def count(self):
        with closing(self.connect()) as db:
            return db.execute("""SELECT count(*) FROM visible_project p WHERE kind='手动项目'
                OR EXISTS(SELECT 1 FROM member m WHERE m.project_id=p.id)""").fetchone()[0]

    def list(self):
        with closing(self.connect()) as db:
            return label_project_locations([dict(row) for row in db.execute("""
                SELECT p.*, count(DISTINCT CASE WHEN d.value IS NOT 'excluded' AND m.role<>'root' THEN m.key END) AS files,
                  count(DISTINCT CASE WHEN m.present=0 AND d.value IS NOT 'excluded' THEN m.key END) AS missing,
                  substr(min(CASE WHEN m.present=1 AND d.value IS NOT 'excluded' AND m.role NOT IN ('folder','ocr','metadata','visual')
                    AND (p.id NOT LIKE '美术|%' OR m.role IN ('reference','manual') OR d.value='confirmed')
                    AND (lower(m.path) GLOB '*.jpg' OR lower(m.path) GLOB '*.png'
                         OR lower(m.path) GLOB '*.jpeg' OR lower(m.path) GLOB '*.webp')
                    THEN CASE WHEN p.id NOT LIKE '美术|%' THEN '0'
                              WHEN m.role='reference' AND substr(m.path,1,length(p.anchor)+1)=(p.anchor||char(92)) COLLATE NOCASE THEN '0'
                              WHEN m.role='reference' THEN '1' ELSE '2' END || m.path END),2) AS cover
                FROM visible_project p LEFT JOIN member m ON m.project_id=p.id
                LEFT JOIN decision d ON d.project_id=p.id AND d.key=m.key
                WHERE m.key IS NOT NULL OR p.kind='手动项目'
                GROUP BY p.id ORDER BY p.modified DESC,p.title,p.id
            """)])

    def display_action(self,pid,action,label=""):
        with closing(self.connect()) as db, db:
            if not db.execute("SELECT 1 FROM project WHERE id=?",(pid,)).fetchone():
                raise ValueError("项目已移除")
            if action=="rename":
                label=str(label).strip()
                if not label or len(label)>120: raise ValueError("请输入 1–120 字的项目名称")
                db.execute("INSERT INTO project_display(id,label) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET label=excluded.label",(pid,label))
            elif action in ("archive","restore"):
                db.execute("INSERT INTO project_display(id,archived) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET archived=excluded.archived",(pid,int(action=="archive")))
            else: raise ValueError("未知的项目操作")

    def archived(self):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute("""SELECT p.id,coalesce(d.label,p.title) AS title FROM project_display d
                    JOIN project p USING(id) WHERE archived=1 ORDER BY title""")]

    def remember_project(self, project_id, key=""):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM project WHERE id=?",(project_id,)).fetchone():
                return
            if key and not self._resume_member(db,project_id,key):
                key = ""
            history=self._visit_history(db)
            if not key:
                key=next((last_key for pid,last_key in history if pid==project_id),"")
            visits=[[project_id,key],*[visit for visit in history if visit[0]!=project_id]][:12]
            if visits==history:
                return
            db.execute("INSERT OR REPLACE INTO project_meta VALUES ('recent_visits',?)",
                       (json.dumps(visits,ensure_ascii=False),))
            db.execute("INSERT OR REPLACE INTO project_meta VALUES ('last_visit',?)",
                       (json.dumps([project_id,key],ensure_ascii=False),))

    @staticmethod
    def _resume_member(db, project_id, key):
        return db.execute("""SELECT m.path FROM member m LEFT JOIN decision d ON
            d.project_id=m.project_id AND d.key=m.key WHERE m.project_id=? AND m.key=?
            AND m.present=1 AND m.role<>'root' AND d.value IS NOT 'excluded' LIMIT 1""",(project_id,key)).fetchone()

    @staticmethod
    def _visit_history(db):
        stored=dict(db.execute("SELECT key,value FROM project_meta WHERE key IN ('last_visit','recent_visits')").fetchall())
        if "recent_visits" in stored:
            return json.loads(stored["recent_visits"])
        return [json.loads(stored["last_visit"])] if "last_visit" in stored else []

    def recent_visits(self,limit=3):
        visits=[]
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            for pid,key in self._visit_history(db):
                row=db.execute("SELECT * FROM visible_project WHERE id=?",(pid,)).fetchone()
                if not row:
                    continue
                project=dict(row)
                asset=self._resume_member(db,pid,key) if key else None
                if asset and os.path.isfile(asset["path"]):
                    project["matchedFile"]={"key":key,"name":ntpath.basename(asset["path"])}
                visits.append(project)
                if len(visits)>=limit:
                    break
        return visits

    def last_visit(self):
        return next(iter(self.recent_visits(1)),None)

    def pending_review(self):
        return self.review_queue()["item"]

    @staticmethod
    def _copy_group(db, project_id, digest, deferred):
        rows=db.execute(REVIEW_QUEUE+"""
            SELECT q.key,q.path,m.source FROM queue q JOIN member m
              ON m.project_id=q.project_id AND m.key=q.key AND m.role='duplicate' AND m.present=1
            WHERE q.project_id=? AND q.role='duplicate' AND q.digest=? AND (q.position IS NOT NULL)=?
            ORDER BY q.path,q.key,m.source""",(project_id,digest,deferred))
        paths,originals={},{}
        for row in rows:
            paths[row["key"]]=row["path"]
            originals[ntpath.normcase(row["source"])]=row["source"]
        return {"digest":digest,"files":[{"key":k,"path":p} for k,p in paths.items()],
                "originals":list(originals.values())}

    def review_queue(self, deferred=False, after=0, project_id="", key="", scope="all"):
        if scope not in ("all","auto","clues","copies"):
            raise ValueError("请选择归属线索或同内容副本。")
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            counts=dict(db.execute(REVIEW_QUEUE+""", buckets AS (
                SELECT project_id,(position IS NOT NULL) AS later,(role='duplicate') AS copy,
                    CASE WHEN role='duplicate' THEN coalesce(digest,key) END AS family,count(*) AS n
                FROM queue GROUP BY project_id,later,copy,family
            ) SELECT coalesce(sum(n) FILTER (WHERE NOT later),0) AS ready,
                     coalesce(sum(n) FILTER (WHERE later),0) AS deferred,
                     coalesce(sum(n) FILTER (WHERE later=? AND NOT copy),0) AS clues,
                     coalesce(sum(n) FILTER (WHERE later=? AND copy),0) AS copies,
                     count(*) FILTER (WHERE later=? AND copy) AS groups FROM buckets""",(bool(deferred),)*3).fetchone())
            if scope=="auto":
                scope="clues" if counts["clues"] or not counts["copies"] else "copies"
            row=db.execute(REVIEW_QUEUE+"""
                    SELECT * FROM queue WHERE (position IS NOT NULL)=?
                    AND (?='all' OR (role='duplicate')=(?='copies'))
                    ORDER BY CASE WHEN project_id=? AND key=? THEN 0 ELSE 1 END,
                        CASE WHEN position<=? THEN 1 ELSE 0 END,position,
                        CASE role WHEN 'recovered' THEN 1 WHEN 'duplicate' THEN 2 WHEN 'metadata' THEN 3
                            WHEN 'visual' THEN 4 WHEN 'ocr' THEN 5 WHEN 'folder' THEN 6 ELSE 7 END,title,project_id,path,key LIMIT 1
            """,(bool(deferred),scope,scope,project_id,key,after)).fetchone()
            item=dict(row) if row else None
            group=None
            if item:
                item["remaining"]=counts["deferred" if deferred else "ready"] if scope=="all" else counts[scope]
                if item["role"]=="duplicate" and item["digest"]:
                    group=self._copy_group(db,item["project_id"],item["digest"],bool(deferred))
        return {**counts,"item":item,"scope":scope,"copyGroup":group}

    def defer_copies(self, project_id, digest, keys):
        if not isinstance(keys,list) or not keys or not isinstance(digest,str) or len(digest)!=64:
            raise ValueError("请重新选择要暂缓的副本组。")
        with self._review_lock, closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            group=self._copy_group(db,project_id,digest,False)
            current=[file["key"] for file in group["files"]]
            if current!=keys:
                raise ValueError("这组副本已更新，请核对最新列表。")
            positions=[]
            for key in current:
                pos=db.execute("INSERT INTO deferred_review(project_id,key) VALUES (?,?)",(project_id,key)).lastrowid
                positions.append((key,pos))
            db.commit()
            token=uuid.uuid4().hex
            self._last_review=(token,project_id,None,("copy_group",positions,digest))
            return token

    def _defer(self,project_id,key):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            inserted=db.execute(f"""INSERT OR IGNORE INTO deferred_review(project_id,key)
                SELECT m.project_id,m.key FROM member m JOIN project p ON p.id=m.project_id
                WHERE m.project_id=? AND m.key=? AND {PENDING_MEMBER} LIMIT 1""",(project_id,key))
            if not inserted.rowcount:
                raise ValueError("该建议已更新，请查看当前队列。")
            return ("deferred",inserted.lastrowid,"")

    def review(self, project_id, key, value, copy_digest=None):
        if value not in ("confirmed","excluded","deferred"):
            raise ValueError("请选择确认、排除或稍后再看。")
        with self._review_lock:
            receipt = self._defer(project_id,key) if value=="deferred" else self.decide(
                project_id,key,value,pending_only=True,copy_digest=copy_digest)
            token = uuid.uuid4().hex
            self._last_review = (token,project_id,key,receipt)
            return token

    def undo_review(self, token):
        with self._review_lock, closing(self.connect()) as db, db:
            if not self._last_review or token != self._last_review[0]:
                raise ValueError("只能撤销最近一次核对。")
            _,project_id,key,(value,evidence,source) = self._last_review
            db.execute("BEGIN IMMEDIATE")
            if value in ("deferred","copy_group"):
                positions=evidence if value=="copy_group" else [(key,evidence)]
                for file_key,pos in positions:
                    removed=db.execute(f"""DELETE FROM deferred_review WHERE project_id=? AND key=? AND position=?
                    AND EXISTS (SELECT 1 FROM member m JOIN project p ON p.id=m.project_id
                        WHERE m.project_id=? AND m.key=? AND {PENDING_MEMBER})""",
                        (project_id,file_key,pos,project_id,file_key)).rowcount
                    if not removed:
                        raise ValueError("该归属已发生变化，请重新查看项目。")
                changed=True
            elif value=="manual":
                changed = db.execute("""DELETE FROM member WHERE project_id=? AND key=? AND role='manual'
                    AND evidence=? AND source=? AND NOT EXISTS (
                        SELECT 1 FROM decision WHERE project_id=? AND key=?)""",
                    (project_id,key,evidence,source,project_id,key)).rowcount
            else:
                changed = db.execute("""DELETE FROM decision WHERE project_id=? AND key=? AND value=?
                    AND NOT EXISTS (SELECT 1 FROM member WHERE project_id=? AND key=? AND role='manual')""",
                    (project_id,key,value,project_id,key)).rowcount
            if not changed:
                raise ValueError("该归属已发生变化，请重新查看项目。")
            if value=="manual" and evidence==WORKFLOW_CHOICE:
                self._workflow_members(db,key)
            db.commit()
            self._last_review = None

    def detail(self, project_id):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            rows = db.execute(f"""
                SELECT m.key,m.path,m.role,m.evidence,m.source,m.present,d.value AS decision,
                    CASE WHEN d.value IS NULL THEN {OTHER_PROJECT_FOR_COPY} END AS otherProject
                FROM member m LEFT JOIN decision d ON d.project_id=m.project_id AND d.key=m.key
                WHERE m.project_id=? ORDER BY CASE
                    WHEN 'root'=m.role OR 'anchor'=m.role THEN 0
                    WHEN 'manifest'=m.role OR 'documentation'=m.role THEN 1 WHEN 'reference'=m.role THEN 2
                    WHEN 'manual'=m.role THEN 3 WHEN 'recovered'=m.role THEN 4 WHEN 'duplicate'=m.role THEN 5 WHEN 'ocr'=m.role THEN 6
                    WHEN 'metadata'=m.role THEN 7 WHEN 'folder'=m.role THEN 8 ELSE 9 END,
                    lower(m.path),m.source
            """,(project_id,))
            items = {}
            for row in rows:
                item = items.setdefault(row["key"], {**dict(row),"reasons":[],"dependency":row["role"]=="reference"})
                if row["role"]=="manual" or (row["role"]=="reference" and row["evidence"] not in SUPPORT_REFERENCES):
                    item["dependency"]=False
                if row["role"]=="recovered":
                    item.setdefault("matchedOrigins",[]).append(row["source"])
                if row["role"]=="visual":
                    item["visualSource"]=row["source"]
                if row["role"] not in {"ocr","folder","recovered","metadata","visual"} or item["evidence"]!="已确认 · "+row["evidence"]:
                    item["reasons"].append({"label":row["evidence"],"source":row["source"]})
                if row["role"]=="manual":
                    item["manual"]=True
            for key,title,anchor in db.execute("""
                SELECT DISTINCT own.key,p.title,p.anchor FROM member own
                    JOIN member other ON other.key=own.key AND other.project_id<>own.project_id
                    JOIN project p ON p.id=other.project_id
                    LEFT JOIN decision a ON a.project_id=own.project_id AND a.key=own.key
                    LEFT JOIN decision b ON b.project_id=other.project_id AND b.key=other.key
                WHERE own.project_id=? AND own.present=1 AND other.present=1
                    AND a.value IS NOT 'excluded' AND b.value IS NOT 'excluded'
                    AND (own.role IN ('reference','manual','documentation','manifest','anchor') OR a.value='confirmed')
                    AND (other.role IN ('reference','manual','documentation','manifest','anchor') OR b.value='confirmed')
                ORDER BY p.title,p.anchor""",(project_id,)):
                items[key].setdefault("sharedWith",[]).append({"title":title,"anchor":anchor})
            for key,pid,title,source,role in db.execute("""
                SELECT DISTINCT w.key,w.project_id,p.title,w.source,m.role
                FROM member own JOIN workflow_origin w ON w.key=own.key
                JOIN project p ON p.id=w.project_id
                JOIN member m ON m.project_id=w.project_id AND m.key=w.key
                LEFT JOIN decision d ON d.project_id=m.project_id AND d.key=m.key
                WHERE own.project_id=? AND d.value IS NOT 'excluded' AND
                  ((m.source=m.path AND m.role IN ('reference','suggested')) OR (m.role='manual' AND m.evidence=?))
                ORDER BY p.title,w.source""",(project_id,WORKFLOW_CHOICE)):
                items[key].setdefault("workflowSources",[]).append({"id":pid,"title":title,
                    "key":ntpath.normcase(source),"established":role!="suggested"})
            return list(items.values())

    @staticmethod
    def _attach_member(db,project_id,path):
        if not local_path(path) or not os.path.isfile(path):
            raise ValueError("文件已移动或暂时不可用。")
        key = ntpath.normcase(path)
        if db.execute("SELECT 1 FROM member WHERE project_id=? AND key=? AND role='anchor'",
                      (project_id,key)).fetchone():
            return False
        added = db.execute("INSERT OR IGNORE INTO member VALUES (?,?,?,'manual','手动归入项目','',1)",
                           (project_id,key,path)).rowcount
        available = db.execute("UPDATE member SET present=1 WHERE project_id=? AND key=? AND present=0",
                               (project_id,key)).rowcount
        restored = db.execute("DELETE FROM decision WHERE project_id=? AND key=? AND value='excluded'",
                              (project_id,key)).rowcount
        if added or available or restored:
            db.execute("UPDATE project SET modified=? WHERE id=? AND kind='手动项目'",
                       (datetime.now(timezone.utc).isoformat(),project_id))
        return bool(added or available or restored)

    def create_and_attach(self,title,root,path):
        name=unicodedata.normalize("NFC",title.strip()) if isinstance(title,str) else ""
        if not 1<=len(name)<=120 or any(ord(char)<32 for char in name):
            raise ValueError("请输入 1 到 120 个字符的项目名称。")
        if not isinstance(root,str):raise ValueError("请选择本机项目目录。")
        anchor=ntpath.normpath(root.strip().strip('"')) if root.strip() else ""
        if anchor and (not local_path(anchor) or not os.path.isdir(anchor)):
            raise ValueError("项目目录不存在或无法访问。")
        identity=json.dumps([name.casefold(),ntpath.normcase(anchor)],ensure_ascii=False)
        pid="manual:"+hashlib.sha256(identity.encode("utf8")).hexdigest()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if anchor:
                try:
                    rules = json.loads((self.catalog.data / "organizer-rules.json").read_text("utf-8-sig"))
                except FileNotFoundError:
                    rules = {}
                check_project_root(db, pid, Path(anchor), rules.get("inboxes", []))
            db.execute("INSERT OR IGNORE INTO project VALUES (?,?,?,?,?)",
                       (pid,name,"手动项目",anchor,datetime.now(timezone.utc).isoformat()))
            self._attach_member(db,pid,path)
        return pid

    def attach(self, project_id, path):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM project WHERE id=?",(project_id,)).fetchone():
                raise ValueError("该项目已不存在，请重新选择。")
            return self._attach_member(db,project_id,path)

    def detach(self, project_id, key):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            choice=db.execute("SELECT 1 FROM member WHERE project_id=? AND key=? AND role='manual' AND evidence=?",
                              (project_id,key,WORKFLOW_CHOICE)).fetchone()
            changed=db.execute("DELETE FROM member WHERE project_id=? AND key=? AND role='manual'",
                               (project_id,key)).rowcount
            if choice:self._workflow_members(db,key)
            return bool(changed)

    @staticmethod
    def _video_hint(db,project_id,key):
        row=db.execute("SELECT hits FROM video_match_cache WHERE key=?",(key,)).fetchone()
        hint=json.loads(row[0]).get(project_id) if row else None
        return hint if isinstance(hint,dict) else None

    def compare_pictures(self,project_id,key):
        with closing(self.connect()) as db:
            pair=db.execute("""SELECT m.path,m.source FROM member m JOIN project p ON p.id=m.project_id
                JOIN member origin ON origin.project_id=m.project_id AND origin.path=m.source
                LEFT JOIN decision d ON d.project_id=origin.project_id AND d.key=origin.key
                WHERE m.project_id=? AND m.key=? AND m.role='visual' AND origin.present=1
                AND origin.role IN ('reference','anchor','manual') AND d.value IS NOT 'excluded' LIMIT 1""",(project_id,key)).fetchone()
            hint=self._video_hint(db,project_id,key) if pair and ext(pair[0]) in video_matches.FORMATS else None
        if not pair:raise ValueError("这条画面线索已更新，请重新查看。")
        if ext(pair[0]) in video_matches.FORMATS:
            stamps=[file_stamp(path) for path in pair]
            result=video_matches.comparison(*pair,hint)
            if not all(stamps) or stamps!=[file_stamp(path) for path in pair]:
                raise ValueError("文件已变化，请重新核对。")
            return result
        (received,left),(original,right)=(picture_preview(path) for path in pair)
        return {"images":[received,original],
                "samePixels":bool(left and left==right and received["size"]==original["size"])}

    def decide(self, project_id, key, value, *, pending_only=False, copy_digest=None):
        if value not in ("confirmed","excluded",""):
            raise ValueError("无效的归属决定。")
        with closing(self.connect()) as db, db:
            verified = None
            verified_copy = None
            digest = None
            claim=None
            picture=None
            if value=="confirmed":
                picture=db.execute("""SELECT m.path,m.source,m.evidence FROM member m WHERE m.project_id=? AND m.key=? AND m.role='visual'
                    AND NOT EXISTS (SELECT 1 FROM member x WHERE x.project_id=m.project_id AND x.key=m.key
                        AND x.role IN ('duplicate','recovered','metadata'))""",
                                   (project_id,key)).fetchone()
                if picture:
                    path,source,evidence=picture
                    stamps=file_stamp(path),file_stamp(source)
                    if evidence in (video_matches.EVIDENCE,video_matches.EDIT_EVIDENCE):
                        valid=video_matches.valid_pair(path,source,self._video_hint(db,project_id,key))
                    else:valid=valid_pair(path,source)
                    if not valid or stamps!=(file_stamp(path),file_stamp(source)):
                        raise ValueError("待核对素材或项目原件已变化或无法读取，请重新识别。")
                if project_id.startswith(WORKFLOW_PREFIX):
                    claim=db.execute("SELECT path,source,proof FROM workflow_origin WHERE project_id=? AND key=?",
                                     (project_id,key)).fetchone()
                    if claim:
                        with closing(self.catalog.connect()) as raw:
                            if not current_claim(raw,self._eligible,project_id,*claim):
                                raise ValueError("制作来源已变化，请重新识别后再确认。")
                recovery = db.execute("SELECT path FROM member WHERE project_id=? AND key=? AND role='recovered' LIMIT 1",
                                      (project_id,key)).fetchone()
                if recovery:
                    # Verify again outside the write transaction. The result may have changed since scanning.
                    verified = self._fingerprint(recovery["path"],{}, {},full=True)
                else:
                    copies = list(db.execute("""SELECT path,source FROM member WHERE project_id=? AND key=?
                        AND role='duplicate' AND present=1 ORDER BY source""",(project_id,key)))
                    if copies:
                        digest = self._fingerprint(copies[0]["path"],{}, {},full=True)
                        if digest:
                            verified_copy = next((row["source"] for row in copies if
                                self._fingerprint(row["source"],{}, {},full=True)==digest),None)
            db.execute("BEGIN IMMEDIATE")
            roles = {row[0] for row in db.execute("SELECT role FROM member WHERE project_id=? AND key=?",
                                                 (project_id,key))}
            receipt = (value,"","")
            if pending_only:
                candidate = db.execute(f"""SELECT path FROM member m WHERE m.project_id=? AND m.key=? AND m.present=1
                    AND ({OTHER_PROJECT_FOR_COPY}) IS NULL AND NOT EXISTS (SELECT 1 FROM decision WHERE project_id=? AND key=?) LIMIT 1""",
                    (project_id,key,project_id,key)).fetchone()
                if not candidate or roles - {"recovered","duplicate","folder","ocr","suggested","metadata","visual"}:
                    raise ValueError("该建议已更新，请核对下一项。")
                if value=="confirmed" and not os.path.isfile(candidate["path"]):
                    raise ValueError("文件已移动或暂时不可用。")
            if not roles or roles & {"anchor","manual","root","manifest","documentation"}:
                raise ValueError("仅自动关联支持确认或排除。")
            editor = None
            if value=="confirmed" and "suggested" in roles:
                records=db.execute("""SELECT path,evidence,source FROM member WHERE project_id=? AND key=?
                    AND role='suggested' AND evidence LIKE ?""",(project_id,key,kdenlive_media.RECORD+" · %")).fetchall()
                if records:
                    editor=next((r for r in records if kdenlive_media.still_matches(r["source"],r["path"],r["evidence"])),None)
                    if not editor:
                        raise ValueError("剪辑工程的素材记录或文件内容已变化，请重新识别后再确认。")
            if value=="confirmed" and (roles=={"duplicate"} or copy_digest is not None):
                if (copy_digest is not None and digest!=copy_digest) or not verified_copy or not db.execute("""SELECT 1 FROM member WHERE project_id=? AND key=?
                    AND role='duplicate' AND source=? AND present=1""",(project_id,key,verified_copy)).fetchone():
                    raise ValueError("副本或引用素材已变化，请重新识别后再确认。")
            if claim:
                if not db.execute("""SELECT 1 FROM workflow_origin w JOIN member m
                    ON m.project_id=w.project_id AND m.key=w.key AND m.source=m.path AND m.role=w.role
                    WHERE w.project_id=? AND w.key=? AND w.proof=?""",(project_id,key,claim["proof"])).fetchone():
                    raise ValueError("制作来源已变化，请重新识别后再确认。")
                db.execute("INSERT INTO member VALUES (?,?,?,'manual',?,?,1)",
                           (project_id,key,claim["path"],WORKFLOW_CHOICE,claim["source"]))
                self._workflow_members(db,key)
                receipt=("manual",WORKFLOW_CHOICE,claim["source"])
                value=""
            elif editor:
                receipt=("manual","已确认 · "+editor["evidence"],editor["source"])
                db.execute("INSERT INTO member VALUES (?,?,?,'manual',?,?,1)",(project_id,key,editor["path"],*receipt[1:]))
                value=""
            elif picture and "visual" in roles:
                if not db.execute("""SELECT 1 FROM member m JOIN member origin ON origin.project_id=m.project_id AND origin.path=m.source
                    LEFT JOIN decision d ON d.project_id=origin.project_id AND d.key=origin.key
                    WHERE m.project_id=? AND m.key=? AND m.role='visual' AND m.source=? AND origin.present=1
                    AND origin.role IN ('reference','anchor','manual') AND d.value IS NOT 'excluded'""",
                    (project_id,key,picture["source"])).fetchone():
                    raise ValueError("项目原件的归属已变化，请重新识别。")
                receipt=("manual","已确认 · "+picture["evidence"],picture["source"])
                db.execute("INSERT INTO member VALUES (?,?,?,'manual',?,?,1)",(project_id,key,picture["path"],*receipt[1:]))
                value=""
            elif value=="confirmed" and copy_digest is None and roles & {"ocr","folder","recovered","metadata"}:
                row = db.execute("""
                    SELECT path,evidence,source FROM member
                    WHERE project_id=? AND key=? AND role IN ('ocr','folder','recovered','metadata')
                    ORDER BY role='recovered' DESC,role='ocr' DESC,role='metadata' DESC,source LIMIT 1
                """,(project_id,key)).fetchone()
                if not os.path.isfile(row["path"]):
                    raise ValueError("文件已移动或暂时不可用。")
                if "metadata" in roles and not roles & {"ocr","recovered"}:
                    fields=read_clues(row["path"],ext(row["path"]),change_clock)
                    names=project_names(db,lambda title:distinctive(name_key(title)))
                    if not fields or associations(fields[1],names).get(project_id)!=row["evidence"]:
                        raise ValueError("文件内嵌的项目线索已变化，请重新识别后核对。")
                if "recovered" in roles:
                    origin = ntpath.normcase(row["source"])
                    if row["evidence"] == kdenlive_media.RECOVERED:
                        proofs=db.execute("SELECT anchor,size,native FROM editor_origin WHERE project_id=? AND key=? AND digest=?",
                                          (project_id,origin,verified))
                        current=any(kdenlive_media.declares(anchor,origin,n,native,resolve_reference) for anchor,n,native in proofs)
                    else:
                        current=db.execute("SELECT 1 FROM fingerprint WHERE key=? AND digest=?",(origin,verified)).fetchone()
                    if not verified or not current:
                        raise ValueError("文件内容已变化，请刷新项目后重新核对。")
                db.execute("INSERT INTO member VALUES (?,?,?,'manual',?,?,1)",
                           (project_id,key,row["path"],"已确认 · "+row["evidence"],row["source"]))
                receipt = ("manual","已确认 · "+row["evidence"],row["source"])
                value = ""
            if value:
                db.execute("INSERT OR REPLACE INTO decision VALUES (?,?,?)",(project_id,key,value))
            else:
                db.execute("DELETE FROM decision WHERE project_id=? AND key=?",(project_id,key))

        return receipt

    def directory(self,project_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT anchor FROM project WHERE id=?",(project_id,)).fetchone()
        if not row or not local_path(row[0]):
            raise ValueError("项目目录已移动或当前不可用。")
        anchor = Path(row[0])
        if anchor.is_file():
            return str(anchor.parent)
        if anchor.is_dir():
            return str(anchor)
        raise ValueError("项目目录已移动或当前不可用。")

    def file(self, project_id, key):
        with closing(self.connect()) as db:
            row = db.execute("SELECT path FROM member WHERE project_id=? AND key=? AND present=1", (project_id,key)).fetchone()
        if not row or not os.path.isfile(row["path"]):
            raise ValueError("文件已移动或暂时不可用。")
        return row["path"]
