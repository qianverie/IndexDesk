"""Read-only discovery and explanations for the organizer's inboxes."""
from collections import defaultdict
from contextlib import closing, contextmanager, ExitStack
from datetime import datetime, timedelta
import hashlib
import json
import ntpath
import os
from pathlib import Path
import re
import time
import unicodedata

from library import FILE_TYPES, shell_folder
from cleanup import identity, metadata_handle
from organizer_win32 import locked_directories
from mutation_policy import PROJECT_DESCRIPTORS, name_allowed, path_allowed
from organizer_fs import full_digest, physical, safe_directory, sample, stamp
from projects import ENGINEERING, MODELS, check_project_root

PROJECT_EXT = ENGINEERING | MODELS | {"psb","fbx","ai","fig"} | {ext[1:] for ext in PROJECT_DESCRIPTORS}
ASSET_KINDS = {"图片","视频","音频","文档"}
VERSION = re.compile(r"(?:[\s_.-]+(?:v(?:er)?[._-]?\d+(?:\.\d+)*|final\d*|最终版?\d*|副本\d*)|[\s_-]*[（(]\d+[）)])+$", re.I)
SAFE_NAME = re.compile(r'^[^<>:"/\\|?*\x00-\x1f]{1,96}$')


def defaults():
    return {"inboxes":[str(shell_folder("Desktop", Path.home()/"Desktop")),
                       str(shell_folder("{374DE290-123F-4565-9164-39C4925E467B}", Path.home()/"Downloads"))],
            "archive":str(shell_folder("Personal", Path.home()/"Documents")/"IndexDesk整理"),
            "days":7, "installerDays":7, "installerExtensions":["exe","msi","msix","msixbundle"],
            "layout":"flat", "projectKeywords":{}, "customInbox":"", "destinations":{},
            "assetDirectory":"_assets", "exclude":[], "excludeExtensions":[], "mapping":{}}


def workspace_sources(config):
    desktop, downloads = defaults()["inboxes"]
    return {"desktop": desktop, "downloads": downloads,
            "documents": str(shell_folder("Personal", Path.home() / "Documents")),
            "pictures": str(shell_folder("My Pictures", Path.home() / "Pictures")),
            "custom": config["customInbox"]}


def local_path(value):
    if not isinstance(value,str) or not re.match(r"^[a-zA-Z]:[\\/]", value) or "\0" in value:
        raise ValueError("请选择本机磁盘上的绝对目录")
    path = Path(os.path.normpath(value))
    if path == Path(path.anchor) or any(":" in x or x.endswith((" ", ".")) for x in path.parts[1:]):
        raise ValueError("请选择具体的本机目录")
    return path


def protected_directory(path, *, project=None):
    return not path_allowed(path,file=False,project=project)


def configured_folders(config):
    folders = {("inbox", p) for p in config["inboxes"]}
    folders.add(("archive", config["archive"]))
    if config["customInbox"]:
        folders.add(("custom", config["customInbox"]))
    folders.update(("destination:" + route, p) for route, p in config["destinations"].items())
    return folders


