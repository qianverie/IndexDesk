"""Evidence-based storage review. Only identified, inactive cache objects can enter quarantine."""
import ctypes as ct
from ctypes import wintypes as wt
from contextlib import ExitStack, closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import threading
import time
from cleanup_sources import SourceRules
from mutation_policy import path_allowed, require_path
from windows_shell import recycle

BAD_ATTR = 0x400 | 0x441000   # reparse points, offline or recall-on-access
SKIP_ATTR = BAD_ATTR | 0x1 | 0x4 | 0x200 | 0x4000   # read-only, system, sparse, encrypted
DAY = 86400
GAME_EXT = {".pak", ".ucas", ".utoc", ".pac", ".vpk", ".pck"}
GAME_ROOTS = {"steamapps", "wegameapps", "windowsapps", "xboxgames", "gog games"}
kernel = ct.WinDLL("kernel32", use_last_error=True)
kernel.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ct.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE]
kernel.CreateFileW.restype = wt.HANDLE
kernel.SetFileInformationByHandle.argtypes = [wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD]
kernel.GetFileInformationByHandleEx.argtypes = [wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD]
kernel.GetFinalPathNameByHandleW.argtypes = [wt.HANDLE, wt.LPWSTR, wt.DWORD, wt.DWORD]
kernel.CloseHandle.argtypes = [wt.HANDLE]

class ProcessEntry(ct.Structure):
    _fields_=[("size",wt.DWORD),("usage",wt.DWORD),("pid",wt.DWORD),("heap",ct.c_size_t),
              ("module",wt.DWORD),("threads",wt.DWORD),("parent",wt.DWORD),("priority",wt.LONG),
              ("flags",wt.DWORD),("name",wt.WCHAR*260)]

kernel.CreateToolhelp32Snapshot.argtypes=[wt.DWORD,wt.DWORD]
kernel.CreateToolhelp32Snapshot.restype=wt.HANDLE
kernel.Process32FirstW.argtypes=kernel.Process32NextW.argtypes=[wt.HANDLE,ct.POINTER(ProcessEntry)]

def check(ok):
    if not ok:
        raise ct.WinError(ct.get_last_error())


def file_exists_error(error):
    return getattr(error, "winerror", None) in (80, 183) or isinstance(error, FileExistsError)


def win32_path(path):
    name = str(path)
    return "\\\\?\\"+name if len(name)>=240 and name[1:3]==":\\" else name


@contextmanager
def metadata_handle(path, *, exclusive=False, directory=False, add_member=0, reserve_name=False, no_recall=False):
    access, share = (0x10000 | 0x80, 0) if exclusive else (0x80, 7)
    access |= add_member
    if directory and exclusive:
        share = 3  # Allow enumeration, reserve DELETE for this directory handle.
    if reserve_name and not exclusive:
        share = 3
    flags = 0x00200000 | (0x02000000 if directory else 0)
    if no_recall:
        flags |= 0x00100000  # FILE_FLAG_OPEN_NO_RECALL
    handle = kernel.CreateFileW(win32_path(path), access, share, None, 3, flags, None)
    check(handle != wt.HANDLE(-1).value)
    try:
        verify_location(handle,path)
        yield handle
    finally:
        kernel.CloseHandle(handle)

def verify_location(handle,path):
    final = ct.create_unicode_buffer(32768)
    length = kernel.GetFinalPathNameByHandleW(handle, final, len(final), 0)
    if not 0 < length < len(final) or Path(final.value.removeprefix("\\\\?\\")) != path:
        raise ValueError("文件位置发生变化")


@contextmanager
def locked_directories(*paths):
    """Verify canonical spelling and hold each ancestor against rename during a mutation."""
    ancestors = dict.fromkeys(parent for path in paths for parent in (*reversed(path.parents), path))
    with ExitStack() as locks:
        for path in ancestors:
            handle = locks.enter_context(metadata_handle(path, directory=True, reserve_name=True))
            basic = ct.create_string_buffer(40)
            check(kernel.GetFileInformationByHandleEx(handle, 0, basic, len(basic)))
            attrs = int.from_bytes(basic.raw[32:36], "little")
            if attrs & BAD_ATTR or not attrs & 0x10:
                raise ValueError("目录为链接、脱机或已发生变化")
        yield


