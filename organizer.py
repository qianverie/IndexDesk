"""Local, review-first inbox proposals and recoverable filesystem operations."""
from contextlib import closing, contextmanager, ExitStack
import json
import msvcrt
import os
from pathlib import Path
import sqlite3
from subprocess import TimeoutExpired
import threading
import time
import uuid

from cleanup import file_exists_error, identity, metadata_handle
from mutation_policy import name_allowed, require_path
from organizer_fs import RecycleItemMissing, copy_verified, full_digest, locked_rename, physical, restore_bin, safe_directory, same_volume, stamp, verify_stamp
from organizer_rules import (PROJECT_EXT, asset_destination, configured_folders, defaults, desk_groups,
                             is_installer, key, kind_of, local_path, locations, moment, project_roots,
                             protected_directory, suggestions, validate, workspace_sources)
from organizer_win32 import (READ_CONTROL, create_directory, locked_directories, remove_empty_directory, security,
                             verify_copy_dacl, volume_id)
from windows_shell import recycle

RECYCLE_ACTIONS={"duplicate","installer"}
ARCHIVE_ACTIONS={"archive","version"}


def publication_paths(original):
    yield original
    for number in range(1, 10000):
        yield original.with_name(f"{original.stem} ({number}){original.suffix}")


def marker_exemption(op):
    """Only an explicit directory anchor may exempt its own project markers."""
    if op["action"]=="asset" and not op.get("projectAnchor"):
        return Path(op["projectRoot"])
    return None


def check_folder(path):
    safe_directory(path)
    if protected_directory(path):
        raise ValueError(f"目录受保护：{path}")


def available_groups(groups, notices):
    for group in groups:
        if group["action"] in ARCHIVE_ACTIONS:
            try:
                check_folder(Path(group["dest"]))
            except (OSError, ValueError) as error:
                notices.append(str(error))
                continue
        yield group