def validate(config):
    """Validate stored values without inspecting the current contents of dormant folders."""
    if not isinstance(config,dict) or not isinstance(config.get("inboxes"),list) or not 1 <= len(config["inboxes"]) <= 32:
        raise ValueError("请指定 1 至 32 个收件箱目录")
    out = defaults()
    inboxes = list(dict.fromkeys(local_path(p) for p in config["inboxes"]))
    archive = local_path(config["archive"])
    if any(archive == root or archive.is_relative_to(root) or root.is_relative_to(archive) for root in inboxes):
        raise ValueError("归档目录和收件箱不能互相包含")
    days = config.get("days",7)
    installer_days = config.get("installerDays",out["installerDays"])
    if any(type(value) is not int or not 0 <= value <= 3650 for value in (days,installer_days)):
        raise ValueError("等待天数应在 0 到 3650 之间")
    asset_dir=config.get("assetDirectory",out["assetDirectory"])
    if not isinstance(asset_dir,str) or not SAFE_NAME.fullmatch(asset_dir) or not name_allowed(asset_dir):
        raise ValueError("项目素材目录应为单层普通目录名")
    exclude = config.get("exclude",[])
    extensions = config.get("excludeExtensions",[])
    installers = config.get("installerExtensions",out["installerExtensions"])
    mapping = config.get("mapping",{})
    if not isinstance(exclude,list) or not isinstance(extensions,list) or not isinstance(mapping,dict):
        raise ValueError("排除目录、扩展名或分类映射格式错误")
    if not isinstance(installers,list) or any(not isinstance(s,str) or not re.fullmatch(r"\.?[\w-]{1,32}",s)
                                             for s in (*extensions,*installers)):
        raise ValueError("排除后缀格式错误")
    for kind,name in mapping.items():
        if kind not in set(FILE_TYPES.values())|{"安装包"} or not isinstance(name,str) or not SAFE_NAME.fullmatch(name) or not name_allowed(name):
            raise ValueError("归档分类只能映射到普通目录名称")
    layout = config.get("layout", "flat")
    keywords = config.get("projectKeywords", {})
    if layout not in ("flat", "month") or not isinstance(keywords, dict):
        raise ValueError("请核对归档层级和项目名称")
    for name, words in keywords.items():
        if not SAFE_NAME.fullmatch(name) or not name_allowed(name) or not isinstance(words, list):
            raise ValueError("项目名称应为普通单层目录名")
        if any(not isinstance(word, str) or not word.strip() for word in words):
            raise ValueError("关键词不能为空")
    custom = config.get("customInbox", "")
    destinations = config.get("destinations", {})
    if not isinstance(destinations, dict):
        raise ValueError("单组目标格式错误")
    for value in [*destinations.values(), *([custom] if custom else [])]:
        local_path(value)
    out.update(layout=layout, projectKeywords=keywords, customInbox=custom, destinations=destinations)
    out.update(inboxes=list(map(str,inboxes)), archive=str(archive), days=days, exclude=[str(local_path(p)) for p in exclude],
               installerDays=installer_days, installerExtensions=sorted({s.lower().lstrip(".") for s in installers}),
               assetDirectory=asset_dir,excludeExtensions=sorted({s.lower().lstrip(".") for s in extensions}), mapping=mapping)
    return out


def key(*parts):
    return hashlib.sha256(json.dumps(parts,ensure_ascii=True,sort_keys=True).encode()).hexdigest()


def kind_of(path):
    ext = path.suffix.lower()[1:]
    if ext in PROJECT_EXT:
        return ""
    return FILE_TYPES.get(ext,"")


def is_installer(path,config):
    return path.suffix.casefold()[1:] in config["installerExtensions"]


def check_dedicated_folder(project, anchor, projects, config):
    root = anchor.parent
    name = root.name.casefold()
    if (anchor.suffix.lower()[1:] not in ENGINEERING or not path_allowed(anchor)
            or name not in {anchor.stem.casefold(), project["title"].casefold()}):
        raise ValueError("无法确认工程文件所在目录为专属目录")
    with closing(projects.connect()) as db:
        anchors = {Path(r[0]) for r in db.execute(
            "SELECT path FROM member WHERE project_id=? AND role='anchor' AND present=1", (project["id"],))}
        if anchor not in anchors:
            raise ValueError("工程文件已不再是该项目的锚点")
        for (other,) in db.execute("SELECT anchor FROM project WHERE id<>? AND anchor<>''", (project["id"],)):
            other_path = Path(other)
            if other_path.is_relative_to(root) or root.is_relative_to(other_path):
                raise ValueError("此目录与其他工程共用")
    # A new engineering file may precede the catalog notification.
    with os.scandir(physical(root)) as entries:
        for entry in entries:
            path = root / entry.name
            if path.suffix.lower()[1:] in PROJECT_EXT and path not in anchors:
                raise ValueError("此目录包含未确认归属的工程文件")


@contextmanager
def asset_destination(project, config, projects):
    anchor = local_path(project["anchor"])
    inferred = project["kind"] == "候选项目"
    root = anchor.parent if inferred else anchor
    target = root / config["assetDirectory"]
    with ExitStack() as held:
        held.enter_context(locked_directories(root))
        with closing(projects.connect()) as db:
            check_project_root(db, project["id"], root, [*config["inboxes"], *defaults()["inboxes"]])
        anchor_record = None
        if inferred:
            check_dedicated_folder(project, anchor, projects, config)
            handle = held.enter_context(metadata_handle(anchor, reserve_name=True, add_member=1))
            anchor_record = {"path":str(anchor), "signature":identity(handle)[0]}
        safe_directory(target)
        if (protected_directory(target, project=None if inferred else root)
                or any(target.is_relative_to(Path(p)) for p in config["exclude"])):
            raise ValueError("工程素材目录已受保护或不可用")
        target_id = None
        if physical(target).exists():
            handle = held.enter_context(metadata_handle(target, directory=True, reserve_name=True, add_member=0x20))
            target_id = identity(handle, directory=True)[0][0]
        with metadata_handle(root, directory=True) as handle:
            yield root, target, identity(handle, directory=True)[0][0], anchor_record, target_id


