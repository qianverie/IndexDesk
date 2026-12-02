"""Durable mapping from a search result to its private same-volume staging name."""
import json
import os
from pathlib import Path
import re
import secrets

from cleanup import identity, locked_directories, metadata_handle, plain_stream, rename_object, win32_path
import windows_shell


class SearchRecycle:
    def __init__(self, cleanup, guard):
        self.cleanup = cleanup
        self.guard = guard

    def stage(self, path, handle, signature, amount):
        key = secrets.token_hex(16)
        directory = self.cleanup.prepare_staging(path)
        staged = directory / (".indexdesk-search-" + key + path.suffix)
        with self.cleanup.db() as db:
            db.execute("INSERT INTO search_recycle(id,original,stage,sig,size,phase) VALUES(?,?,?,?,?,?)",
                       (key,str(path),str(staged),json.dumps(signature),amount,"prepared"))
        with locked_directories(directory):
            plain_stream(handle,False)
            self.guard(path)
            rename_object(handle,staged)
        return key, staged

    def submit(self, key, path, staged, signature):
        def verify():
            self.guard(path)
            self.cleanup.verified_bytes(staged,signature)
        def receipt(target):
            with self.cleanup.db() as db:
                db.execute("UPDATE search_recycle SET receipt=? WHERE id=?",(str(target),key))
        with locked_directories(staged.parent):
            try:
                with self.cleanup.db() as db:
                    db.execute("UPDATE search_recycle SET phase='submitted' WHERE id=?",(key,))
                windows_shell.recycle(staged,verify=verify,record_receipt=receipt,
                                      verify_result=lambda target:self.cleanup.verified_bytes(target,signature))
            except (OSError,ValueError) as error:
                with self.cleanup.db() as db:
                    db.execute("UPDATE search_recycle SET phase='unconfirmed' WHERE id=?",(key,))
                try:
                    self.restore(key,settle=False)
                except (ValueError,OSError):
                    raise ValueError("回收结果待查。可在空间清理的隔离区查看回执和复位原名。") from error
                raise
            with self.cleanup.db() as db:
                db.execute("UPDATE search_recycle SET phase='confirmed' WHERE id=?",(key,))

    def paths(self,key,original,stage):
        path, staged = Path(original), Path(stage)
        if (not re.fullmatch("[a-f0-9]{32}",key) or staged.parent!=self.cleanup.staging_dir(path)
                or staged.name!=".indexdesk-search-"+key+path.suffix):
            raise ValueError("搜索回收记录的位置无效")
        return path, staged

    def restore(self,key,*,settle=True):
        with self.cleanup.lock, self.cleanup.db() as db:
            row=db.execute("SELECT original,stage,sig FROM search_recycle WHERE id=?",(key,)).fetchone()
            if not row:
                raise ValueError("搜索回收记录已失效")
            path,stage=self.paths(key,*row[:2])
            signature=json.loads(row[2])
            with locked_directories(path.parent,stage.parent):
                self.guard(path)
                if os.path.lexists(win32_path(stage)):
                    with metadata_handle(stage,exclusive=True) as handle:
                        plain_stream(handle,False)
                        if identity(handle)[0]!=signature:
                            raise ValueError("暂存文件已被替换或修改")
                        rename_object(handle,path)
                self.cleanup.verified_bytes(path,signature)
                if settle:
                    db.execute("DELETE FROM search_recycle WHERE id=?",(key,))
            return str(path)

    def rows(self):
        result=[]
        with self.cleanup.lock, self.cleanup.db() as db:
            for key,original,stage,raw,size,phase,receipt in db.execute("SELECT * FROM search_recycle"):
                path,staged=self.paths(key,original,stage)
                signature=json.loads(raw)
                stats=self.cleanup.measure(staged,signature,size)
                status="staged" if stats.get("heldCount") else "unknown"
                if status=="unknown":
                    for candidate,label in ((receipt,"bin"),(original,"original")):
                        if candidate and (label!="bin" or windows_shell.valid_bin_path(Path(candidate),staged)):
                            try:
                                self.cleanup.verified_bytes(Path(candidate),signature)
                            except (ValueError,OSError):
                                continue
                            status=label
                            stats={}
                            break
                result.append({"id":key,"search":True,"name":path.name,"path":original,"location":stage,
                               "receipt":receipt,"allocated":size,"phase":phase,"status":status,
                               "unavailable":status!="staged",**stats})
        return result
