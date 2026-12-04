"""Published inventory and separate persistent user edits for the virtual project tree."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import sqlite3
import threading
import time
import uuid
import weakref

from catalog import enable_wal
from virtual_scan import fixed_volumes, scan
from virtual_topics import remember_engineering_ids

SCHEMA = """
CREATE TABLE IF NOT EXISTS directory(path TEXT PRIMARY KEY, signature BLOB);
CREATE TABLE IF NOT EXISTS item(
    path TEXT PRIMARY KEY, directory TEXT REFERENCES directory(path) ON DELETE CASCADE,
    name TEXT, kind TEXT, category TEXT, subtype TEXT, extension TEXT, drive TEXT, location TEXT,
    size INTEGER, stamp INTEGER, seed TEXT, anchor TEXT, engineering TEXT, project_id TEXT);
CREATE INDEX IF NOT EXISTS item_directory ON item(directory);
CREATE INDEX IF NOT EXISTS member_page ON item(project_id,category,subtype,name COLLATE NOCASE,path);
CREATE INDEX IF NOT EXISTS item_location ON item(drive,location);
CREATE INDEX IF NOT EXISTS item_ext ON item(extension,stamp);
CREATE INDEX IF NOT EXISTS item_order ON item(category,subtype,name COLLATE NOCASE,path);
CREATE VIRTUAL TABLE IF NOT EXISTS path_pairs USING fts5(tokens,content='',detail=none,columnsize=0);
CREATE TRIGGER IF NOT EXISTS add_pairs AFTER INSERT ON item BEGIN
    INSERT INTO path_pairs(rowid,tokens) VALUES (new.rowid,path_tokens(new.path));
END;
CREATE TRIGGER IF NOT EXISTS remove_pairs AFTER DELETE ON item BEGIN
    INSERT INTO path_pairs(path_pairs,rowid,tokens) VALUES ('delete',old.rowid,path_tokens(old.path));
END;
CREATE TABLE IF NOT EXISTS project(id TEXT PRIMARY KEY,title TEXT,kind TEXT,total INTEGER);
CREATE INDEX IF NOT EXISTS project_title ON project(title COLLATE NOCASE,id);
CREATE TABLE IF NOT EXISTS distribution(drive TEXT,location TEXT,category TEXT,subtype TEXT,total INTEGER);
CREATE TABLE IF NOT EXISTS project_distribution(project_id TEXT,drive TEXT,location TEXT,category TEXT,subtype TEXT,total INTEGER);
CREATE INDEX IF NOT EXISTS project_facet ON project_distribution(project_id,category,subtype);
CREATE TABLE IF NOT EXISTS snapshot(id INTEGER PRIMARY KEY,value TEXT);
"""
PREFERENCES = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
CREATE TABLE IF NOT EXISTS changes(id TEXT PRIMARY KEY,title TEXT,pinned INTEGER DEFAULT 0,
    deleted INTEGER DEFAULT 0,manual INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS overrides(path TEXT PRIMARY KEY,assigned TEXT,hidden INTEGER DEFAULT 0,
    pinned INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS assigned_project ON overrides(assigned);
"""
VIEWS = """
CREATE TEMP VIEW projects AS
 SELECT p.id,coalesce(c.title,p.title) AS title,p.kind,coalesce(c.pinned,0) AS pinned,p.total
 FROM project p LEFT JOIN prefs.changes c ON c.id=p.id WHERE coalesce(c.deleted,0)=0
 UNION ALL SELECT c.id,c.title,CASE WHEN c.manual THEN 'manual' WHEN c.id LIKE 'topic-%' THEN 'topic'
 ELSE 'engineering' END,c.pinned,0 FROM prefs.changes c WHERE c.deleted=0 AND c.title IS NOT NULL
 AND NOT EXISTS(SELECT 1 FROM project p WHERE p.id=c.id);
CREATE TEMP VIEW entries AS
 SELECT i.rowid AS item_id,i.*,coalesce(o.assigned,i.project_id) AS membership,
        (o.assigned IS NOT NULL AND o.assigned<>'') AS manualAssignment,
        coalesce(o.hidden,0) AS hidden,coalesce(o.pinned,0) AS pinned
 FROM item i LEFT JOIN prefs.overrides o ON i.path=o.path;
"""

DEFAULT_RULES = {"include": [], "exclude": [], "revision": 0}
IDLE = {"state": "idle", "jobId": "", "drive": "", "counts": {}, "error": ""}
ID_PATTERN = re.compile(r"(?:manual|topic|engineering)-[a-f0-9]{32}")


ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz")


def pair_token(pair):
    return pair.encode("utf8").hex()


def path_tokens(path):
    path = path.translate(ASCII_LOWER)
    return " ".join({pair_token(path[i:i+2]) for i in range(len(path)-1)})


def slot(db):
    row = db.execute("SELECT value FROM settings WHERE key='published'").fetchone()
    return json.loads(row[0]) if row else [0, None]


def read_setting(db, key, fallback):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else fallback.copy()


def put(db, key, data):
    db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(data)))