def locations(source, root):
    if source:
        try:
            indexed = source.inbox_files(root)
            # A fresh download can precede the index notification. Enumerate only these direct children.
            with os.scandir(physical(root)) as entries:
                local = {root/e.name for e in entries if e.is_file(follow_symlinks=False)}
            return sorted(local, key=str), "Everything" if set(indexed)==local else "Everything + 本机核对"
        except (OSError, ValueError, RuntimeError, TimeoutError):
            pass
    with os.scandir(physical(root)) as entries:
        return [root/e.name for e in entries if e.is_file(follow_symlinks=False)], "本机目录"


def moment(value):
    try:
        return datetime.fromisoformat(value.replace("Z","+00:00")).timestamp()
    except (ValueError,TypeError,AttributeError,OverflowError,OSError):
        return 0


def archive_month(modified_ns):
    seconds = modified_ns // 1_000_000_000
    try:
        date = datetime.fromtimestamp(seconds)
    except (OSError, OverflowError, ValueError):
        # Windows localtime rejects pre-epoch dates. Use their UTC month.
        try:
            date = datetime(1970, 1, 1) + timedelta(seconds=seconds)
        except OverflowError:
            return ""
    return f"{date.year:04d}-{date.month:02d}"


def relations(projects, paths):
    owners, hints = {}, defaultdict(list)
    if projects is None:
        return owners,hints,[],set()
    active = list(projects.list())
    eligible = [p for p in active if moment(p["modified"]) >= time.time()-14*86400]
    excluded = set()
    with closing(projects.connect()) as db:
        for start in range(0,len(paths),350):
            segment = [ntpath.normcase(str(p)) for p in paths[start:start+350]]
            owners.update(projects.owners_for_files(segment))
            args = ",".join("?" for _ in segment)
            for row in db.execute(f"""SELECT m.key,m.project_id,m.role,m.evidence,d.value,p.title
                FROM member m JOIN visible_project p ON p.id=m.project_id
                LEFT JOIN decision d ON d.project_id=m.project_id AND d.key=m.key
                WHERE m.key IN ({args}) AND m.present=1""",segment):
                if row["value"]=="excluded":
                    excluded.add((row["key"],row["project_id"]))
                elif row["role"] in {"ocr","metadata","visual","copy","folder"}:
                    hints[row["key"]].append((row["project_id"],row["title"],row["evidence"] or "工程素材关联"))
    return owners,hints,eligible,excluded


def project_roots(projects, directories):
    dirs={str(p) for p in directories}
    if not projects or not dirs:return set()
    with closing(projects.connect()) as db:
        return {Path(row[0]) for row in db.execute("SELECT DISTINCT anchor FROM project WHERE anchor COLLATE NOCASE IN ("+
                ",".join("?" for _ in dirs)+")",tuple(dirs))}