def plain_stream(handle, directory):
    # FileStreamInfo lists alternate streams as well as the unnamed data stream.
    data = ct.create_string_buffer(1024)
    if not kernel.GetFileInformationByHandleEx(handle,7,data,len(data)):
        if directory and ct.get_last_error()==38:  # ERROR_HANDLE_EOF: no directory streams
            return
        raise ValueError("无法核实缓存数据流")
    entry=data.raw
    if int.from_bytes(entry[:4],"little") or entry[24:24+int.from_bytes(entry[4:8],"little")].decode("utf-16-le")!="::$DATA":
        raise ValueError("包含额外数据流，已保护整组")


def exclusive(path):
    return metadata_handle(path, exclusive=True)


class Standard(ct.Structure):
    _fields_ = [("allocated", ct.c_longlong), ("size", ct.c_longlong), ("links", wt.DWORD),
                ("pending", ct.c_ubyte), ("directory", ct.c_ubyte)]


def file_disk_usage(path):
    """Read the default data stream's allocated bytes on demand, without opening the content."""
    try:
        with metadata_handle(path) as handle:
            basic=ct.create_string_buffer(40)
            standard=Standard()
            check(kernel.GetFileInformationByHandleEx(handle,0,basic,len(basic)))
            check(kernel.GetFileInformationByHandleEx(handle,1,ct.byref(standard),ct.sizeof(standard)))
            attrs=int.from_bytes(basic.raw[32:36],"little")
            if attrs & BAD_ATTR or standard.directory:
                return {}
            allocated=standard.allocated
            if attrs & (0x200|0x800):  # Sparse or compressed stream.
                compression=ct.create_string_buffer(16)
                check(kernel.GetFileInformationByHandleEx(handle,8,compression,len(compression)))
                allocated=int.from_bytes(compression.raw[:8],"little",signed=True)
            return {"currentAllocated":allocated,"hardLinks":standard.links} if allocated>=0 else {}
    except (OSError,ValueError):
        return {}


def identity(handle, *, directory=False):
    standard = Standard()
    check(kernel.GetFileInformationByHandleEx(handle, 1, ct.byref(standard), ct.sizeof(standard)))
    basic = ct.create_string_buffer(40)
    file_id = ct.create_string_buffer(24)
    check(kernel.GetFileInformationByHandleEx(handle, 0, basic, len(basic)))
    check(kernel.GetFileInformationByHandleEx(handle, 18, file_id, len(file_id)))
    attrs = int.from_bytes(basic.raw[32:36], "little")
    if (not directory and standard.links != 1) or bool(standard.directory) != directory or attrs & SKIP_ATTR:
        raise ValueError("文件属性或硬链接受保护")
    return [file_id.raw.hex(), basic.raw[16:24].hex(), standard.size], standard.allocated


def rename_object(handle, target):
    class Rename(ct.Structure):
        _fields_ = [("replace", wt.DWORD), ("root", wt.HANDLE), ("length", wt.DWORD), ("name", ct.c_wchar)]
    encoded = win32_path(target).encode("utf-16-le")
    buffer = ct.create_string_buffer(ct.sizeof(Rename) + len(encoded))
    Rename.from_buffer(buffer).length = len(encoded)
    ct.memmove(ct.addressof(buffer) + Rename.name.offset, encoded, len(encoded))
    with locked_directories(target.parent):
        check(kernel.SetFileInformationByHandle(handle, 3, buffer, len(buffer)))


def regular(path, checked_dirs=None):
    verified = []
    for parent in path.parents:
        if checked_dirs is not None and parent in checked_dirs:
            break
        if parent.lstat().st_file_attributes & BAD_ATTR:
            raise ValueError("链接或云端路径已跳过")
        if checked_dirs is not None:
            verified.append(parent)
    if checked_dirs is not None:
        checked_dirs.update(verified)
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_file_attributes & BAD_ATTR:
        raise ValueError("文件不在本地或属于链接")
    return s