def validate_path(raw):
    if not isinstance(raw, str) or len(raw) > 32760 or not re.fullmatch(r"[a-zA-Z]:[\\/].*", raw):
        raise ValueError("需要固定盘的本地绝对路径")
    if any(ord(c)<32 or c in '<>"|?*:' for c in raw[2:]) or any(
            p in (".", "..") or p.endswith((" ", ".")) or Path(p).is_reserved()
            for p in re.split(r"[\\/]", raw[3:]) if p):
        raise ValueError("路径包含无效分量")
    return Path(raw)


def validate_id(pid):
    if not isinstance(pid, str) or not ID_PATTERN.fullmatch(pid):
        raise ValueError("项目 ID 无效")


class VirtualIndex:
    def __init__(self, data, volumes=fixed_volumes):
        self.home = Path(data).resolve()
        self.volumes = volumes
        self._retry_scheduled = threading.Lock()
        self.inventory = self.home / "virtual-inventory.sqlite3"
        self.prefs = self.home / "virtual-settings.sqlite3"
        self.guard = self.home / "virtual-job.sqlite3"
        if not self.home.is_dir():
            self.home.mkdir(parents=True, exist_ok=True)
        for filename, schema, table in ((self.inventory, SCHEMA, "snapshot"), (self.prefs, PREFERENCES, "overrides")):
            with closing(sqlite3.connect(filename, timeout=15)) as db:
                if not db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
                    enable_wal(db)
                    db.executescript(schema)

    @contextmanager
    def database(self):
        while True:
            with self.settings_db() as prefs:
                number, job = slot(prefs)
            with closing(sqlite3.connect(self.slot_path(number), timeout=10)) as db:
                db.row_factory = sqlite3.Row
                if hasattr(sqlite3, "SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE"):
                    db.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
                db.execute("PRAGMA temp_store=MEMORY")
                db.execute("ATTACH DATABASE ? AS prefs", (str(self.prefs),))
                db.executescript(VIEWS)
                db.execute("BEGIN")
                published = db.execute("SELECT value FROM snapshot WHERE id=1").fetchone()
                # Pin the inventory first, then verify the pointer in the same
                # preferences snapshot used for all overrides and rules.
                if slot(db) != [number, job] or job and (not published or json.loads(published[0])["jobId"] != job):
                    continue
                yield db
                return

    def slot_path(self, number):
        return self.home / "virtual-inventory-next.sqlite3" if number else self.inventory

    @contextmanager
    def settings_db(self):
        with closing(sqlite3.connect(self.prefs, timeout=10)) as db, db:
            yield db

    def rules(self):
        with self.settings_db() as db:
            return read_setting(db, "rules", DEFAULT_RULES)

    def save_rules(self, include, exclude):
        roots = [root for _, root in self.volumes()]
        def parse(values):
            if not isinstance(values, list) or len(values) > 256:
                raise ValueError("需要至多 256 个路径的列表")
            paths = set()
            for value in values:
                path = validate_path(value)
                if not any(path.is_relative_to(root) for root in roots):
                    raise ValueError("路径不在本机固定盘内")
                paths.add(path)
            return sorted(map(str, paths), key=str.casefold)
        includes, excludes = parse(include), parse(exclude)
        with self.settings_db() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = read_setting(db, "rules", DEFAULT_RULES)
            revision = previous["revision"] + int((includes, excludes) != (previous["include"], previous["exclude"]))
            rules = {"include": includes, "exclude": excludes, "revision": revision}
            put(db, "rules", rules)
        return rules

    def _claim(self):
        guard = sqlite3.connect(self.guard, timeout=0, check_same_thread=False)
        try:
            guard.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            guard.close()
            if getattr(exc, "sqlite_errorcode", 0) & 255 == sqlite3.SQLITE_BUSY:
                return None
            raise
        return guard

    def _reclaim_unpublished(self, prefs, pending=None):
        # The caller owns the job lease. Always consult the committed pointer,
        # even after an exception which could have followed publication.
        active, _ = slot(prefs)
        path = self.slot_path(1 - active)
        if not path.exists():
            return None

        def progress(status, remaining, total):
            if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise sqlite3.OperationalError("retired inventory busy")
        try:
            with closing(sqlite3.connect(path, timeout=0)) as retired:
                if pending != "checkpoint":
                    with closing(sqlite3.connect(":memory:")) as blank:
                        blank.executescript(SCHEMA)
                        blank.backup(retired, progress=progress)
                    pending = "checkpoint"
                # A reader may still pin the retired generation. Avoid further
                # WAL writes while waiting for that reader to release its pages.
                if retired.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                    return "checkpoint"
        except sqlite3.Error:
            return pending or "replace"
        return None

    @staticmethod
    def _needs_reclaim(state):
        return (bool(state.get("reclaimPending")) or
                state["state"] in ("failed", "interrupted") and "reclaimPending" not in state)

    def schedule_reclaim(self, state):
        if not self._needs_reclaim(state) or not self._retry_scheduled.acquire(blocking=False):
            return
        # One sleeping callback per live index, with no open database or job
        # lease. The weak reference also lets abandoned profiles shut down.
        owner = weakref.ref(self)
        def retry():
            index = owner()
            if index is None:
                return
            pending = None
            try:
                if index.prefs.is_file():
                    pending = index.status()
            except sqlite3.Error:
                # Leave the durable marker intact and back off before retrying.
                pending = state
            finally:
                index._retry_scheduled.release()
            if pending:
                index.schedule_reclaim(pending)
        timer = threading.Timer(2, retry)
        timer.daemon = True
        timer.start()

    def status(self):
        with self.settings_db() as db:
            state = read_setting(db, "job", IDLE)
            if state["state"] in ("scanning", "grouping") or self._needs_reclaim(state):
                # A dead process releases the SQLite lease and rolls back its inventory transaction.
                guard = self._claim()
                if guard is not None:
                    with closing(guard):
                        state = read_setting(db, "job", IDLE)
                        interrupted = state["state"] in ("scanning", "grouping")
                        if interrupted:
                            with self.database() as published:
                                committed = self.snapshot(published).get("jobId") == state["jobId"]
                            state.update(state="done" if committed else "interrupted",
                                         error="" if committed else "刷新进程已退出")
                        if interrupted or self._needs_reclaim(state):
                            previous = state.copy()
                            state["reclaimPending"] = self._reclaim_unpublished(db, state.get("reclaimPending"))
                            if interrupted or state != previous:
                                put(db, "job", state)
                                db.commit()
            self.schedule_reclaim(state)
            return state

    def refresh(self):
        # A process can have taken the lease just before publishing its job ID,
        # or a status reader may briefly own it to reconcile a crashed process.
        deadline = time.monotonic() + 2
        while (guard := self._claim()) is None:
            state = self.status()
            if state["state"] in ("scanning", "grouping"):
                return {**state, "started": False}
            if time.monotonic() >= deadline:
                raise sqlite3.OperationalError("刷新进程尚未发布状态")
            time.sleep(.005)
        try:
            state = {**IDLE, "state": "scanning", "jobId": uuid.uuid4().hex}
            with self.settings_db() as db:
                put(db, "job", state)
            threading.Thread(target=self._worker, args=(guard, state.copy()), name="virtual-inventory",
                             daemon=True).start()
        except BaseException:
            guard.close()
            raise
        return {**state, "started": True}

    def _worker(self, guard, state):
        last = 0
        def report(drive, counts, phase="scanning"):
            nonlocal last
            now = time.monotonic()
            if phase != state["state"] or drive != state["drive"] or now-last >= .4:
                state.update(state=phase, drive=drive, counts=counts.copy())
                with self.settings_db() as db:
                    put(db, "job", state)
                last = now
        with closing(guard):
            try:
                with self.settings_db() as prefs:
                    active, _ = slot(prefs)
                target = 1 - active
                with (closing(sqlite3.connect(self.slot_path(active))) as source,
                      closing(sqlite3.connect(self.slot_path(target), timeout=10)) as db):
                    # Seed the unpublished slot from the last complete generation.
                    # This also discards any committed batches left by a dead job.
                    source.backup(db)
                    db.create_function("path_tokens", 1, path_tokens)
                    db.execute("PRAGMA foreign_keys=ON")
                    db.execute("PRAGMA recursive_triggers=ON")
                    db.execute("PRAGMA temp_store=MEMORY")
                    remember_engineering_ids(db)
                    db.commit()
                    if db.execute("SELECT 1 FROM sqlite_master WHERE name='path_search'").fetchone():
                        db.executescript("""
                            DROP TRIGGER index_path; DROP TRIGGER forget_path; DROP TABLE path_search;
                            DELETE FROM directory; DELETE FROM project; DELETE FROM distribution;
                            DELETE FROM project_distribution; DROP INDEX item_type; DROP INDEX item_project;
                        """ + SCHEMA)
                    scan(db, self.rules(), self.home, report, self.volumes, state["jobId"])
                    db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
                with self.settings_db() as prefs:
                    put(prefs, "published", [target, state["jobId"]])
                state.update(state="done", drive="")
            except Exception as exc:
                # Status is safe for telemetry: never include a source path.
                state.update(state="failed", error=f"{type(exc).__name__}: {getattr(exc, 'sqlite_errorname', '') or getattr(exc, 'winerror', '')}")
                import logging
                logging.getLogger(__name__).exception("虚拟索引刷新失败")
            with self.settings_db() as db:
                state["reclaimPending"] = self._reclaim_unpublished(db)
                put(db, "job", state)
        self.schedule_reclaim(state)

    def snapshot(self, db):
        self.schedule_reclaim(read_setting(db, "job", IDLE))
        row = db.execute("SELECT value FROM snapshot WHERE id=1").fetchone()
        latest = json.loads(row[0]) if row else {"drives": {}, "lastRefresh": None, "rulesRevision": None}
        current = read_setting(db, "rules", DEFAULT_RULES)["revision"]
        return {**latest, "needsRefresh": latest["rulesRevision"] != current}