def suggestions(files, projects, config, duplicates):
    paths = list(files)
    owners,hints,active,excluded = relations(projects,paths)
    active_by_id={p["id"]:p for p in active}
    asset_targets={}
    roots=project_roots(projects,{parent for root in {p.parent for p in paths} for parent in (root,*root.parents)})
    pending, groups, guarded, waiting = {}, {}, 0, 0
    def add(action, title, dest, p, reason, **extra):
        row = {"path":str(p),"sig":files[p],"name":p.name,"size":files[p][2],"reason":reason,
               "action":action,"dest":str(dest),**extra}
        row["id"] = key(row)
        group = groups.setdefault(key(action,title,str(p.parent),str(dest)),
                                  {"title":title,"action":action,"source":str(p.parent),"dest":str(dest),"items":[]})
        group["items"].append(row)

    for p in paths:
        folded = ntpath.normcase(str(p))
        if folded in owners:
            guarded += 1
            continue
        inside_project=any(parent in roots for parent in p.parents)
        if is_installer(p,config):
            if inside_project or any(k==folded for k,_ in excluded):
                guarded+=1
            elif files[p][3]/1e9 <= time.time()-config["installerDays"]*86400:
                add("installer","建议移入回收站","",p,"安装包已超过等待期，确认后移入 Windows 回收站")
            else:
                waiting+=1
            continue
        choices = hints.get(folded,[])
        if not choices:
            stem = unicodedata.normalize("NFKC",p.stem).casefold()
            for project in active:
                name = project["title"].casefold()
                if len(name)>=3 and name in stem:
                    choices.append((project["id"],project["title"],"文件名含项目名称"))
            if not choices and kind_of(p) in {"图片","视频","音频"}:
                nearby=[q for q in active if abs(moment(q["modified"])-files[p][3]/1e9)<1800]
                if len(nearby)==1:
                    q=nearby[0]
                    choices=[(q["id"],q["title"],"与项目在半小时内修改，归属待确认")]
        choices = list({pid:(pid,title,reason) for pid,title,reason in choices if (folded,pid) not in excluded}.values())
        if choices:
            for pid,title,reason in choices:
                if not inside_project and pid in active_by_id and kind_of(p) in ASSET_KINDS:
                    if pid not in asset_targets:
                        try:
                            with asset_destination(active_by_id[pid],config,projects) as target:
                                asset_targets[pid]=target
                        except (OSError,ValueError):
                            asset_targets[pid]=None
                    target=asset_targets[pid]
                    if target and not p.is_relative_to(target[0]):
                        root,dest,root_id,anchor_record,target_id=target
                        add("asset","归位到 "+title,dest,p,reason,project=pid,projectRoot=str(root),projectRootId=root_id,
                            assetDirectoryId=target_id, assetDirectoryMissing=target_id is None,
                            **({"projectAnchor":anchor_record} if anchor_record else {}))
                        continue
                add("link","关联到 "+title,title,p,reason,project=pid)
        elif inside_project:
            guarded+=1
        elif files[p][3]/1e9 <= time.time()-config["days"]*86400 and not any(k==folded for k,_ in excluded):
            pending[p]=files[p]
        elif any(k==folded for k,_ in excluded):
            guarded+=1
        else:
            waiting+=1

    if duplicates:
        sizes=defaultdict(list)
        for p,sig in pending.items():
            if sig[2]>0:sizes[sig[2]].append(p)
        for equal_size in sizes.values():
            if len(equal_size)<2:continue
            samples=defaultdict(list)
            for p in equal_size:
                try:samples[sample(p)].append(p)
                except OSError:continue
            for candidates in samples.values():
                if len(candidates)<2:continue
                digests=defaultdict(list)
                for p in candidates:
                    try:digests[full_digest(p)].append(p)
                    except (ValueError,OSError):continue
                for digest,identical in digests.items():
                    if len(identical)<2:continue
                    keep,*copies=sorted(identical,key=lambda p:(-files[p][3],str(p).casefold()))
                    for p in copies:
                        add("duplicate","复核相同副本",keep,p,"完整内容和附加数据流一致；保留 "+str(keep),
                            keeper=str(keep),keeperSig=files[keep],digest=digest)
                    for p in identical:pending.pop(p,None)

    versions=defaultdict(list)
    for p in pending:
        base=VERSION.sub("",p.stem).strip().casefold()
        if base:versions[p.parent,base,p.suffix.lower()].append(p)
    for cluster in versions.values():
        if len(cluster)<3 or not any(VERSION.search(p.stem) for p in cluster):continue
        keep,*older=sorted(cluster,key=lambda p:(-files[p][3],str(p).casefold()))
        for p in older:
            add("version","对照「"+VERSION.sub("",keep.stem)+"」的版本",p.parent/"_archive",p,
                "文件名相似；按修改时间保留 "+keep.name+"。请核对内容",keeper=str(keep),keeperSig=files[keep])
        for p in cluster:pending.pop(p,None)
    for p,sig in pending.items():
        category=kind_of(p)
        month=archive_month(sig[3])
        dest=Path(config["archive"])/config["mapping"].get(category,category)/month
        add("archive",category+" · "+month,dest,p,"已超过整理等待期，未找到已知项目归属")
    ordered=[]
    for group in groups.values():
        group["items"].sort(key=lambda row:row["path"].casefold())
        group["id"]=key([row["id"] for row in group["items"]])
        ordered.append(group)
    priority={"asset":0,"link":1,"installer":2,"duplicate":3,"version":4,"archive":5}
    ordered.sort(key=lambda g:(priority[g["action"]],g["title"],g["source"]))
    return ordered,active,guarded,waiting

