"""Local image OCR and sampled video frames, with a resumable search index."""
import json
import os
import sqlite3
import subprocess
import tempfile
import unicodedata
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from library import COLUMNS, FILE_GROUPS, SYSTEM_AREAS, Entry, excluded
from media_preview import can_read, ffmpeg_executable, video_frame, video_sample_times

INDEX_VERSION = 1
IMAGE_EXTENSIONS = {"png","jpg","jpeg","jfif","bmp","gif","tif","tiff","webp","heic","avif"}
IMAGE_BATCH = 30
VIDEO_BATCH = 4
OCR_CHUNK = 12


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFKC",text).casefold() if c.isalnum())


def recognized_images(paths):
    if not paths:
        return []
    executable = Path(os.environ["WINDIR"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    script = Path(__file__).with_name("asset_ocr.ps1")
    completed = subprocess.run([str(executable),"-NoProfile","-NoLogo","-NonInteractive","-File",str(script)],
        input=json.dumps(paths,ensure_ascii=False).encode("utf8"),capture_output=True,timeout=35,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    if completed.returncode:
        raise RuntimeError("无法启动 Windows 画面文字识别。请检查系统 OCR 语言。")
    rows = json.loads(completed.stdout)
    if len(rows)!=len(paths):
        raise RuntimeError("画面文字识别返回了不完整的结果。")
    return [row["text"].strip() if row["ok"] else "" for row in rows]


def excerpt(text, needle):
    for line in text.splitlines():
        if needle in normalize(line):
            return line[:184]
    return " ".join(text.split())[:184]


class AssetIndex:
    def __init__(self, library, projects):
        self.library = library
        self.projects = projects
        self.path = library.home / "assets.sqlite3"
        with closing(self.connect()) as db, db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS scanned (
                    key TEXT PRIMARY KEY, modified TEXT, size INTEGER, version INTEGER
                );
                CREATE TABLE IF NOT EXISTS frame (
                    key TEXT NOT NULL, seconds REAL NOT NULL, text TEXT NOT NULL,
                    normalized TEXT NOT NULL, PRIMARY KEY(key,seconds)
                );
            """)

    def connect(self):
        return sqlite3.connect(self.path,timeout=10)

    def counts(self):
        with closing(self.connect()) as db:
            return dict(zip(("scanned","searchable"),db.execute("""
                SELECT (SELECT count(*) FROM scanned), (SELECT count(DISTINCT key) FROM frame)
            """).fetchone()))

    def _candidates(self):
        try:
            with closing(self.projects.connect()) as db:
                preferred = [key for key, in db.execute("""
                    SELECT DISTINCT 'file:' || key FROM member
                    WHERE present=1 AND role IN ('reference','duplicate') LIMIT 450
                """)]
        except sqlite3.Error:
            preferred = []
        with closing(self.library.connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='entries'").fetchone():
                return []
            db.execute("ATTACH DATABASE ? AS assets",(str(self.path),))
            rows = []
            for category, limit, formats in (
                ("图片",IMAGE_BATCH,IMAGE_EXTENSIONS),
                ("视频",VIDEO_BATCH if ffmpeg_executable() else 0,set(FILE_GROUPS["视频"].split())),
            ):
                if not limit:
                    continue
                columns = "e.key,e.path,e.modified,e.size"
                scope = f"""FROM entries e LEFT JOIN assets.scanned a ON a.key=e.key
                    WHERE e.kind='文件' AND e.category=? AND e.extension IN ({','.join('?' for _ in formats)})
                    AND (a.key IS NULL OR a.version<>? OR a.modified IS NOT e.modified OR a.size IS NOT e.size)"""
                values = (category,*sorted(formats),INDEX_VERSION)
                chosen = []
                if preferred:
                    match = f" AND e.key IN ({','.join('?' for _ in preferred)})"
                    preferred_rows = db.execute(f"SELECT {columns} {scope}{match} ORDER BY e.modified DESC",
                                                (*values,*preferred))
                    chosen.extend(row for row in preferred_rows if can_read(row[1]))
                    chosen = chosen[:limit]
                if len(chosen)<limit:
                    known = {item[0] for item in chosen}
                    candidates = db.execute(f"""SELECT {columns},e.area {scope}
                        ORDER BY CASE e.area WHEN '个人文件夹' THEN 0 WHEN '下载' THEN 0 ELSE 1 END,
                                 e.modified DESC,e.key""",values)
                    for key,path,modified,size,area in candidates:
                        parts = path.lower().split("\\")
                        if key not in known and area not in SYSTEM_AREAS and not excluded(path) and not {
                            ".gemini","steamapps","appdata","thirdparty","3rdparty","windowsapps"
                        }.intersection(parts[1:-1]) and can_read(path):
                            chosen.append((key,path,modified,size))
                            if len(chosen)>=limit:
                                break
                rows.extend((key,path,modified,size,category) for key,path,modified,size in chosen)
            return rows

    def scan(self, notify=lambda *_:None):
        candidates = self._candidates()
        if not candidates:
            return 0
        with tempfile.TemporaryDirectory(prefix="ocr-frames-",dir=self.path.parent) as scratch:
            for offset in range(0,len(candidates),OCR_CHUNK):
                batch = candidates[offset:offset+OCR_CHUNK]
                tasks, verified = [], []
                for index,(key,path,modified,size,category) in enumerate(batch):
                    if not can_read(path):
                        continue
                    verified.append((key,modified,size,INDEX_VERSION))
                    if category=="图片":
                        tasks.append((key,-1,path))
                    else:
                        for frame,seconds in enumerate(dict.fromkeys(video_sample_times(path))):
                            image = video_frame(path,seconds)
                            if image:
                                rendered = Path(scratch)/f"{offset+index}-{frame}.png"
                                rendered.write_bytes(image)
                                tasks.append((key,seconds,str(rendered)))
                recognized = recognized_images([task[2] for task in tasks])
                grouped = defaultdict(set)
                frames = []
                for (key,seconds,_), text in zip(tasks,recognized):
                    normalized = normalize(text)
                    if len(normalized)>=2 and normalized not in grouped[key]:
                        grouped[key].add(normalized)
                        frames.append((key,seconds,text,normalized))
                with closing(self.connect()) as db, db:
                    db.executemany("DELETE FROM frame WHERE key=?",((key,) for key,_,_,_ in verified))
                    db.executemany("INSERT INTO frame VALUES (?,?,?,?)",frames)
                    db.executemany("INSERT OR REPLACE INTO scanned VALUES (?,?,?,?)",verified)
                notify(min(offset+len(batch),len(candidates)),len(candidates))
        return len(candidates)

    def _project_frames(self):
        with closing(self.library.connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='entries'").fetchone():
                return
            db.execute("ATTACH DATABASE ? AS assets",(str(self.path),))
            yield from db.execute("""
                SELECT e.path,f.seconds,f.text FROM assets.frame f
                JOIN assets.scanned s ON s.key=f.key JOIN entries e ON e.key=f.key
                WHERE e.kind='文件' AND s.version=? AND s.modified IS e.modified AND s.size IS e.size
                ORDER BY f.key,f.seconds
            """,(INDEX_VERSION,))

    def refresh_project_links(self):
        with closing(self._project_frames()) as frames:
            return self.projects.update_frame_links(frames)

    def search(self, query, offset, limit, browse=False):
        needle = normalize(query)
        if len(needle)<2 and not (browse and not query):
            return [], None
        with closing(self.library.connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='entries'").fetchone():
                return [], None
            db.execute("ATTACH DATABASE ? AS assets",(str(self.path),))
            columns = ",".join("e."+name.strip() for name in COLUMNS.split(","))
            rows = db.execute(f"""
                WITH matched AS (
                    SELECT f.key,f.seconds,f.text,ROW_NUMBER() OVER(PARTITION BY f.key ORDER BY f.seconds) AS rank
                    FROM assets.frame f WHERE instr(f.normalized,?)>0
                )
                SELECT {columns},m.seconds,m.text
                FROM matched m JOIN entries e ON e.key=m.key JOIN assets.scanned a ON a.key=e.key
                WHERE m.rank=1 AND a.version=? AND a.modified IS e.modified AND a.size IS e.size
                ORDER BY e.modified DESC,e.key LIMIT ? OFFSET ?
            """,(needle,INDEX_VERSION,limit+1,offset)).fetchall()
        return [(Entry(*row[:-2]),row[-2],excerpt(row[-1],needle)) for row in rows[:limit]], (
            offset+limit if len(rows)>limit else None
        )

    def matching_frame(self,item,seconds):
        with closing(self.connect()) as db:
            return db.execute("""
                SELECT 1 FROM frame f JOIN scanned s ON s.key=f.key
                WHERE f.key=? AND f.seconds=? AND s.modified IS ? AND s.size IS ? AND s.version=?
            """,(item.key,seconds,item.modified,item.size,INDEX_VERSION)).fetchone() is not None
