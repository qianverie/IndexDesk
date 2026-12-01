"""Recover artwork families in mixed folders and read explicit local production records."""
import json
import ntpath
import os
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from creative_projects import Entry, read_text
from workflow_artwork import saved_artwork

PICTURES = {"png","jpg","jpeg","webp","tif","tiff","bmp"}
NOTE_SUFFIX = re.compile(r"(?:^|[ _.-]+)(?:prompts?|提示词|创作说明|制作说明|art brief)$",re.I)
NOTE_NAMES = {"创作记录","制作记录","设计记录","创作说明","art brief","production notes","production record"}
SEPARATORS = r"[-_ .·–—]+"
ART_ROLE = r"(?:专辑封面|封面|海报|插画|立绘|概念图|分镜|album[ _-]cover|cover(?: art)?|poster|illustration|artwork|storyboard)"
ART_PREFIX = re.compile("^"+ART_ROLE+SEPARATORS,re.I)
ART_FOLDER = re.compile(r"(?:封面|海报|插画|立绘|概念图|分镜|(?:^|[ _-])(?:covers?|posters?|illustrations?|artworks?|storyboards?|concept art|key art|album art)(?:$|[ _-]))",re.I)
REVISION = re.compile(SEPARATORS+r"(?:v(?:er(?:sion)?)?|rev(?:ision)?|r)\s*\d{1,4}(?:\.\d{1,3})*$",re.I)
VARIANT = re.compile(r"[-_·–—]\s*(?:[^-_·–—]{0,18}(?:版|初稿|定稿|终稿|修订稿)|final|draft(?:\s*\d+)?|revision\s*\d+)\s*$",re.I)
WEAK_VARIANT = re.compile(r"[-_·–—][^-_·–—]{0,16}(?:封面|配色|草图|色稿|sketch|study)$",re.I)
GENERIC = {"cover","art","artwork","poster","image","logo","icon","banner","avatar","background","button","preview","sample","test","scene","temp","draft","final","export","output","design","untitled","illustration","封面","海报","立绘","草图","示例","图片","未命名","设计","背景","头像","素材"}
TITLE_KEYS = {"作品名","作品名称","项目名","项目名称","标题","title","project","work title"}
FILE_KEYS = {"参考图","参考素材","参考文件","sources","references","reference","source","inputs","input",
             "输出","输出图","输出文件","成品","outputs","output","exports","export","deliverables"}


def folded(value):
    return " ".join(unicodedata.normalize("NFKC",value).casefold().split())


def artwork_name(stem,anonymous):
    stem = unicodedata.normalize("NFKC",stem).strip()
    base = ART_PREFIX.sub("",stem)
    explicit_role = base!=stem
    version = REVISION.search(base) or VARIANT.search(base)
    if version:
        base = base[:version.start()].strip()
    key = folded(base)
    plain = re.sub(r"[\W_]","",key)
    if (len(plain)<2 or key in GENERIC or plain in GENERIC or anonymous.fullmatch(plain)
            or re.fullmatch(r"[0-9a-f]{12,}|(?:icon|image|logo|asset|img|cover|file)\d+",plain)
            or (len(plain)<4 and plain.isascii())):
        return None
    return base,bool(version),explicit_role


def record(path):
    text = read_text(path).strip()
    if not text:
        return None
    title,refs = "",[]
    if text.startswith(("{","[")):
        try:
            data = json.loads(text)
        except (ValueError,RecursionError):
            return None
        if not isinstance(data,dict):
            return None
        fields = data.items()
    else:
        fields = (match.groups() for line in text.splitlines()
                  if (match:=re.fullmatch(r"\s*(?:[-*]\s+)?([^：:]{1,20})[：:]\s*(.+?)\s*",line)))
    for label,value in fields:
        key = folded(label)
        if key in TITLE_KEYS and isinstance(value,str) and 0<len(value.strip())<=120:
            title = value.strip()
        elif key in FILE_KEYS:
            for item in value if isinstance(value,list) else (value,):
                if isinstance(item,dict):
                    item = item.get("path")
                if isinstance(item,str) and 0<len(item)<=2048:
                    refs.append((item.strip().strip("`"),label))
    return title,refs