DESK_TYPES = ("截图", "图片", "文档", "压缩包", "安装包", "音视频", "其他")


def desk_type(path, config):
    kind = kind_of(path)
    if is_installer(path, config) or path.suffix.lower() in {".dmg", ".pkg", ".appx", ".apk"}:
        return "安装包"
    if kind == "图片":
        return "截图" if re.search(r"截图|屏幕快照|屏幕[截擷圖]|screenshot|screen[ _-]?(shot|capture)|snipaste", path.stem, re.I) else "图片"
    if kind in {"文档", "表格", "演示"}:
        return "文档"
    return {"视频":"音视频", "音频":"音视频", "压缩文件":"压缩包"}.get(kind, "其他")


def desk_project_match(path, hints, active_names, keywords):
    candidates = {pid for pid, _, _ in hints if pid in active_names}
    if candidates:
        if len(candidates)==1:
            pid = next(iter(candidates))
            return pid, active_names[pid]
        return None, ""

    stem = path.stem.casefold()
    names = {title for title, words in keywords.items()
             if any(word.casefold() in stem for word in (title, *words))}
    configured = {name.casefold() for name in names}
    candidates = [pid for pid, title in active_names.items()
                  if title.casefold() in stem or title.casefold() in configured]
    # Keep one entry per project ID even when Windows would use the same folder.
    if candidates:
        if len(candidates)==1:
            title = active_names[candidates[0]]
            if configured <= {title.casefold()}:
                return candidates[0], title
        return None, ""
    return None, next(iter(names)) if len(names)==1 else ""


def desk_groups(files, projects, config):
    owners, hints, active, excluded = relations(projects, list(files))
    blocked = {path for path, _ in excluded} | set(owners)
    roots = project_roots(projects, {parent for path in files for parent in path.parents})
    active_names = {p["id"]:p["title"] for p in active}
    # Compare effective destinations across active IDs, even across separate inbox scans.
    destination_owners = defaultdict(set)
    archive = Path(config["archive"])
    for pid, title in active_names.items():
        if name_allowed(title) and SAFE_NAME.fullmatch(title):
            default = str(archive / "项目" / title)
            dest = config["destinations"].get(default, default)
            destination_owners[ntpath.normcase(ntpath.normpath(dest)).casefold()].add(pid)
    conflicting_ids = {pid for ids in destination_owners.values() if len(ids)>1 for pid in ids}
    installer_cutoff = time.time() - config["installerDays"] * 86400
    groups = {}
    guarded = waiting = 0
    for path, sig in sorted(files.items()):
        folded = ntpath.normcase(str(path))
        if folded in blocked or any(parent in roots for parent in path.parents):
            guarded += 1
            continue
        if config["days"] and sig[3]/1e9 > time.time()-config["days"]*86400:
            waiting += 1
            continue
        pid, name = (desk_project_match(path, hints[folded], active_names, config["projectKeywords"])
                     if config.get("grouping", "project") == "project" else (None, ""))
        category = desk_type(path, config)
        project = pid not in conflicting_ids and name_allowed(name) and SAFE_NAME.fullmatch(name)
        route = Path("项目") / name if project else Path(category)
        if not project and config["layout"]=="month":
            route /= archive_month(sig[3])
        default = archive / route
        dest = Path(config["destinations"].get(str(default), default))
        title = route.parts[-1] if project else category
        group = groups.setdefault(str(default), {"title":title, "category":"项目" if project else category,
            "route":str(route), "defaultDest":str(default), "dest":str(dest), "source":str(path.parent),
            "action":"archive", "items":[]})
        row = dict(path=str(path), name=path.name, size=sig[2], sig=sig, dest=str(dest),
                   action="archive", reason=str(route), desk=True)
        if pid is not None:
            row["project_id"] = pid
        if group["category"]=="安装包":
            row["canRecycle"] = sig[3]/1e9 <= installer_cutoff
        row["id"] = key(row)
        group["items"].append(row)
    for group in groups.values():
        group["id"] = key([r["id"] for r in group["items"]])
    order = ("项目", *DESK_TYPES)
    return sorted(groups.values(), key=lambda g:(order.index(g["category"]), g["route"])), active, guarded, waiting
