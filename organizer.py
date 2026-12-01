"""Local, review-first inbox proposals and recoverable filesystem operations."""
from contextlib import closing, contextmanager
import json
import msvcrt
import os
from pathlib import Path
import sqlite3
import threading
import time
import uuid

from organizer_fs import RecycleItemMissing, copy_verified, full_digest, locked_rename, physical, restore_bin, safe_directory, stamp
from organizer_rules import defaults, key, kind_of, local_path, locations, project_roots, protected_directory, suggestions, validate
from windows_shell import recycle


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
        try:return {**defaults(),**json.loads(self.rules.read_text("utf-8-sig"))}
        except FileNotFoundError:return defaults()

    def configure(self, config):
        checked=validate(config)
        with self.writer():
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
        if not kind_of(p) or p.suffix[1:].lower() in config["excludeExtensions"]:
            return False
        if any(p.is_relative_to(Path(x)) for x in config["exclude"]):
            return False
        return True

    def scan(self, duplicates=False):
        with self.lock:
            config=self.config()
            files, notices, backends = {}, [], []
            kept=self.kept(config["days"])
            protected_count=0
            for value in config["inboxes"]:
                root=local_path(value)
                try:
                    safe_directory(root)
                    if not physical(root).is_dir() or protected_directory(root):
                        raise ValueError("目录不可用或受保护")
                    candidates,mode=locations(self.source,root)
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
            groups,active,guarded,waiting=suggestions(files,self.projects,config,duplicates)
            with closing(self.connect()) as db:
                ignored={r[0] for r in db.execute("SELECT id FROM dismissed")}
            self.proposals={g["id"]:g for g in groups if g["id"] not in ignored}
            self.scan_options=key(config)
            self.snapshot={"proposals":[self.summary(g) for g in self.proposals.values()],
                           "proposedFiles":len({r["path"] for g in self.proposals.values() for r in g["items"]}),
                           "duplicateBytes":sum(r["size"] for g in self.proposals.values() if g["action"]=="duplicate" for r in g["items"]),
                           "projects":[{k:p[k] for k in ("id","title","anchor","modified","kind")} for p in active],
                           "protected":guarded+protected_count,"waiting":waiting,"scanned":len(files),"sources":list(dict.fromkeys(backends)),
                           "notices":notices,"duplicateScan":bool(duplicates),"history":self.history(),
                           "skipped":len(ignored),"config":config}
            return self.snapshot

    @staticmethod
    def summary(group):
        return {**{k:v for k,v in group.items() if k!="items"},"count":len(group["items"]),
                "bytes":sum(r["size"] for r in group["items"]),
                "preview":[{"id":r["id"],"name":r["name"]} for r in group["items"][:4]]}

    def detail(self, group):
        with self.lock:
            current=self.proposals.get(group)
            if not current:raise ValueError("提案已更新，请重新扫描")
            return [{k:r[k] for k in ("id","name","path","size","reason")} for r in current["items"]]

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
                                "done":sum(o["state"]=="done" for o in ops),
                                "archivedBytes":sum(o["size"] for o in ops if o["state"]=="done" and o["action"] in {"archive","version"}),
                                "recycledBytes":sum(o["size"] for o in ops if o["state"]=="done" and o["action"]=="duplicate"),
                                "undone":sum(o["state"]=="undone" for o in ops),
                                "issues":[{"path":o["path"],"detail":o.get("error") or "上次操作中断，可撤销或重试",
                                           "target":o.get("final",""),"temporary":o.get("temporary","")}
                                          for o in ops if o["state"] not in {"done","undone"}]})
            return batches

    def check_item(self, row, config):
        src=Path(row["path"])
        kept=self.kept(config["days"])
        if any(parent in kept for parent in (src,*src.parents)):
            raise ValueError("文件已固定、标记保留或近期使用过，保留原位")
        if not self.allowed(src,config) or stamp(src)!=row["sig"]:
            raise ValueError("文件已变化或现在受保护，请重新扫描")
        if physical(src.with_suffix(".torrent")).exists():
            raise ValueError("发现对应种子文件，已跳过")
        if self.projects and self.projects.owners_for_files([str(src)]):
            raise ValueError("该文件已有项目归属，保留原位")
        if row["action"]!="link" and project_roots(self.projects,src.parents):
            raise ValueError("该目录已识别为工程，保留内部路径")
        if row["action"] in {"version","duplicate"}:
            keep=Path(row["keeper"])
            if stamp(keep)!=row["keeperSig"] or (row["action"]=="duplicate" and full_digest(keep)!=row["digest"]):
                raise ValueError("保留的版本或副本已变化，请重新比较")
        return src

    def directory(self, path, op):
        pending=[p for p in [*reversed(path.parents),path] if not physical(p).exists()]
        for p in pending:
            safe_directory(p.parent)
            try:physical(p).mkdir()
            except FileExistsError:pass
            else:
                st=physical(p).stat()
                op["dirs"].append([str(p),st.st_dev,st.st_ino])
                self.save(op)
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

    @staticmethod
    def available(path):
        for suffix in range(10000):
            trial=path if suffix==0 else path.with_name(f"{path.stem} ({suffix}){path.suffix}")
            if not os.path.lexists(physical(trial)):return trial
        raise ValueError("目标目录同名文件过多")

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
        if op["action"]!="duplicate":
            dest=Path(op["dest"])
            if protected_directory(dest) or any(dest.is_relative_to(Path(x)) for x in config["exclude"]):
                raise ValueError("目标目录已受保护")
            self.directory(dest,op)
            final=self.available(dest/src.name)
            op.update(final=str(final),cross=physical(src).stat().st_dev!=physical(dest).stat().st_dev)
            if not op["cross"]:
                self.save(op,"publishing")
                locked_rename(src,final,op["sig"])
                self.save(op,"done")
                return
            temp=final.with_name(".indexdesk-copy-"+op["id"]+".tmp")
            op["temporary"]=str(temp)
            self.save(op,"copying")
            copied=copy_verified(src,temp,op["sig"],digest)
            op["copySig"]=copied
            self.save(op,"publishing")
            locked_rename(temp,final,copied)
        # Park the verified object before contacting Shell. A crash can always be
        # distinguished from a new user file created at the old name.
        self.check_item(op,config)
        self.save(op,"parking")
        locked_rename(src,Path(op["park"]),op["sig"])
        self.save(op,"recycling")
        recycle(op["park"])
        self.save(op,"done")

    def apply(self, group, ids):
        if not isinstance(ids,list) or not ids or any(not isinstance(x,str) for x in ids):
            raise ValueError("请选择要处理的文件")
        with self.writer():
            current=self.proposals.get(group)
            config=self.config()
            if not current or self.scan_options!=key(config):raise ValueError("规则或提案已变化，请重新扫描")
            wanted=set(ids)
            rows=[r for r in current["items"] if r["id"] in wanted]
            if len(rows)!=len(wanted):raise ValueError("选中的文件已过期")
            batch=uuid.uuid4().hex
            ops=[]
            with closing(self.connect()) as db, db:
                db.execute("INSERT INTO batch VALUES(?,?,?)",(batch,current["title"],time.time()))
                for row in rows:
                    for record, in db.execute("SELECT record FROM operation WHERE item=?",(row["id"],)):
                        if json.loads(record)["state"] not in {"undone","skipped"}:
                            raise ValueError("本提案已处理，请刷新或查看整理记录")
                    op={**row,"item":row["id"],"id":uuid.uuid4().hex,"state":"planned","dirs":[]}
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
        safe_directory(src.parent)
        if final:safe_directory(final.parent)
        if final and op.get("committed") and not physical(final).exists() and not op.get("undoStarted"):
            if not physical(src).exists() or op.get("cross"):
                raise ValueError("归档文件已移动或删除，请先核对："+str(final))
        def intact(path,expected):
            if stamp(path)!=expected or full_digest(path)!=op["digest"]:
                raise ValueError("文件已被编辑或替换，已保留："+str(path))
        if physical(src).exists():intact(src,op.get("restoreSig",op["sig"]))
        if final and physical(final).exists():intact(final,op.get("copySig",op["sig"]))
        op["undoStarted"]=True
        self.save(op)
        if not physical(src).exists():
            if final and not op["cross"]:
                if not physical(final).exists():raise ValueError("归档文件已移动或删除："+str(final))
                locked_rename(final,src,op["sig"])
            else:
                if not physical(parked).exists():
                    try:restore_bin(parked)
                    except RecycleItemMissing:
                        if not final or not op.get("cross") or not physical(final).exists():raise
                        # An intact cross-volume archive remains a recovery source even
                        # if the user has subsequently emptied the system Recycle Bin.
                        tmp=src.with_name(".indexdesk-restore-"+op["id"]+".tmp")
                        if not physical(tmp).exists():
                            restored=copy_verified(final,tmp,op["copySig"],op["digest"])
                        else:
                            restored=stamp(tmp)
                            if full_digest(tmp)!=op["digest"]:
                                raise ValueError("还原临时副本需复核："+str(tmp))
                        op["restoreSig"]=restored
                        self.save(op)
                        locked_rename(tmp,src,restored)
                if not physical(src).exists():
                    intact(parked,op["sig"])
                    locked_rename(parked,src,op["sig"])
        intact(src,op.get("restoreSig",op["sig"]))
        if final and op.get("cross") and op.get("copySig"):
            undo_park=final.with_name(".indexdesk-undo-"+op["id"]+final.suffix)
            if physical(final).exists():locked_rename(final,undo_park,op["copySig"])
            if physical(undo_park).exists():
                intact(undo_park,op["copySig"])
                recycle(str(undo_park))
        if op.get("temporary") and physical(tmp:=Path(op["temporary"])).exists():
            if not op.get("copySig"):
                raise ValueError("原件安全，未完成的临时副本需复核："+str(tmp))
            intact(tmp,op["copySig"])
            recycle(str(tmp))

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
                            safe_directory(p)
                            st=physical(p).stat()
                            if (st.st_dev,st.st_ino)==(dev,ino):physical(p).rmdir()
                        except OSError:pass  # User-created contents always stay.
                    op.pop("error",None)
                    self.save(op,"undone")
                except (ValueError,OSError,RuntimeError,sqlite3.Error) as error:
                    op["error"]=str(error)
                    self.save(op,"conflict")
            self.snapshot=None
            return next(b for b in self.history() if b["id"]==batch)

    def affected_paths(self,batch):
        with closing(self.connect()) as db:
            rows=[json.loads(r[0]) for r in db.execute("SELECT record FROM operation WHERE batch=?",(batch,))]
        return {Path(r[k]) for r in rows if r["action"]!="link" for k in ("path","final") if r.get(k)}