def discover_artwork(raw,eligible,projects,anonymous,resolve_reference,previous_links,cache,updates):
    folders = set()
    occupied = {ntpath.normcase(anchor) for _,_,kind,anchor,_ in projects if kind in {"创作项目","代码项目"}}
    seed_rows = raw.execute("""SELECT path,extension,area FROM files WHERE
        (extension IN ('txt','md','json') AND (lower(name) LIKE '%prompt%' OR lower(name) LIKE '%brief%'
            OR lower(name) LIKE 'production %' OR name LIKE '%提示词%' OR name LIKE '%记录%' OR name LIKE '%说明%'))
        OR (extension IN ('png','jpg','jpeg','webp','tif','tiff','bmp') AND
            (lower(name) GLOB '*v[0-9]*' OR lower(name) GLOB '*r[0-9]*' OR lower(name) LIKE '%rev%'
            OR lower(name) LIKE '%draft%' OR lower(name) LIKE '%final%' OR name LIKE '%版.%' OR name LIKE '%稿.%'))""")
    for path,extension,area in seed_rows:
        if not eligible(path,area):
            continue
        p = Path(path)
        note = NOTE_SUFFIX.search(p.stem) or folded(p.stem) in NOTE_NAMES
        if not (note or (extension in PICTURES and (REVISION.search(p.stem) or VARIANT.search(p.stem)))):
            continue
        if not any(ntpath.normcase(d) in occupied for d in p.parents):
            folders.add(str(p.parent))
    workflows = {}
    for path,title,sources in saved_artwork(raw,eligible,previous_links,cache,updates):
        workflows[path] = title,sources
        folders.add(ntpath.dirname(path))
    projects_out,members = [],[]
    for folder in sorted(folders):
        prefix = ntpath.join(folder,"")
        rows = raw.execute("""SELECT path,extension,modified,area FROM files
            WHERE path COLLATE NOCASE>=? AND path COLLATE NOCASE<? AND instr(substr(path,?),char(92))=0""",
            (prefix,prefix[:-1]+"]",len(prefix)+1))
        pictures,notes = [],[]
        for p,e,stamp,area in rows:
            if not eligible(p,area):
                continue
            if e in PICTURES and os.path.isfile(p):
                pictures.append(Entry(p,e,stamp))
            elif e in {"txt","md","json"} and (NOTE_SUFFIX.search(Path(p).stem) or folded(Path(p).stem) in NOTE_NAMES):
                notes.append(Entry(p,e,stamp))
        by_stem = defaultdict(list)
        series = defaultdict(list)
        titles = {}
        for image in pictures:
            stem = Path(image.path).stem
            by_stem[folded(stem)].append(image)
            design = workflows[image.path][0] if image.path in workflows else stem
            name = artwork_name(design,anonymous)
            if name:
                title,revision,art_role = name
                key = folded(title)
                titles.setdefault(key,title)
                series[key].append((image,revision,art_role,folded(design)))
        links = defaultdict(dict)
        extra_evidence = defaultdict(list)
        for note in notes:
            parsed = record(note.path)
            if parsed is None:
                continue
            title,refs = parsed
            stem = NOTE_SUFFIX.sub("",Path(note.path).stem).strip()
            same_name = by_stem.get(folded(stem),[]) if stem else []
            named = artwork_name(title or stem,anonymous)
            if not named or (not same_name and not (title and refs)):
                continue
            inferred = artwork_name(stem,anonymous)
            if title and inferred and folded(inferred[0])!=folded(title):
                same_name = []
            title = title or named[0]
            key = folded(title)
            note_links = {}
            for image in same_name:
                note_links[image.path] = ("reference","图片与同目录的创作说明具有相同作品名和版本名",note.path,1)
            for value,label in refs:
                target = resolve_reference(note.path,value,uri=value.lower().startswith("file:"))
                if not target or Path(target).suffix[1:].lower() not in PICTURES:
                    continue
                row = raw.execute("SELECT path,area FROM files WHERE path=? COLLATE NOCASE",(target,)).fetchone()
                if row and eligible(row[0],row[1]) and os.path.isfile(row[0]):
                    target = row[0]
                    present = 1
                elif (ntpath.normcase(note.path),ntpath.normcase(target)) in previous_links and eligible(target,""):
                    present = int(os.path.isfile(target))
                else:
                    continue
                note_links[target] = ("reference","创作记录明确列出本地文件 · "+label,note.path,present)
            if note_links:
                titles.setdefault(key,title)
                evidence = next(iter(note_links))
                extra_evidence[key].extend((path,*links[key][path]) for path in note_links if path in links[key])
                links[key].update(note_links)
                links[key][note.path] = ("reference","作品的配套创作记录",evidence,1)
        for key,group in series.items():
            stems = {stem for _,_,_,stem in group}
            if len(stems)<2 or not any(rev for _,rev,_,_ in group):
                continue
            art_scope = any(role for _,_,role,_ in group) or bool(ART_FOLDER.search(ntpath.basename(folder)))
            if not (art_scope or key in links or (len(stems)>=3 and any(not rev for _,rev,_,_ in group))):
                continue
            for image,_,_,stem in group:
                partner = next(e for e,_,_,other_stem in group if other_stem!=stem)
                why = "生成记录的保存名称标明作品及版本" if image.path in workflows else "同一作品的原图或明确命名的不同版本"
                links[key].setdefault(image.path,("reference",why,partner.path,1))
        for image in pictures:
            info = workflows.get(image.path)
            if not info or not info[1]:
                continue
            title,sources = info
            owners = [key for key,files in links.items() if image.path in files]
            if not owners:
                # The same export preset can save entirely unrelated work on two runs.
                key = "PNG|"+ntpath.normcase(image.path)
                titles[key] = title if title and folded(title) not in GENERIC|{"comfyui"} else Path(image.path).stem
                links[key][image.path] = ("reference","图中保存的工作流记录了本次输出和输入素材",next(iter(sources)),1)
                owners = [key]
            for key in owners:
                for path,present in sources.items():
                    if path in links[key]:
                        extra_evidence[key].append((path,*links[key][path]))
                    links[key][path] = ("reference","该图的保存步骤实际使用了这份输入素材",image.path,present)
        for key,files in links.items():
            if not files:
                continue
            for image in pictures:
                if image.path in files:
                    continue
                stem = ART_PREFIX.sub("",Path(image.path).stem)
                hint = WEAK_VARIANT.search(stem)
                if hint and folded(stem[:hint.start()])==key:
                    files[image.path] = ("suggested","同目录中作品名前缀相同，需确认这张图的用途",next(iter(files)),1)
            pid = "美术|"+ntpath.normcase(folder)+"|"+key
            modified = max((e.modified for e in [*notes,*pictures] if e.path in files),default="")
            title = titles[key]
            if key.startswith("PNG|") and any(other!=key and folded(titles[other])==folded(title) for other in links):
                title += " · "+ntpath.basename(next(iter(files)))
            projects_out.append((pid,title,"创作项目",folder,modified))
            members.append((pid,ntpath.normcase(folder),folder,"root","作品所在目录；只收录有对应作品线索的文件","",1))
            for path,(role,reason,source,present) in files.items():
                members.append((pid,ntpath.normcase(path),path,role,reason,source,present))
            for path,role,reason,source,present in extra_evidence[key]:
                members.append((pid,ntpath.normcase(path),path,role,reason,source,present))
    return projects_out,members
