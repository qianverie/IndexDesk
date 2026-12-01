"""Identify local creative work from production records, revision texts and timed dialogue."""
import json
import ntpath
import os
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from media_preview import can_read

NOTE_NAMES = {"生成记录","制作记录","录音记录","创作记录","工作记录","session","session notes",
              "production","production log","render log","generation"}
LYRIC_NAMES = {"歌词","日语歌词","中文歌词","英文歌词","lyrics","lyric"}
STYLE_NAMES = {"style","styles","风格","风格说明","编曲说明","制作风格"}
RESULT_NAMES = {"生成结果","生成页面","生成截图","结果截图","render result","generation result","output preview"}
TIMED = {"lrc","srt","vtt"}
IMAGE = {"png","jpg","jpeg","webp"}
SHARED = {"users","documents","downloads","desktop","music","pictures","videos","工程项目","文档","下载","音乐","桌面"}
TEXT_LIMIT = 192 * 1024
SONG_RESULT = re.compile(r"/song/[a-z0-9_-]{8,}",re.I)
LYRIC_STEM = re.compile(r"(?:[a-z]{2,3}|[\u3400-\u9fff]{0,3})歌词(?:[-_ （(].*)?$|lyrics?(?:[-_ (].*)?$",re.I)
LRC_TIME = re.compile(r"\[(?:\d{1,3}:\d{2}(?:[.:]\d{1,3})?)\]")
CUE_TIME = re.compile(r"^(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3}\s+-->\s+(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3}")


def read_text(path):
    if not can_read(path):
        return ""
    try:
        with open(path,"rb") as stream:
            data = stream.read(TEXT_LIMIT+1)
        if len(data)>TEXT_LIMIT:
            return ""
        enc = "utf-16" if data.startswith((b"\xfe\xff",b"\xff\xfe")) else "utf-8-sig"
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            text = data.decode("gb18030")
        return "" if "\0" in text else text
    except (OSError,UnicodeError):
        return ""


def text_key(text):
    return "".join(ch for ch in unicodedata.normalize("NFKC",text).casefold() if ch.isalnum())


def shingles(text):
    clean = text_key("\n".join(line for line in text.splitlines() if not line.lstrip().startswith(("[","#"))))
    return {clean[i:i+5] for i in range(len(clean)-4)}


def shared_text(a,b,minimum):
    short = min(len(a),len(b))
    return short>=30 and len(a & b)>=max(25,minimum*short)


def timed_lines(text,extension):
    lines = []
    starts = set()
    cue = False
    for raw in text.splitlines():
        line = raw.strip()
        if extension=="lrc":
            timing = LRC_TIME.match(line)
            if not timing:
                continue
            starts.add(timing.group())
            line = LRC_TIME.sub("",line)
        elif CUE_TIME.match(line):
            cue = True
            starts.add(line.split("-->",1)[0].strip())
            continue
        elif not line or line.isdecimal():
            if not line:
                cue = False
            continue
        elif not cue:
            continue
        line = re.sub("<[^>]{1,80}>","",line)
        if line:
            lines.append(line)
    return list(dict.fromkeys(lines)) if len(starts)>=3 else []


def music_note(text):
    if text.lstrip().startswith("{"):
        try:
            data = json.loads(text)
        except (ValueError,RecursionError):
            return False
        results = data.get("results") if isinstance(data,dict) else None
        return isinstance(results,list) and any(isinstance(r,dict) and isinstance(r.get("song"),str)
            and r.get("duration") and SONG_RESULT.search(r["song"]) for r in results)
    return bool(SONG_RESULT.search(text) and re.search(r"(?m)^\s*#\s+\S",text))


@dataclass(frozen=True)
class Entry:
    path: str
    extension: str
    modified: str

    @property
    def stem(self):
        return Path(self.path).stem.casefold()


