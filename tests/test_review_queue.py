from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import hashlib
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from projects import Projects


class ReviewQueueTest(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.catalog=SimpleNamespace(data=self.base)
        self.store=Projects(self.catalog)
        self.store.initialize()
        with closing(self.store.connect()) as db,db:
            db.execute("INSERT INTO project VALUES ('p','项目','候选项目',?,'')",(str(self.base),))
            for key in ("a","b","c"):
                file=self.base/(key+".png")
                file.write_bytes(key.encode())
                db.execute("INSERT INTO member VALUES ('p',?,?,'suggested','相邻','',1)",(key,str(file)))
            db.execute("INSERT INTO member SELECT project_id,key,path,'folder','目录','目录',present FROM member WHERE key='a'")

    def test_shared_file_lists_every_owner_once_and_labels_unconfirmed_ocr(self):
        path = str(self.base/"shared.png")
        key = path.lower()
        with closing(self.store.connect()) as db, db:
            for pid in ("owner2","clue","excluded"):
                db.execute("INSERT INTO project SELECT ?,?,kind,anchor,modified FROM project WHERE id='p'",(pid,pid))
            for pid,role in (("p","manual"),("p","reference"),("owner2","reference"),("clue","ocr"),("excluded","reference")):
                db.execute("INSERT INTO member VALUES(?,?,?,?,?,?,1)",(pid,key,path,role,role,role))
            db.execute("INSERT INTO decision(project_id,key,value) VALUES(?,?,'excluded')",("excluded",key))
        owners=self.store.owners_for_files([path,path],include_ocr=True)[key]
        self.assertEqual([(p["id"],p["tentative"]) for p in owners],[("p",0),("owner2",0),("clue",1)])
        self.assertEqual(self.store.for_files([path])[key]["id"],"p")

    def test_return_to_deferred_after_reopen(self):
        store=self.store
        self.assertEqual(store.review_queue()["item"]["key"],"a")
        store.review("p","a","deferred")
        self.assertEqual(store.pending_review()["key"],"b")
        store.review("p","b","confirmed")
        store=Projects(self.catalog)
        store.initialize()
        self.assertEqual(store.review_queue()["ready"],1)
        self.assertEqual(store.review_queue(True)["item"]["key"],"a")
        token=store.review("p","c","deferred")
        self.assertIsNone(store.pending_review())
        group=store.review_queue(True)
        self.assertEqual((group["ready"],group["deferred"]),(0,2))
        next_item=store.review_queue(True,group["item"]["position"])["item"]
        self.assertEqual(next_item["key"],"c")
        self.assertEqual(store.review_queue(True,next_item["position"])["item"]["key"],"a")
        store.undo_review(token)
        self.assertEqual(store.pending_review()["key"],"c")
        token=store.review("p","a","excluded")
        self.assertEqual(store.review_queue()["deferred"],0)
        store.undo_review(token)
        self.assertEqual(store.review_queue(True)["item"]["key"],"a")
        with closing(store.connect()) as db:
            self.assertEqual([tuple(r) for r in db.execute("SELECT key,value FROM decision")],[("b","confirmed")])
            self.assertEqual(db.execute("SELECT count(*) FROM member WHERE role='manual'").fetchone()[0],0)
        self.assertEqual((self.base/"a.png").read_bytes(),b"a")

    def test_races_and_candidates(self):
        def defer(_):
            try:return Projects(self.catalog).review("p","a","deferred")
            except ValueError:return None
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(bool(v) for v in pool.map(defer,range(2))),1)
        with closing(self.store.connect()) as db,db:
            db.execute("UPDATE member SET present=0 WHERE key='a'")
            db.execute("INSERT INTO member SELECT project_id,key,path,'reference','文件明确引用','项目文件',1 FROM member WHERE key='b'")
        self.assertEqual(self.store.review_queue()["deferred"],0)
        for key in ("a","b","missing"):
            with self.assertRaises(ValueError):self.store.review("p",key,"deferred")
        self.assertEqual(self.store.pending_review()["key"],"c")
        with closing(self.store.connect()) as db,db:db.execute("UPDATE member SET present=1 WHERE key='a'")
        self.assertEqual(self.store.review_queue(True)["item"]["key"],"a")

    def test_shared_file_and_stale_undo(self):
        with closing(self.store.connect()) as db,db:
            db.execute("INSERT INTO project SELECT 'q','另一项目',kind,anchor,modified FROM project WHERE id='p'")
            db.execute("INSERT INTO member SELECT 'q',key,path,role,evidence,source,present FROM member WHERE key='a'")
        receipt=self.store.review("p","a","deferred")
        self.assertEqual(self.store.review_queue()["ready"],3)
        self.assertEqual(self.store.review_queue(True)["item"]["project_id"],"p")
        other=Projects(self.catalog)
        other.review("q","a","excluded")
        self.assertEqual(self.store.review_queue(True)["deferred"],1)
        other.review("p","a","excluded")
        with self.assertRaises(ValueError):self.store.undo_review(receipt)
        self.assertEqual(self.store.review_queue()["deferred"],0)

    def test_refresh_keeps_only_a_still_eligible_preview(self):
        store=self.store
        self.assertEqual(store.review_queue(False,0,"p","c")["item"]["key"],"c")
        store.review("p","c","deferred")
        self.assertEqual(store.review_queue(False,0,"p","c")["item"]["key"],"a")
        store.review("p","a","deferred")
        self.assertEqual(store.review_queue(True,0,"p","a")["item"]["key"],"a")
        store.review("p","a","excluded")
        self.assertEqual(store.review_queue(True,0,"p","a")["item"]["key"],"c")

    def copies(self):
        origin=self.base/"reference.png"
        origin.write_bytes(b"test original data")
        digest=hashlib.sha256(origin.read_bytes()).hexdigest()
        with closing(self.store.connect()) as db,db:
            db.execute("INSERT INTO project SELECT 'q','第二个项目',kind,anchor,modified FROM project WHERE id='p'")
            for key in ("left","right"):
                path=self.base/key
                path.write_bytes(origin.read_bytes())
                db.execute("INSERT INTO fingerprint VALUES (?,'signature','sample',?)",(key,digest))
                for pid in ("p","q"):
                    db.execute("INSERT INTO member VALUES (?,?,?,'duplicate','相同',?,1)",(pid,key,str(path),str(origin)))
            db.execute("INSERT INTO member SELECT project_id,key,path,'folder','相邻',source,1 FROM member WHERE project_id='p' AND key='left'")
        return origin,digest

    def test_copy_scope_stale_groups_and_atomic_undo(self):
        _,digest=self.copies()
        q=self.store.review_queue(scope="auto")
        self.assertEqual((q["scope"],q["copies"],q["groups"],q["clues"]),("clues",4,2,3))
        q=self.store.review_queue(project_id="p",key="right",scope="copies")
        group=q["copyGroup"]
        keys=[file["key"] for file in group["files"]]
        self.assertEqual(keys,["left","right"])
        with self.assertRaises(ValueError):self.store.defer_copies("p",digest,keys[:1])
        token=self.store.defer_copies("p",digest,keys)
        self.assertEqual(self.store.review_queue(scope="copies")["item"]["project_id"],"q")
        with self.assertRaises(ValueError):self.store.defer_copies("p",digest,keys)
        self.store.undo_review(token)
        token=self.store.defer_copies("p",digest,keys)
        Projects(self.catalog).review("p","right","excluded")
        with self.assertRaises(ValueError):self.store.undo_review(token)
        self.assertEqual(self.store.review_queue(True,scope="copies")["item"]["key"],"left")
        self.assertEqual(self.store.review_queue(scope="clues")["clues"],3)

    def test_selected_copy_verified_separately_for_each_owner(self):
        origin,digest=self.copies()
        left=self.base/"left"
        left.write_bytes(b"different contents")
        with self.assertRaises(ValueError):self.store.review("p","left","confirmed",digest)
        origin.write_bytes(left.read_bytes())
        with self.assertRaises(ValueError):self.store.review("p","left","confirmed",digest)
        left.write_bytes(b"test original data")
        origin.write_bytes(left.read_bytes())
        token=self.store.review("p","left","confirmed",digest)
        q=self.store.review_queue(project_id="q",key="left",scope="copies")
        self.assertEqual((q["copies"],q["item"]["project_id"],q["item"]["key"]),(3,"q","left"))
        self.store.undo_review(token)
        self.assertEqual(self.store.review_queue(scope="copies")["copies"],4)

    def test_concurrent_group_deferrals(self):
        _,digest=self.copies()
        def submit(_):
            try:return Projects(self.catalog).defer_copies("p",digest,["left","right"])
            except ValueError:return None
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(bool(t) for t in pool.map(submit,range(2))),1)
        self.assertEqual(self.store.review_queue(True,scope="copies")["copies"],2)

if __name__=="__main__":
    unittest.main()
