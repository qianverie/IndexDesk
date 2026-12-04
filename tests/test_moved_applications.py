import os
from contextlib import closing
from pathlib import Path
import sqlite3
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, mock_open

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from moved_applications import find_moved_programs


class MovedApplicationsTest(unittest.TestCase):
    def test_unchanged_signed_product_and_unique_path(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            class Catalog:
                def connect(self):
                    return sqlite3.connect(base/"index.sqlite3")
            catalog=Catalog()
            with closing(catalog.connect()) as db, db:
                db.execute("create table files(path text,name text,size integer,extension text)")
            new=base/"new"/"Studio"/"Editor.exe"
            old=base/"old"/"Studio"/"Editor.exe"
            new.parent.mkdir(parents=True)
            new.write_bytes(b"sample")
            stamp=new.stat().st_mtime_ns//100+116444736000000000
            link=base/"Editor.lnk"
            header=bytearray(76)
            header[:20]=bytes.fromhex("4c0000000114020000000000c000000000000046")
            struct.pack_into("<QI",header,44,stamp,6)
            self.enterContext(patch("moved_applications.open", mock_open(read_data=bytes(header))))
            def add(p):
                with closing(catalog.connect()) as db, db:
                    db.execute("insert into files values(?,?,?,'exe')",(str(p),p.name,6))
            add(new)
            missing=[(str(link),"Studio Editor",str(old))]
            def run(verified=True):
                def verify(candidates):
                    return [c["path"] for c in candidates] if verified else []
                return find_moved_programs(catalog,missing,verify,lambda p:True)
            self.assertEqual(run(),[(str(new),"Studio Editor")])
            self.assertEqual(run(False),[])
            original=new.stat().st_mtime_ns
            os.utime(new,ns=(original,original+1000000000))
            self.assertEqual(run(),[])
            os.utime(new,ns=(original,original))
            copy=base/"other"/"Studio"/new.name
            copy.parent.mkdir(parents=True)
            copy.write_bytes(new.read_bytes())
            os.utime(copy,ns=(original,original))
            add(copy)
            self.assertEqual(run(),[])
            copy.unlink()
            self.assertEqual(run(),[(str(new),"Studio Editor")])
            old.parent.mkdir(parents=True)
            old.write_bytes(b"active")
            self.assertEqual(run(),[])

if __name__=="__main__":
    unittest.main()