def discover_creative(raw, eligible, projects, anonymous, timestamp):
    project_rows, members = [], []
    known_dirs = {ntpath.normcase(anchor if kind in {"代码项目","手动项目"} else ntpath.dirname(anchor))
                  for _,_,kind,anchor,_ in projects}
    source_dirs = {ntpath.normcase(anchor) for _,_,kind,anchor,_ in projects if kind=="代码项目"}
    def usable(folder):
        key = ntpath.normcase(folder)
        return (ntpath.basename(key) not in SHARED | {""} and key not in known_dirs and
                not any(str(parent) in source_dirs for parent in Path(key).parents))

    @lru_cache(maxsize=128)
    def entries(folder):
        prefix = ntpath.join(folder,"")
        rows = raw.execute("""SELECT path,extension,area,modified FROM files
            WHERE path COLLATE NOCASE>=? AND path COLLATE NOCASE<? AND instr(substr(path,?),char(92))=0""",
            (prefix,prefix[:-1]+"]",len(prefix)+1))
        return [Entry(p,e.lower(),m) for p,e,area,m in rows if eligible(p,area) and os.path.isfile(p)]

    text = lru_cache(maxsize=48)(read_text)
    def lyrics(files):
        return [e for e in files if e.extension=="txt" and LYRIC_STEM.fullmatch(e.stem) and len(shingles(text(e.path)))>=30]

    def add(root, by_path, reason):
        if not by_path:
            return
        pid = "创作|"+ntpath.normcase(root)
        project_rows.append((pid,ntpath.basename(root),"创作项目",root,max(e.modified for e in by_path)))
        members.append((pid,ntpath.normcase(root),root,"root",reason,"",1))
        members.extend((pid,ntpath.normcase(e.path),e.path,role,why,source,1)
                       for e,(role,why,source) in by_path.items())

    names = sorted({n+"."+ext for n in NOTE_NAMES for ext in ("md","json","txt")} | {n+".txt" for n in LYRIC_NAMES})
    rows = raw.execute("SELECT path,area FROM files WHERE name COLLATE NOCASE IN ("+",".join("?" for _ in names)+")",names)
    folders = {ntpath.dirname(p) for p,area in rows if eligible(p,area)}
    records = {}
    for folder in sorted(folders):
        if not usable(folder):
            continue
        files = entries(folder)
        lyric = lyrics(files)
        style = [e for e in files if e.extension=="txt" and e.stem in STYLE_NAMES and text(e.path).strip()]
        if not lyric or not style:
            continue
        notes = [e for e in files if e.extension in {"md","json","txt"} and e.stem in NOTE_NAMES and music_note(text(e.path))]
        records[folder] = (lyric,style,notes)

    sets = defaultdict(dict)
    roots = {}
    parent_evidence = {}
    lyric_signatures = {e.path:shingles(text(e.path)) for lyric,_,_ in records.values() for e in lyric}
    for folder in sorted(records,key=lambda p:p.count(ntpath.sep)):
        roots[folder] = folder
        parent = ntpath.dirname(folder)
        if parent in records:
            for a in records[folder][0]:
                match = next((b for b in records[parent][0]
                    if shared_text(lyric_signatures[a.path],lyric_signatures[b.path],0.42)),None)
                if match:
                    roots[folder] = roots[parent]
                    parent_evidence[folder] = match.path
                    parent_evidence.setdefault(parent,a.path)
                    break
    logged_roots = {roots[folder] for folder,(_,_,notes) in records.items() if notes}
    for folder,(lyric,style,notes) in records.items():
        root = roots[folder]
        if root not in logged_roots:
            continue
        links = sets[root]
        source = notes[0].path if notes else parent_evidence[folder]
        for e in notes:
            links[e] = ("reference","本地创作记录含歌曲生成结果，同目录有歌词和风格稿",lyric[0].path)
        for e in lyric+style:
            why = "与创作记录同版的歌词或风格稿" if notes else "相邻版本的歌词有连续相同文本，并有配套风格稿"
            links[e] = ("reference",why,source)
        for e in entries(folder):
            if e.extension not in IMAGE:
                continue
            if notes and e.stem in RESULT_NAMES:
                links[e] = ("reference","创作记录所在版本的生成结果图",source)
            elif notes and anonymous.fullmatch(text_key(e.stem)):
                times = [timestamp(s) for s in (e.modified,notes[0].modified)]
                if None not in times and abs(times[0]-times[1])<=48*3600:
                    links[e] = ("folder","与创作记录在同一目录且两天内修改，图片归属待确认",source)
    for root,links in sets.items():
        add(root,links,"由歌曲生成记录、歌词与风格稿识别；相关版本按原目录保留")

    timed_folders = defaultdict(list)
    for p,extension,area,modified in raw.execute("SELECT path,extension,area,modified FROM files WHERE extension IN ('lrc','srt','vtt')"):
        if eligible(p,area):
            timed_folders[ntpath.dirname(p)].append(Entry(p,extension,modified))
    for folder,cues in timed_folders.items():
        if folder in sets or not usable(folder):
            continue
        docs = [e for e in entries(folder) if e.extension=="txt"]
        if not docs:
            continue
        pairs = {}
        for cue in cues:
            lines = timed_lines(text(cue.path),cue.extension)
            if len(lines)<3:
                continue
            line_keys = [text_key(line) for line in lines]
            fragments = shingles("\n".join(lines))
            for doc in docs:
                body = text(doc.path)
                normalized = text_key(body)
                matching = list(dict.fromkeys(k for k in line_keys if len(k)>=4 and k in normalized))
                if len(matching)<3:
                    continue
                # Interleaved translations break adjacency between otherwise identical lines.
                body_fragments = shingles(body)
                matched_fragments = shingles("\n".join(matching))
                if len(matched_fragments & body_fragments)>=max(30,0.65*min(len(body_fragments),len(fragments))):
                    pairs.setdefault(cue,set()).add(doc)
        if not pairs:
            continue
        # A folder holding separate programmes is not itself one creative project.
        connected = {next(iter(pairs))}
        for _ in pairs:
            texts = set.union(*(pairs[c] for c in connected))
            more = {c for c,documents in pairs.items() if documents & texts}
            if more==connected:
                break
            connected = more
        if len(connected)!=len(pairs):
            continue
        links = {}
        for cue,documents in pairs.items():
            links[cue] = ("reference","时间轴的多行台词与同目录原文相符",min(d.path for d in documents))
            for doc in documents:
                links.setdefault(doc,("reference","原文与时间轴的多行台词相符",cue.path))
        add(folder,links,"同一目录里的原文与字幕有多行台词吻合")
    return project_rows,members