class Organizer:
    def __init__(self, data, source=None, projects=None, kept=None):
        self.data = Path(data)
        self.source, self.projects = source, projects
        self.kept = kept or (lambda days:set())
        self.path = self.data/"organizer.sqlite3"
        self.rules = self.data/"organizer-rules.json"
        self.lock = threading.RLock()
        self.proposals = {}
        self.snapshot = None
        self.scan_options = None
        with closing(self.connect()) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS batch (id TEXT PRIMARY KEY, title TEXT, created REAL);
                CREATE TABLE IF NOT EXISTS operation (
                    id TEXT PRIMARY KEY, batch TEXT NOT NULL, item TEXT NOT NULL, record TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS op_by_batch ON operation(batch);
                CREATE INDEX IF NOT EXISTS op_by_item ON operation(item);
                CREATE TABLE IF NOT EXISTS dismissed (id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS asset_directory (
                    batch TEXT, path TEXT COLLATE NOCASE, identity TEXT NOT NULL, PRIMARY KEY(batch,path));
            """)

    def connect(self):
        db = sqlite3.connect(self.path,timeout=8)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def writer(self):
        with self.lock, (self.data/"organizer.lock").open("a+b") as stream:
            stream.seek(0)
            try:msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            except OSError as error:raise ValueError("另一窗口正在处理整理操作") from error
            try:yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)

    def config(self):
        return validate(self.editable_config())

    def editable_config(self):
        try:stored=json.loads(self.rules.read_text("utf-8-sig"))
        except FileNotFoundError:return defaults()
        if not isinstance(stored,dict):
            raise ValueError("整理规则应为 JSON 对象")
        return {**defaults(),**stored}

    def configure(self, config):
        checked=validate(config)
        with self.writer():
            # Revalidate newly selected folders. An edit to layout or keywords may
            # carry unchanged, currently unavailable paths from another inbox.
            try:
                previous = configured_folders(self.config()) if self.rules.exists() else set()
            except (ValueError, KeyError, TypeError):
                previous = set()
            for _, folder in configured_folders(checked) - previous:
                check_folder(Path(folder))
            temp=self.rules.with_suffix(".new")
            with temp.open("w",encoding="utf8") as f:
                json.dump(checked,f,ensure_ascii=False,indent=2)
                f.flush();os.fsync(f.fileno())
            os.replace(temp,self.rules)
            self.snapshot=None
        return checked

    def allowed(self, p, config, checked_root=False):
        roots=[Path(x) for x in config["inboxes"]]
        if p.parent not in roots or (not checked_root and protected_directory(p.parent)) or p.name.startswith((".","~","$")):
            return False
        extension = p.suffix.lower()[1:]
        if extension in PROJECT_EXT:
            return False
        if config.get("desk"):
            if extension in {"torrent","part","crdownload","tmp","sys","dll"}:
                return False
        elif not (kind_of(p) or is_installer(p, config)):
            return False
        if not name_allowed(p.name) or p.suffix[1:].lower() in config["excludeExtensions"]:
            return False
        if any(p.is_relative_to(Path(x)) for x in config["exclude"]):
            return False
        return True

    def desktop_suggestions(self):
        root=Path(defaults()["inboxes"][0])
        config=self.config()
        if root not in map(Path,config["inboxes"]) or protected_directory(root):
            return 0
        safe_directory(root)
        paths,_=locations(None,root)
        kept=self.kept(config["days"])
        torrent={p.stem.casefold() for p in paths if p.suffix.casefold()==".torrent"}
        files={}
        for path in paths:
            if path.stem.casefold() in torrent or not self.allowed(path,config,checked_root=True):
                continue
            if any(parent in kept for parent in (path,*path.parents)):
                continue
            try:files[path]=stamp(path,checked_dir=True)
            except (OSError,ValueError):continue
        groups,*_=suggestions(files,self.projects,config,False)
        with closing(self.connect()) as db:
            ignored={r[0] for r in db.execute("SELECT id FROM dismissed")}
        return len({row["path"] for group in available_groups(groups, [])
                    if group["action"] in ARCHIVE_ACTIONS and group["id"] not in ignored
                    for row in group["items"]})

    def scan(self, duplicates=False, *, source_name=None, days=0, grouping="project"):
        with self.lock:
            self.proposals = {}
            self.snapshot = self.scan_options = None
            files, notices, backends = {}, [], []
            stored_config = defaults()
            try:
                stored_config = self.editable_config()
                config = validate(stored_config)
                stored_key = key(config)
                inboxes=config["inboxes"]
                if source_name is not None:
                    sources = workspace_sources(config)
                    if not sources.get(source_name) or days not in (0, 7) or grouping not in ("type", "project"):
                        raise ValueError("请选择整理源和有效范围")
                    inboxes = [sources[source_name]]
                    # Workspace discovery only reads immediate files. Documents may
                    # contain the archive directory, but never scan inside the archive.
                    if local_path(inboxes[0]).is_relative_to(Path(config["archive"])):
                        raise ValueError("归档目录内不能作为整理源")
                    config = {**config, "inboxes":inboxes, "days":days, "desk":True, "grouping":grouping}
                else:
                    # The legacy scan always uses its configured archive root.
                    check_folder(Path(config["archive"]))
            except (OSError,ValueError) as error:
                # History and undo remain available when a configured directory goes offline.
                notices.append("整理规则暂不可用："+str(error))
                config=defaults()
                stored_key=None
                inboxes=[]
            kept=self.kept(config["days"]) if inboxes else set()
            protected_count=0
            for value in inboxes:
                root=local_path(value)
                try:
                    check_folder(root)
                    if not physical(root).is_dir():
                        raise ValueError("目录不可用或受保护")
                    candidates,mode=locations(None if source_name else self.source,root)
                    backends.append(mode)
                    torrent_names={p.stem.casefold() for p in candidates if p.suffix.casefold()==".torrent"}
                    for path in candidates:
                        if path.parent!=root or path.stem.casefold() in torrent_names or not self.allowed(path,config,checked_root=True):
                            continue
                        if any(parent in kept for parent in (path,*path.parents)):
                            protected_count+=1
                            continue
                        try:files[path]=stamp(path,checked_dir=True)
                        except (ValueError,OSError):continue
                except (ValueError,OSError) as error:
                    notices.append(str(root)+" · "+str(error))
            if source_name:
                groups,active,guarded,waiting=desk_groups(files,self.projects,config)
            else:
                groups,active,guarded,waiting=suggestions(files,self.projects,config,duplicates)
            with closing(self.connect()) as db:
                ignored={r[0] for r in db.execute("SELECT id FROM dismissed")}
            self.proposals={g["id"]:g for g in available_groups(groups, notices) if g["id"] not in ignored}
            self.scan_options=stored_key
            self.scan_scope = ({k:config[k] for k in ("desk","inboxes","days","grouping")}
                               if config.get("desk") else {})
            self.snapshot={"proposals":[self.summary(g) for g in self.proposals.values()],
                           "proposedFiles":len({r["path"] for g in self.proposals.values() for r in g["items"]}),
                           "duplicateBytes":sum(r["size"] for g in self.proposals.values() if g["action"]=="duplicate" for r in g["items"]),
                           "projects":[{k:p[k] for k in ("id","title","anchor","modified","kind")} for p in active],
                           "protected":guarded+protected_count,"waiting":waiting,"scanned":len(files),"sources":list(dict.fromkeys(backends)),
                           "notices":notices,"duplicateScan":bool(duplicates),"history":self.history(),
                           "skipped":len(ignored),"config":stored_config}
            return self.snapshot

    @staticmethod
    def summary(group):
        return {**{k:v for k,v in group.items() if k!="items"},"count":len(group["items"]),
                "bytes":sum(r["size"] for r in group["items"]),
                "preview":[{"id":r["id"],"name":r["name"]} for r in group["items"][:4]]}

    def detail(self, group, reserved=None, selected=None):
        with self.lock:
            current=self.proposals.get(group)
            if not current:raise ValueError("提案已更新，请重新扫描")
            rows = []
            if reserved is None:
                reserved = set()
            for item in current["items"]:
                if selected is not None and item["id"] not in selected:
                    continue
                row = {k:item[k] for k in ("id","name","path","size","reason","canRecycle","project_id") if k in item}
                if item.get("desk"):
                    target = Path(item["dest"]) / item["name"]
                    for candidate in publication_paths(target):
                        if candidate not in reserved and not os.path.lexists(candidate):
                            reserved.add(candidate)
                            target = candidate
                            break
                    else:
                        raise ValueError("无法生成唯一目标文件名")
                    row["target"] = str(target)
                rows.append(row)
            return rows

    def thumbnail_path(self, group, item):
        with self.lock:
            for row in self.proposals.get(group,{}).get("items",[]):
                if row["id"]==item:
                    p=Path(row["path"])
                    if kind_of(p) in {"图片","视频"} and stamp(p)==row["sig"]:
                        return p
            return None

    def dismiss(self, group=None):
        with self.writer(), closing(self.connect()) as db, db:
            if group is None:db.execute("DELETE FROM dismissed")
            elif group in self.proposals:db.execute("INSERT OR IGNORE INTO dismissed VALUES(?)",(group,))
            else:raise ValueError("提案已过期")
            self.snapshot=None

    def save(self, op, state=None):
        if state is not None:op["state"]=state
        if state=="done":op["committed"]=True
        with closing(self.connect()) as db, db:
            db.execute("UPDATE operation SET record=? WHERE id=?",(json.dumps(op,ensure_ascii=False),op["id"]))

    def history(self):
        with closing(self.connect()) as db:
            batches=[]
            for batch in db.execute("SELECT * FROM batch ORDER BY created DESC"):
                ops=[json.loads(row[0]) for row in db.execute("SELECT record FROM operation WHERE batch=? ORDER BY rowid",(batch["id"],))]
                if not ops:continue
                active=any(o["state"] not in {"undone","skipped"} for o in ops)
                batches.append({**dict(batch),"undoable":active,"count":len(ops),
                                "destinations":list(dict.fromkeys(o["dest"] for o in ops
                                    if o["state"]=="done" and o["action"] in ARCHIVE_ACTIONS)),
                                "done":sum(o["state"]=="done" for o in ops),
                                "archivedBytes":sum(o["size"] for o in ops if o["state"]=="done" and o["action"] in ARCHIVE_ACTIONS),
                                "placedBytes":sum(o["size"] for o in ops if o["state"]=="done" and o["action"]=="asset"),
                                "recycledBytes":sum(o["size"] for o in ops if o["state"]=="done" and o["action"] in RECYCLE_ACTIONS),
                                "undone":sum(o["state"]=="undone" or bool(o.get("sourceRestored")) for o in ops),
                                "issues":[{"path":o["path"],"detail":o.get("error") or o.get("undoNotice") or "上次操作中断，可撤销或重试",
                                           "target":o.get("final",""),"temporary":o.get("temporary","")}
                                          for o in ops if o["state"] not in {"done","undone"}]})
            return batches

    def check_item(self, row, config):
        src=Path(row["path"])
        require_path(src)
        kept=self.kept(config["days"])
        if any(parent in kept for parent in (src,*src.parents)):
            raise ValueError("文件已固定、标记保留或近期使用过，保留原位")
        if not self.allowed(src,config) or stamp(src)!=row["sig"]:
            raise ValueError("文件已变化或现在受保护，请重新扫描")
        if row["action"]=="installer" and row["sig"][3]/1e9 > time.time()-config["installerDays"]*86400:
            raise ValueError("安装包尚在等待期，保留原位")
        if physical(src.with_suffix(".torrent")).exists():
            raise ValueError("发现对应种子文件，已跳过")
        if self.projects and self.projects.owners_for_files([str(src)]):
            raise ValueError("该文件已有项目归属，保留原位")
        if self.projects and (row.get("desk") or row["action"] in {"asset","installer"}):
            with closing(self.projects.connect()) as db:
                exclusions=db.execute("""SELECT d.project_id FROM decision d
                    JOIN visible_project p ON p.id=d.project_id
                    JOIN member m ON m.project_id=d.project_id AND m.key=d.key
                    WHERE d.key=? AND d.value='excluded' AND m.present=1""", (os.path.normcase(str(src)),))
                if any(row.get("desk") or row["action"]=="installer" or pid==row["project"] for pid, in exclusions):
                    raise ValueError("文件已在项目中排除，请重新扫描")
        if row["action"]!="link" and project_roots(self.projects,src.parents):
            raise ValueError("该目录已识别为工程，保留内部路径")
        if row["action"] in {"version","duplicate"}:
            keep=Path(row["keeper"])
            if stamp(keep)!=row["keeperSig"] or (row["action"]=="duplicate" and full_digest(keep)!=row["digest"]):
                raise ValueError("保留的版本或副本已变化，请重新比较")
        return src

    def record_directory(self, path, native, op, asset=False):
        raw = bytes.fromhex(native)
        op["dirs"].append([str(path), int.from_bytes(raw[:8],"little"), int.from_bytes(raw[8:],"little")])
        with closing(self.connect()) as db, db:
            if asset:
                db.execute("INSERT INTO asset_directory VALUES(?,?,?)", (op["batch"],str(path),native))
                op["assetDirectoryId"] = native
            db.execute("UPDATE operation SET record=? WHERE id=?", (json.dumps(op,ensure_ascii=False),op["id"]))

    def directory(self, path, op):
        pending=[p for p in [*reversed(path.parents),path] if not physical(p).exists()]
        for p in pending:
            with locked_directories(p.parent):
                try:
                    with create_directory(p) as native:
                        self.record_directory(p, native, op)
                except FileExistsError:pass
        safe_directory(path)

    def link(self, op, remove=False):
        with closing(self.projects.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row=(op["project"],os.path.normcase(op["path"]))
            marker="organizer:"+op["id"]
            if remove:
                db.execute("DELETE FROM member WHERE project_id=? AND key=? AND role='manual' AND source=?",(*row,marker))
            else:
                if not db.execute("SELECT 1 FROM visible_project WHERE id=?",(op["project"],)).fetchone():
                    raise ValueError("项目不可用")
                if db.execute("SELECT 1 FROM decision WHERE project_id=? AND key=? AND value='excluded'",row).fetchone():
                    raise ValueError("该文件已在项目中排除")
                db.execute("INSERT OR IGNORE INTO member VALUES(?,?,?,'manual',?,?,1)",
                           (*row,op["path"],"在整理台确认关联",marker))

    def publish(self,op,source,signature,original):
        project=marker_exemption(op)
        for target in publication_paths(original):
            with locked_directories(target.parent):
                require_path(target,project=project)
                if not op["cross"]:
                    # Hashing can take time; recheck the inbox before moving its original.
                    require_path(source)
                op["final"]=str(target)
                self.save(op,"publishing")
                try:
                    if op["cross"]:
                        locked_rename(source,target,signature,copy_dacl=op["sourceDacl"])
                    else:
                        locked_rename(source,target,signature)
                except OSError as error:
                    if not file_exists_error(error):raise
                else:
                    op["published"]=True
                    self.save(op)
                    return
        raise ValueError("目标目录同名文件过多")

    def copy(self,op,src,tmp,signature,field):
        def record_identity(created):
            op[field]=created
            self.save(op)
            expected_volume = op["sourceVolume" if field=="restoreTemporaryId" else "targetVolume"]
            self.check_volume(tmp.parent, expected_volume, created)
        return copy_verified(src,tmp,signature,op["digest"],record_identity,op.get("sourceDacl"))

    @staticmethod
    def recycle_verified(path,signature,*,partial=False):
        def verify():
            current=stamp(path)
            if (current[:2] if partial else current)!=signature:
                raise ValueError("待回收的文件已发生变化")
            with metadata_handle(path) as handle:
                verify_stamp(handle,current)
        with locked_directories(path.parent):
            recycle(str(path),verify=verify)

    def execute(self, op, config):
        src=self.check_item(op,config)
        if op["action"]=="link":
            self.save(op,"linking")
            self.link(op)
            self.save(op,"done")
            return
        digest=full_digest(src)
        if op["action"]=="duplicate" and digest!=op["digest"]:
            raise ValueError("副本内容已变化")
        op["digest"]=digest
        op["park"]=str(src.with_name(".indexdesk-"+op["id"]+src.suffix))
        if op["action"] not in RECYCLE_ACTIONS:
            self.archive(op,src,config)
            if not op["cross"]:
                self.save(op,"done")
                return
        # Park the verified object before contacting Shell. A crash can always be
        # distinguished from a new user file created at the old name.
        with locked_directories(src.parent):
            self.check_item(op,config)
            if op.get("cross"):
                with metadata_handle(src,add_member=READ_CONTROL) as handle, security(handle) as (_, current, _):
                    if current != op["sourceDacl"]:
                        raise ValueError("原件权限已变化，保留原件与归档副本")
            self.save(op,"parking")
            locked_rename(src,Path(op["park"]),op["sig"])
            self.save(op,"recycling")
            self.recycle_verified(Path(op["park"]),op["sig"])
        self.save(op,"done")

    def archive(self,op,src,config):
        dest=Path(op["dest"])
        project=Path(op["projectRoot"]) if op["action"]=="asset" else None
        with ExitStack() as held:
            if project:
                active=next((p for p in self.projects.list() if p["id"]==op["project"]
                             and moment(p["modified"])>=time.time()-14*86400),None)
                if active is None:
                    raise ValueError("工程不再可用或已不活跃")
                actual,current,root_id,anchor_record,target_id=held.enter_context(asset_destination(active,config,self.projects))
                if actual!=project or current!=dest or root_id!=op["projectRootId"] or src.is_relative_to(project):
                    raise ValueError("工程位置或素材规则已变化")
                expected=op.get("projectAnchor")
                expected_dir = op["assetDirectoryId"]
                if expected_dir is None:
                    with closing(self.connect()) as db:
                        row = db.execute("SELECT identity FROM asset_directory WHERE batch=? AND path=?",
                                         (op["batch"], str(dest))).fetchone()
                    if row:
                        expected_dir = row[0]
                if expected!=anchor_record or expected_dir!=target_id:
                    raise ValueError("工程文件或素材目录已被替换，请重新扫描")
            other_roots=project_roots(self.projects,(dest,*dest.parents))-{project}
            if op.get("desk"):
                archive = Path(config["archive"])
                for root in map(Path, config["inboxes"]):
                    if archive != root and archive.is_relative_to(root) and dest.is_relative_to(archive):
                        continue
                    if dest.is_relative_to(root) or root.is_relative_to(dest):
                        raise ValueError("目标和整理源不能互相包含")
            if protected_directory(dest,project=marker_exemption(op)) or other_roots or any(dest.is_relative_to(Path(x)) for x in config["exclude"]):
                raise ValueError("目标目录已受保护")
            if project:
                if target_id is None:
                    native = held.enter_context(create_directory(dest))
                    self.record_directory(dest, native, op, asset=True)
                else:
                    op["assetDirectoryId"] = target_id
            else:
                self.directory(dest,op)
            with locked_directories(dest):
                final=dest/src.name
                op.update(cross=not same_volume(src,dest))
                if not op["cross"]:
                    self.publish(op,src,op["sig"],final)
                    return
                temp=final.with_name(".indexdesk-copy-"+op["id"]+".tmp")
                op["temporary"]=str(temp)
                op["targetVolume"]=volume_id(dest)
                op["sourceVolume"]=volume_id(src.parent)
                self.save(op,"copying")
                with metadata_handle(src,add_member=READ_CONTROL) as handle, security(handle) as (_, digest, _):
                    op["sourceDacl"]=digest
                self.save(op)
                copied=self.copy(op,src,temp,op["sig"],"temporaryId")
                op["copySig"]=copied
                self.publish(op,temp,copied,final)

    def apply(self, group, ids):
        return self.apply_selection({group: ids})

    def apply_selection(self, selection, recycle_groups=()):
        if not isinstance(selection, dict) or not selection:
            raise ValueError("请选择要处理的文件")
        if not isinstance(recycle_groups,(list,tuple)) or any(
                not isinstance(group,str) or group not in selection for group in recycle_groups):
            raise ValueError("请重新确认待回收分组")
        with self.writer():
            config = self.config()
            if self.scan_options != key(config):
                raise ValueError("规则已变化，请重新扫描")
            config.update(self.scan_scope)
            rows = []
            project_rows = []
            for group, ids in selection.items():
                current = self.proposals.get(group)
                if not current or not isinstance(ids,list) or not ids or any(not isinstance(x,str) for x in ids):
                    raise ValueError("选中的分组或文件已过期")
                wanted = set(ids)
                matched = [r for r in current["items"] if r["id"] in wanted]
                if len(matched) != len(wanted):
                    raise ValueError("选中的文件已过期")
                if group in recycle_groups:
                    if current.get("category")!="安装包" or not all(r.get("canRecycle") for r in matched):
                        raise ValueError("仅可回收已过等待期的安装包")
                    matched = [{**r,"action":"installer"} for r in matched]
                if current.get("category")=="项目":
                    project_rows.extend(matched)
                rows.extend(matched)
            for folder in {Path(row["path"]).parent for row in rows}:
                check_folder(folder)
            if project_rows:
                # Repeat the preview's routing against live IDs and overrides before
                # journaling any item. The row ID binds project_id, route and destination.
                files = {Path(r["path"]):r["sig"] for r in project_rows}
                fresh, *_ = desk_groups(files,self.projects,config)
                allowed_ids = {r["id"] for g in fresh if g["category"]=="项目" for r in g["items"]}
                if any(r["id"] not in allowed_ids for r in project_rows):
                    raise ValueError("项目归属或目标目录已变化，请重新扫描")
            title = current["title"] if len(selection)==1 else "整理选中 · "+str(len(selection))+" 组"
            batch=uuid.uuid4().hex
            ops=[]
            with closing(self.connect()) as db, db:
                db.execute("INSERT INTO batch VALUES(?,?,?)",(batch,title,time.time()))
                for row in rows:
                    for record, in db.execute("SELECT record FROM operation WHERE item=?",(row["id"],)):
                        if json.loads(record)["state"] not in {"undone","skipped"}:
                            raise ValueError("本提案已处理，请刷新或查看整理记录")
                    op={**row,"item":row["id"],"id":uuid.uuid4().hex,"batch":batch,"state":"planned","dirs":[]}
                    ops.append(op)
                    db.execute("INSERT INTO operation VALUES(?,?,?,?)",(op["id"],batch,row["id"],json.dumps(op,ensure_ascii=False)))
            for op in ops:
                try:self.execute(op,config)
                except (ValueError,OSError,RuntimeError,sqlite3.Error) as error:
                    op["error"]=str(error)
                    self.save(op,"skipped" if op["state"]=="planned" and not op["dirs"] else "conflict")
            self.snapshot=None
            return next(b for b in self.history() if b["id"]==batch)

    def restore_op(self, op):
        src=Path(op["path"])
        if op["action"]=="link":
            self.link(op,remove=True)
            return
        if op["state"]=="planned" or "digest" not in op:return
        final=Path(op["final"]) if op.get("final") else None
        parked=Path(op["park"])
        require_path(src)
        if project_roots(self.projects,src.parents):
            raise ValueError("原位置现在属于工程，已保留待核对")
        project=Path(op["projectRoot"]) if op["action"]=="asset" else None
        policy_root=marker_exemption(op)
        safe_directory(src.parent)
        if op.get("cross"):
            self.check_volume(src.parent, op.get("sourceVolume"), op["sig"][:2])

        def intact(path,expected):
            if stamp(path)!=expected or full_digest(path)!=op["digest"]:
                raise ValueError("文件已被编辑或替换，已保留："+str(path))

        def check_archive(path):
            require_path(path,project=policy_root)
            if project_roots(self.projects,path.parents)-{project}:
                raise ValueError("归档路径现在属于其他工程，已保留待核对")
            safe_directory(path.parent)
            if project:
                with metadata_handle(project,directory=True) as handle:
                    if identity(handle,directory=True)[0][0]!=op["projectRootId"]:
                        raise ValueError("工程目录身份已变化，已保留待核对")
                if op.get("assetDirectoryId"):
                    with metadata_handle(path.parent,directory=True) as handle:
                        if identity(handle,directory=True)[0][0]!=op["assetDirectoryId"]:
                            raise ValueError("素材目录身份已变化，已保留待核对")

        if not physical(src).exists():
            if final and not op.get("cross"):
                check_archive(final)
                intact(final,op["sig"])
                locked_rename(final,src,op["sig"])
            else:
                if not physical(parked).exists():
                    try:
                        with locked_directories(src.parent):
                            restore_bin(parked)
                    except TimeoutExpired as error:
                        op["undoNotice"]="等待 Windows 回收站恢复超时，已重新核对文件位置"
                        self.save(op)
                        if not physical(parked).exists() and not physical(src).exists():
                            raise ValueError(op["undoNotice"]+"，可重试") from error
                    except RecycleItemMissing:
                        if not final or not op.get("copySig"):
                            raise
                        with locked_directories(final.parent,src.parent):
                            self.check_target_volume(op)
                            check_archive(final)
                            intact(final,op["copySig"])
                            self.restore_from_copy(op,src,final)
                if not physical(src).exists():
                    intact(parked,op["sig"])
                    locked_rename(parked,src,op["sig"])
        intact(src,op.get("restoreSig",op["sig"]))
        if op.get("restoreSig") and op.get("sourceDacl"):
            with metadata_handle(src,add_member=READ_CONTROL) as handle:
                verify_copy_dacl(handle,op["sourceDacl"])
        op["sourceRestored"]=True
        self.save(op)

        if op.get("cross") and (final or op.get("temporary")):
            dest = Path(op["dest"])
            with locked_directories(dest):
                self.check_target_volume(op)
                check_archive(final or dest / src.name)
                self.cleanup_copy(op, final, intact, policy_root)

    @staticmethod
    def check_volume(directory, expected, legacy):
        current = volume_id(directory)
        if expected is not None:
            matches = current == expected
        else:
            matches = legacy and int.from_bytes(bytes.fromhex(current[1]),"little") == legacy[0]
        if not matches:
            raise ValueError("卷身份已变化或无法核实，等待原卷恢复")

    def check_target_volume(self, op):
        self.check_volume(Path(op["dest"]), op.get("targetVolume"), op.get("temporaryId") or op.get("copySig"))

    def cleanup_copy(self, op, final, intact, policy_root):
        tmp = Path(op["temporary"]) if op.get("temporary") else None
        try:
            tmp_sig = stamp(tmp) if tmp else None
        except FileNotFoundError:
            tmp_sig = None
        # The no-overwrite rename consumes our temporary name atomically. A surviving
        # identified temporary proves the pending candidate was never published.
        unpublished = op.get("publicationSkipped", False)
        if (final and not unpublished and tmp_sig and tmp_sig[:2] == (op.get("temporaryId") or (op.get("copySig") or [])[:2])
                and not (op.get("published") or op.get("committed"))):
            unpublished = op["publicationSkipped"] = True
            self.save(op)
        if final and op.get("copySig") and not unpublished:
            undo_park=final.with_name(".indexdesk-undo-"+op["id"]+final.suffix)
            if physical(undo_park).exists():
                intact(undo_park,op["copySig"])
            elif physical(final).exists():
                intact(final,op["copySig"])
                locked_rename(final,undo_park,op["copySig"])
            elif not op.get("copyCleanupDone"):
                raise ValueError("原件已恢复；归档副本暂不可用，待核对："+str(final))
            if physical(undo_park).exists():
                self.recycle_verified(undo_park,op["copySig"])
                op["copyCleanupDone"]=True
                self.save(op)

        if tmp_sig:
            require_path(tmp,project=policy_root,internal=True)
            if op.get("temporaryId"):
                self.recycle_verified(tmp,op["temporaryId"],partial=True)
            elif op.get("copySig"):
                intact(tmp,op["copySig"])
                self.recycle_verified(tmp,op["copySig"])
            else:
                raise ValueError("原件安全，无法核实临时副本的身份："+str(tmp))

    def restore_from_copy(self,op,src,final):
        if not op.get("sourceDacl"):
            raise ValueError("旧记录缺少原件 DACL，已保留归档副本")
        tmp=src.with_name(".indexdesk-restore-"+op["id"]+".tmp")
        if physical(tmp).exists():
            current=stamp(tmp)
            if full_digest(tmp)==op["digest"] and (current==op.get("restoreSig") or current[:2]==op.get("restoreTemporaryId")):
                restored=current
            elif current[:2]==op.get("restoreTemporaryId"):
                self.recycle_verified(tmp,op["restoreTemporaryId"],partial=True)
                restored=self.copy(op,final,tmp,op["copySig"],"restoreTemporaryId")
            else:
                raise ValueError("无法核实还原临时副本的身份："+str(tmp))
        else:
            restored=self.copy(op,final,tmp,op["copySig"],"restoreTemporaryId")
        op["restoreSig"]=restored
        self.save(op)
        locked_rename(tmp,src,restored,copy_dacl=op["sourceDacl"])

    def undo(self, batch):
        with self.writer(), closing(self.connect()) as db:
            ops=[json.loads(row[0]) for row in db.execute("SELECT record FROM operation WHERE batch=? ORDER BY rowid DESC",(batch,))]
            if not ops:raise ValueError("整理记录不存在")
            for op in ops:
                if op["state"] in {"undone","skipped"}:continue
                try:
                    self.restore_op(op)
                    for directory,dev,ino in reversed(op["dirs"]):
                        p=Path(directory)
                        try:
                            project=marker_exemption(op)
                            require_path(p,project=project,file=False)
                            with locked_directories(p.parent):
                                remove_empty_directory(p, [dev,ino])
                        except (OSError,ValueError):pass  # User-created contents always stay.
                    op.pop("error",None)
                    op.pop("undoNotice",None)
                    self.save(op,"undone")
                except (ValueError,OSError,RuntimeError,sqlite3.Error,TimeoutExpired) as error:
                    op["error"]=str(error)
                    self.save(op,"cleanup_pending" if op.get("sourceRestored") else "conflict")
            self.snapshot=None
            return next(b for b in self.history() if b["id"]==batch)

    def affected_paths(self,batch):
        with closing(self.connect()) as db:
            rows=[json.loads(r[0]) for r in db.execute("SELECT record FROM operation WHERE batch=?",(batch,))]
        return {Path(r[k]) for r in rows if r["action"]!="link" for k in ("path","final") if r.get(k)}