class Cleanup:
    def __init__(self, data, local, protected, catalog):
        self.data, self.local = Path(data), Path(local)
        self.protected, self.catalog = protected, catalog
        self.vault = self.data / "cleanup-quarantine"
        if self.data.drive.lower() != self.local.drive.lower():
            profile_id = hashlib.sha256(os.fsencode(self.data.resolve())).hexdigest()[:24]
            self.vault = self.local / "IndexDesk Quarantine" / profile_id
        self.lock = threading.RLock()
        # Recording a launch can run alongside a scan, but must serialize with a move or purge.
        self._usage_lock = threading.Lock()
        self.manifest = {}
        self._rules_local = None
        self._rules = None
        self.scan_issues = []
        from cleanup_groups import CacheGroups
        self.groups = CacheGroups(self)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS search_recycle(
                    id TEXT PRIMARY KEY, original TEXT NOT NULL, stage TEXT NOT NULL,
                    sig TEXT NOT NULL, size INTEGER NOT NULL, phase TEXT NOT NULL, receipt TEXT);
                CREATE TABLE IF NOT EXISTS history(path TEXT PRIMARY KEY, opens INTEGER, last REAL);
                CREATE TABLE IF NOT EXISTS keep(path TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS vault(id TEXT PRIMARY KEY, original TEXT, sig TEXT, size INTEGER);
                CREATE TABLE IF NOT EXISTS sibling_vault(
                    id TEXT PRIMARY KEY REFERENCES vault(id) ON DELETE CASCADE);
            """)
            db.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in db.execute("PRAGMA table_info(vault)")}
            for column in ("location","receipt","export_target","handoff"):
                if column not in columns:
                    db.execute(f"ALTER TABLE vault ADD COLUMN {column} TEXT")

    def running_browsers(self):
        handle=kernel.CreateToolhelp32Snapshot(2,0)  # TH32CS_SNAPPROCESS
        if handle==wt.HANDLE(-1).value:
            return None
        try:
            entry=ProcessEntry()
            entry.size=ct.sizeof(entry)
            names=set()
            valid=kernel.Process32FirstW(handle,ct.byref(entry))
            while valid:
                names.add(entry.name.casefold())
                valid=kernel.Process32NextW(handle,ct.byref(entry))
            return names if names and ct.get_last_error()==18 else None  # ERROR_NO_MORE_FILES
        finally:
            kernel.CloseHandle(handle)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.data / "cleanup.sqlite3", timeout=10)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def observed(self, path):
        try:
            with self._usage_lock, self.db() as db:
                db.execute("INSERT INTO history VALUES(?,1,?) ON CONFLICT(path) DO UPDATE SET opens=opens+1,last=excluded.last",
                           (os.path.normcase(path), time.time()))
        except sqlite3.Error:
            pass  # A metadata write cannot turn a successful file launch into an error.

    def context(self):
        protected = self.protected()
        with self.db() as db:
            keeps = {Path(row[0]) for row in db.execute("SELECT path FROM keep")}
            history = {Path(p):(n,t) for p,n,t in db.execute("SELECT path,opens,last FROM history")}
        return protected, keeps, history, self.running_browsers()

    def exclude_new_usage(self, rows, manifest, prior_history):
        with self.db() as db:
            changed = {Path(p):(n,t) for p,n,t in db.execute("SELECT path,opens,last FROM history")
                       if prior_history.get(Path(p)) != (n,t)}
        if not changed:
            return
        parents = {parent for path in changed for parent in path.parents}
        for row in rows:
            path = Path(row["path"])
            if path in changed:
                row["opens"],row["last"] = changed[path]
            if row.get("id") not in manifest:
                continue
            if row.get("group"):
                if path not in parents and not any(p in changed for p in (path,*path.parents)):
                    continue
                row.update(kind="protect",reason="扫描期间打开过此目录或其中的文件")
            elif path in changed:
                row.update(kind="review",reason="扫描期间有主动打开记录，保留供复核")
            else:
                continue
            del manifest[row.pop("id")]

    def protection_revision(self):
        revision = []
        for name in ("preferences.json","projects.sqlite3","projects.sqlite3-wal"):
            try:
                s = (self.data/name).stat()
                revision.append((s.st_mtime_ns,s.st_size))
            except FileNotFoundError:
                revision.append(None)
        return revision

    def sources(self, *, refresh=False):
        if refresh or self._rules_local != self.local:
            self._rules = SourceRules(self.local)
            self._rules_local = self.local
        return self._rules

    def rule(self, path):
        source = self.sources().match(path)
        if source and source["action"] == "cache":
            return source["owner"], source["impact"]
        return None

    def describe(self, path, ctx):
        group = self.sources().group_source(path)
        if group:
            return self.groups.inspect(path,group,ctx)[0]
        row = self._describe(path, ctx, self.sources().match(path))
        self._cache_snapshot(path, row)
        return row

    @staticmethod
    def _cache_snapshot(path, row):
        if row["kind"] != "cache":
            return None
        try:
            with exclusive(path) as h:
                plain_stream(h,False)
                signature, row["allocated"] = identity(h)
            return signature
        except (OSError,ValueError):
            row.update(kind="protect",reason="正在使用、权限受限或文件属性变化")
            return None

    def _describe(self, path, ctx, source, checked_dirs=None):
        mapping, kept, history, running = ctx
        opens,last = history.get(path,(0,None))
        row = {"path":str(path),"name":path.name,"kind":"review","size":0,"opens":opens,"last":last,
               "accessed":None,"kept":path in kept,"projects":mapping.get(path,[])}
        if self.is_vault_path(path):
            return dict(row,kind="protect",reason="IndexDesk 隔离区，由隔离记录管理")
        if source:
            row.update(scope=source["scope"], owner=source["owner"], impact=source["impact"])
        if not path_allowed(path, cache=bool(source and source["action"]=="cache")):
            return dict(row,kind="protect",reason="系统、用户状态或工程路径受保护")
        def result(kind, reason):
            if kind == "review":
                try:
                    with metadata_handle(path) as h:
                        _, row["allocated"] = identity(h)
                except ValueError:
                    return dict(row,kind="protect",reason="文件位置、硬链接或属性已改变")
                except OSError:
                    row["allocated"] = None
            return dict(row,kind=kind,reason=reason)
        try:
            s = regular(path,checked_dirs)
        except (OSError,ValueError):
            return result("protect","离线、链接、目录或当前无法核验")
        row.update(size=s.st_size,accessed=s.st_atime)
        if path.suffix.lower()==".blend":
            from blend_dependencies import bundled_blender_asset
            if bundled_blender_asset(str(path)):
                return result("protect","Blender 自带的素材库或启动模板，通过 Blender 安装程序管理")
        if any(p in kept or p in mapping for p in (path,*path.parents)):
            return result("protect","已设为保留、已固定或有关联项目")
        if (s.st_nlink!=1 or s.st_file_attributes & SKIP_ATTR):
            return result("protect","硬链接、受保护属性或特殊存储文件")
        if source:
            if source["action"]=="protect":
                return result("protect",source["impact"])
            processes = {name.casefold() for name in (source["executable"],*source.get("executables",())) if name}
            if processes and (running is None or not processes.isdisjoint(running)):
                return result("protect","未能读取程序运行状态" if running is None else "所属程序正在运行，请退出后再扫描")
            if source["action"] != "cache":
                return result("review",source["impact"])
            if path.drive.casefold() != self.vault.drive.casefold():
                try:
                    self.check_sibling(path,directory=False)
                except (ValueError,OSError):
                    return result("review","此位置无法建立同卷隔离项")
            if last:
                return result("review",source["owner"]+" · 有主动打开记录，保留供复核")
            if time.time()-max(s.st_mtime,s.st_atime) < DAY:
                return result("review",source["owner"]+" · 最近 24 小时内有访问或写入")
            return result("cache",source["owner"]+" · "+source["impact"])
        parts = {s.casefold() for s in path.parts}
        if parts & GAME_ROOTS or path.suffix.lower() in GAME_EXT:
            segments = [part.casefold() for part in path.parts]
            if "steamapps" in segments:
                index = segments.index("steamapps")
                if segments[index+1:index+2] == ["common"] and len(segments)>index+3:
                    row["owner"] = "Steam · "+path.parts[index+2]
                    return result("protect",row["owner"]+" 的安装资源，请在 Steam 游戏库中管理")
            if "wegameapps" in segments:
                return result("protect","WeGame 游戏安装资源，请在 WeGame 中管理")
            return result("protect","游戏或应用资源包，通过对应启动器管理")
        if (path.is_relative_to(self.local) and path.parent==self.local/"CrashDumps" and path.suffix.lower()==".dmp"):
            return result("review","应用崩溃转储，排查故障时可能需要")
        if (parts & {"windows","program files","program files (x86)","programdata","appdata","node_modules",
                     ".git",".venv","saved games","savegames","saves","userdata","$recycle.bin","system volume information"}
                or path.suffix.lower() in {".dll",".sys",".exe",".db",".sqlite",".sqlite3",".sav",".bak",".vhdx"}):
            return result("protect","系统、应用、运行库、备份或用户状态文件")
        return result("review","用途需由你判断；大小、文件名和访问时间均不作为清理依据")

    def files(self):
        yield from self.sources().discover()

    def scan(self):
        with self.lock:
            rules = self.sources(refresh=True)
            ctx = self.context()
            manifest, rows = {}, []
            seen, checked_dirs = set(), set()
            group_paths = set()
            for path, source in rules.group_roots():
                if path in group_paths:
                    continue
                row, snapshot = self.groups.inspect(path,source,ctx)
                group_paths.add(path)
                if snapshot is not None and row["kind"]=="cache":
                    key = secrets.token_hex(16)
                    row["id"] = key
                    manifest[key] = (path,snapshot)
                if row["kind"]!="empty":
                    rows.append(row)
            for p in self.files():
                if p in seen or any(parent in group_paths for parent in p.parents):
                    continue
                seen.add(p)
                source = rules.match(p)
                if source is None:
                    continue
                row = self._describe(p,ctx,source,checked_dirs)
                sig = self._cache_snapshot(p, row)
                if sig is not None:
                    key = secrets.token_hex(16)
                    row["id"] = key
                    manifest[key] = (p,sig)
                rows.append(row)
            with self._usage_lock:
                self.exclude_new_usage(rows,manifest,ctx[2])
                self.manifest = manifest
            self.scan_issues = list(rules.issues)
            return sorted(rows,key=lambda r:(r["kind"],-r["size"],r["path"]))

    def keep(self,path,enabled):
        with self.lock, self.db() as db:
            if enabled:
                db.execute("INSERT OR IGNORE INTO keep VALUES(?)",(os.path.normcase(path),))
            else:
                db.execute("DELETE FROM keep WHERE path=?",(os.path.normcase(path),))

    def is_vault_path(self,path):
        return path.is_relative_to(self.vault) or any(part.lower().startswith(".indexdesk-quarantine-") for part in path.parts)

    @staticmethod
    def check_sibling(path,*,directory):
        if kernel.GetDriveTypeW(path.anchor)!=3:
            raise ValueError("仅在本机固定磁盘建立同卷隔离项")
        with metadata_handle(path.parent,directory=True,add_member=4 if directory else 2):
            pass

    def staging_dir(self, original):
        if original.drive.casefold() == self.vault.drive.casefold():
            return self.vault
        profile = hashlib.sha256(os.fsencode(self.data.resolve())).hexdigest()[:24]
        return original.parent / (".indexdesk-quarantine-" + profile)

    def prepare_staging(self, original):
        directory = self.staging_dir(original)
        if directory == self.vault:
            self.check_vault()
        else:
            with locked_directories(directory.parent):
                directory.mkdir(mode=0o700, exist_ok=True)
        return directory

    def vault_path(self,key,original,sibling):
        if len(key)!=32 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("隔离标识无效")
        return original.with_name(".indexdesk-quarantine-"+key) if sibling else self.vault/key

    def record_move(self,key,original,sig,allocated,sibling,target):
        with self.db() as db:
            db.execute("INSERT INTO vault(id,original,sig,size,location) VALUES(?,?,?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET location=excluded.location",
                       (key,str(original),json.dumps(sig),allocated,str(target)))
            if sibling:
                db.execute("INSERT OR IGNORE INTO sibling_vault VALUES(?)",(key,))

    def forget_at_origin(self,key,original,handle):
        verify_location(handle,original)
        with self.db() as db:
            db.execute("DELETE FROM vault WHERE id=?",(key,))

    def recorded_rename(self,key,original,handle,signature,amount):
        sibling=original.drive.casefold()!=self.vault.drive.casefold()
        intended=self.prepare_staging(original)/key
        for number in range(10000):
            target=intended if not number else intended.with_name(f"{intended.name} ({number})")
            self.record_move(key,original,signature,amount,sibling,target)
            try:
                rename_object(handle,target)
                break
            except OSError as error:
                if not file_exists_error(error):
                    self.forget_at_origin(key,original,handle)
                    raise
        else:
            self.forget_at_origin(key,original,handle)
            raise ValueError("隔离名称已被占用")
        try:
            verify_location(handle,target)
        except (ValueError,OSError):
            rename_object(handle,original)
            self.forget_at_origin(key,original,handle)
            raise
        return target

    def check_vault(self):
        for path in (*reversed(self.vault.parents), self.vault):
            if not os.path.lexists(win32_path(path)):
                with locked_directories(path.parent):
                    Path(win32_path(path)).mkdir(mode=0o700,exist_ok=True)
        with locked_directories(self.vault):
            pass

    def ledger_path(self,key,original,sibling,stored):
        base = self.vault_path(key,original,sibling)
        if not stored:
            return base
        path = Path(stored)
        if sibling and path.parent == self.staging_dir(original):
            base = path.parent/key
        suffix = path.name.removeprefix(base.name)
        numbered=path.name.startswith(base.name) and re.fullmatch(r" \([1-9][0-9]{0,3}\)", suffix)
        if path.parent != base.parent or (path != base and not numbered):
            raise ValueError("隔离位置记录无效")
        return path

    def move(self, ids):
        results = []
        with self.lock, self._usage_lock:
            self.check_vault()
            self.sources(refresh=True)
            revision = self.protection_revision()
            ctx = self.context()
            for key in dict.fromkeys(ids):
                item = self.manifest.pop(key,None)
                if not item:
                    results.append({"ok":False,"id":key,"reason":"清单已过期，请重新扫描"})
                    continue
                path, expected = item
                try:
                    current_revision = self.protection_revision()
                    if current_revision != revision:
                        ctx = self.context()
                        revision = current_revision
                    if isinstance(expected,dict):
                        allocated=self.groups.move(key,path,expected)
                        results.append({"ok":True,"id":key,"name":path.name,"bytes":allocated})
                        continue
                    source=self.sources().match(path)
                    if source and source["executable"]:
                        ctx=(*ctx[:3],self.running_browsers())
                    if self._describe(path,ctx,source)["kind"]!="cache":
                        raise ValueError("保护状态发生变化")
                    with locked_directories(path.parent), exclusive(path) as handle:
                        plain_stream(handle,False)
                        sig, allocated = identity(handle)
                        if sig!=expected:
                            raise ValueError("文件自扫描后已改变")
                        self.recorded_rename(key,path,handle,sig,allocated)
                    results.append({"ok":True,"id":key,"name":path.name,"bytes":allocated})
                except (ValueError,OSError,sqlite3.Error) as error:
                    results.append({"ok":False,"id":key,"name":path.name,"reason":str(error)})
        return results

    def guard_export(self,target,*,directory):
        require_path(target,file=not directory)
        if target.is_relative_to(self.data) or self.is_vault_path(target):
            raise ValueError("不能导出到应用数据或隔离位置")
        mapping,kept,history,_=self.context()
        for protected in (mapping,kept,history):
            if any(target.is_relative_to(p) or (directory and p.is_relative_to(target)) for p in protected):
                raise ValueError("导出位置已关联项目、固定或受保护")

    def verified_bytes(self, path, manifest):
        from cleanup_groups import bytes_used, snapshot, validate_manifest
        with locked_directories(path.parent):
            if isinstance(manifest,dict):
                if manifest.get("version") != 1 or manifest.get("state") not in {"ready","purging"}:
                    raise ValueError("隔离记录格式无法核实")
                with metadata_handle(path,directory=True,reserve_name=True) as handle:
                    actual=snapshot(path,path,None,handle,manifest,policy=False)
                    validate_manifest(actual,manifest,manifest["state"]=="purging")
                    return bytes_used(actual)
            with metadata_handle(path) as handle:
                plain_stream(handle,False)
                signature,amount=identity(handle)
                if signature!=manifest:
                    raise ValueError("文件身份或内容已变化")
                return amount

    def measure(self, path, manifest, recorded):
        try:
            return {"heldBytes":self.verified_bytes(path,manifest),"heldCount":1}
        except (OSError,ValueError,KeyError,TypeError):
            return {"unknownBytes":recorded,"unknownCount":1}

    def held(self,ids=None):
        with self.lock, self.db() as db:
            result=[]
            query="""SELECT v.id,original,size,sig,s.id IS NOT NULL,location,receipt,export_target,handoff
                     FROM vault v LEFT JOIN sibling_vault s ON v.id=s.id"""
            for key,path,amount,raw,sibling,stored,receipt,exported,handoff in db.execute(query):
                if ids is not None and key not in ids:
                    continue
                original=Path(path)
                try:
                    record=json.loads(raw)
                    location=self.current_location(key,original,sibling,stored,handoff)
                except (ValueError,TypeError):
                    result.append({"id":key,"path":path,"name":original.name,"location":stored,
                                   "allocated":amount,"unavailable":True,"unknownBytes":amount,"unknownCount":1,
                                   "receipt":receipt,"reason":"无法核实旧隔离记录"})
                    continue
                stats=self.measure(location,record,amount)
                if "unknownCount" in stats and not receipt and not os.path.lexists(win32_path(location)):
                    # A crash may leave the journal one step behind an atomic rename.
                    try:
                        self.verified_bytes(Path(exported) if exported else original,record)
                        db.execute("DELETE FROM vault WHERE id=?",(key,))
                        continue
                    except (ValueError,OSError,KeyError,TypeError):
                        pass
                row={"id":key,"path":path,"location":str(location),"name":original.name,
                     "allocated":stats.get("heldBytes",amount),"unavailable":"unknownCount" in stats,
                     "receipt":receipt,"exportTarget":exported,**stats}
                if isinstance(record,dict):
                    row.update(group=True,members=len(record.get("files") or {}),owner=record.get("owner",""),purging=record.get("state")=="purging")
                else:
                    rule = self.rule(original) if not row["unavailable"] else None
                    row["owner"]=rule[0] if rule else ""
                result.append(row)
            return result

    def current_location(self,key,path,sibling,stored,handoff):
        location=self.ledger_path(key,path,sibling,stored)
        if handoff:
            staged=Path(handoff)
            if staged.parent!=self.staging_dir(path) or not re.fullmatch("[0-9a-f]{32}",staged.name):
                raise ValueError("暂存位置记录无效")
            if os.path.lexists(win32_path(staged)) or not os.path.lexists(win32_path(location)):
                return staged
        return location

    def finish(self,ids,action,destination=None):
        if action=="purge":
            action="recycle"
        if action not in {"restore","recycle","export"} or (action=="export" and not destination):
            raise ValueError("未知操作或未选择导出目录")
        results=[]
        with self.lock, self._usage_lock, self.db() as db:
            self.check_vault()
            self.sources(refresh=True)
            for key in dict.fromkeys(ids):
                record=db.execute("""SELECT original,sig,s.id IS NOT NULL,location,size,handoff FROM vault v
                                   LEFT JOIN sibling_vault s ON v.id=s.id WHERE v.id=?""",(key,)).fetchone()
                if not record:
                    results.append({"ok":False,"id":key,"reason":"隔离项已失效"})
                    continue
                path=Path(record[0])
                location=None
                manifest=None
                try:
                    manifest=json.loads(record[1])
                    location=self.current_location(key,path,record[2],record[3],record[5])
                    group=isinstance(manifest,dict)
                    target=Path(destination)/path.name if action=="export" else path
                    if action=="export":
                        self.guard_export(target,directory=group)
                        if target.drive.casefold()!=location.drive.casefold():
                            raise ValueError("请选择同卷安全目录以保留文件身份")
                        db.execute("UPDATE vault SET export_target=? WHERE id=?",(str(target),key))
                        db.commit()
                    def receipt(new):
                        db.execute("UPDATE vault SET receipt=? WHERE id=?",(str(new),key))
                        db.commit()
                    def park(handle):
                        nonlocal location
                        if record[5] and location==Path(record[5]):
                            return location
                        staged=self.prepare_staging(path)/secrets.token_hex(16)
                        db.execute("UPDATE vault SET handoff=? WHERE id=?",(str(staged),key))
                        db.commit()
                        rename_object(handle,staged)
                        location=staged
                        return staged
                    if group:
                        allocated=self.groups.finish(path,location,manifest,action,target,receipt,park)
                    else:
                        allocated=self.finish_file(path,location,manifest,action,target,receipt,park)
                    db.execute("DELETE FROM vault WHERE id=?",(key,))
                    db.commit()
                    results.append({"ok":True,"id":key,"name":path.name,"bytes":allocated})
                except (ValueError,OSError,sqlite3.Error,KeyError,TypeError) as error:
                    stats=self.measure(location,manifest,record[4]) if location else {"unknownBytes":record[4],"unknownCount":1}
                    results.append({"ok":False,"id":key,"name":path.name,"reason":str(error),"bytes":0,**stats})
        return results

    def finish_file(self,path,location,expected,action,target,receipt,park):
        source=self.sources().match(path)
        def guard():
            require_path(path,cache=bool(source and source["action"]=="cache"))
            mapping,kept,history,running=self.context()
            processes={exe.casefold() for exe in (source["executable"],*source.get("executables",())) if exe} if source else set()
            if (not source or source["action"]!="cache" or (processes and (running is None or not processes.isdisjoint(running)))
                    or path in history or any(p in mapping or p in kept for p in (path,*path.parents))):
                raise ValueError("原路径已受保护，请恢复或保留")
        parents=(location.parent,path.parent) if action=="recycle" else (location.parent,)
        with locked_directories(*parents):
            with exclusive(location) as handle:
                current,allocated=identity(handle)
                if current!=expected:
                    raise ValueError("隔离文件发生变化")
                plain_stream(handle,False)
                if action!="recycle":
                    with locked_directories(target.parent):
                        if action=="export":
                            self.guard_export(target,directory=False)
                        else:
                            require_path(target,cache=bool(source and source["action"]=="cache"))
                        rename_object(handle,target)
                    return allocated
                guard()
                location=park(handle)
            def verify():
                guard()
                self.verified_bytes(location,expected)
            recycle(location,verify=verify,verify_result=lambda new:self.verified_bytes(new,expected),record_receipt=receipt)
        return allocated

    def copies(self,path,cancel=None):
        """A targeted, streaming exact-content check of indexed peers of this file."""
        try:
            origin=regular(path)
        except (OSError,ValueError) as error:
            raise ValueError("无法读取本地文件") from error
        def digest(p,s):
            with p.open("rb") as stream:
                a=os.fstat(stream.fileno())
                if not os.path.samestat(a,s) or a.st_size!=s.st_size or a.st_mtime_ns!=s.st_mtime_ns:
                    raise ValueError("比较期间文件已变化")
                hasher=hashlib.sha256()
                while block:=stream.read(1024*1024):
                    if cancel and cancel.is_set():
                        raise InterruptedError("已停止副本核验")
                    hasher.update(block)
                value=hasher.digest()
                b=os.fstat(stream.fileno())
                if b.st_size!=a.st_size or b.st_mtime_ns!=a.st_mtime_ns:
                    raise ValueError("比较期间文件已变化")
            return value
        matches=[]; skipped=0; seen={(origin.st_dev,origin.st_ino)}
        original_hash=None
        with closing(self.catalog.connect()) as db:
            for (name,) in db.execute("SELECT path FROM files WHERE size=?",(origin.st_size,)):
                if cancel and cancel.is_set():
                    raise InterruptedError("已停止副本核验")
                p=Path(name)
                if p==path: continue
                try:
                    s=regular(p)
                    ident=(s.st_dev,s.st_ino)
                    if ident in seen or s.st_size!=origin.st_size: continue
                    seen.add(ident)
                    if original_hash is None: original_hash=digest(path,origin)
                    if digest(p,s)==original_hash: matches.append(str(p))
                except InterruptedError:
                    raise
                except (OSError,ValueError): skipped+=1
        if original_hash is not None and (not os.path.samestat(origin,path.stat()) or origin.st_mtime_ns!=path.stat().st_mtime_ns):
            raise ValueError("源文件发生变化，请重试")
        return {"matches":matches,"skipped":skipped}
