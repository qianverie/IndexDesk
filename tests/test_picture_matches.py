"""Check visual clues through the ordinary project index, decisions and search paths."""
from contextlib import closing
import csv
import hashlib
import json
import ntpath
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
if "--seed" not in sys.argv:
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from project_image_matches import EVIDENCE, sample
from projects import Projects


def seed(root):
    originals=root/"Originals"
    loose=root/"Downloads"/"Mixed"
    loose.mkdir(parents=True)
    originals.mkdir()
    def cover(offset):
        image=Image.new("RGB",(560,360),(225,222,202))
        brush=ImageDraw.Draw(image)
        for i in range(45):
            x=(i*73+offset*41)%550
            y=(i*59+i*i+offset*29)%340
            color=((37*i+offset*53)%220,(65*i+offset*79)%225,(21*i+offset*31)%216)
            brush.ellipse((x-32,y-20,x+34,y+39),fill=color)
        return image
    regular=cover(1)
    shared=cover(7)
    regular.save(originals/"pier.png")
    shared.save(originals/"harbour.png")
    for title,assets in (("北岸影集",("pier.png","harbour.png")),("渡口画册",("harbour.png",))):
        folder=root/title
        folder.mkdir()
        (folder/(title+".md")).write_text("\n".join("![画稿](../Originals/"+name+")" for name in assets),"utf8")
    def received(image,name):
        image.resize((352,226),Image.Resampling.LANCZOS).save(loose/name,quality=86)
    received(regular,"0001.jpg")
    received(shared,"0002.jpg")
    received(cover(19),"0003.jpg")
    altered=regular.copy()
    ImageDraw.Draw(altered).rectangle((240,130,269,163),fill=(12,12,12))
    received(altered,"0004.jpg")
    Image.new("RGB",(560,360),"white").save(loose/"0005.png")
    (loose/"0006.jpg").write_bytes(b"invalid image")
    (loose/"0007.png").write_bytes((originals/"pier.png").read_bytes())
    regular.save(loose/"0010.png",compress_level=0)
    assert (loose/"0010.png").read_bytes()!=(originals/"pier.png").read_bytes()
    cache=loose/"Thumb"
    cache.mkdir()
    (cache/"0008.jpg").write_bytes((loose/"0002.jpg").read_bytes())
    regular.save(loose/"0009.gif",save_all=True,append_images=[shared],duration=200)
    return originals,loose

def hashes(root):
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}

class PictureMatchesTest(unittest.TestCase):
    def test_interrupted_scan_resumes_saved_files(self):
        from test_workflow_sources import indexed
        from project_image_matches import Originals
        with tempfile.TemporaryDirectory(dir=Path.home()/"Documents") as media,tempfile.TemporaryDirectory() as temp:
            root=Path(media)
            _,loose=seed(root)
            store=indexed(Path(temp),root)
            extra=[loose/f"{n}.jpg" for n in range(80100,80254)]
            with closing(store.catalog.connect()) as raw,raw:
                for path in extra:
                    path.write_bytes(b"undecodable personal file")
                    raw.execute("INSERT INTO files VALUES(?,?,?,'个人目录','2026-11-30',?)",
                                (str(path),path.name,"jpg",path.stat().st_size))
                raw.execute("UPDATE meta SET value='second' WHERE key='time'")
            read=Originals.candidates
            calls=[]
            def stop(index,path):
                calls.append(ntpath.normcase(path))
                if len(calls)==139:raise InterruptedError("test pause")
                return read(index,path)
            with patch.object(Originals,"candidates",stop),self.assertRaises(InterruptedError):
                store.scan()
            with closing(store.connect()) as db:
                saved={r[0] for r in db.execute("SELECT key FROM picture_cache")} & {ntpath.normcase(p) for p in extra}
                self.assertGreaterEqual(len(saved),110)
                self.assertFalse(db.execute("SELECT 1 FROM project_meta WHERE key='picture_scan'").fetchone())
            def resume(index,path):
                self.assertNotIn(ntpath.normcase(path),saved)
                return read(index,path)
            with patch.object(Originals,"candidates",resume):store.scan()
            with closing(store.connect()) as db:
                self.assertTrue(db.execute("SELECT 1 FROM project_meta WHERE key='picture_scan'").fetchone())
                self.assertEqual(db.execute("SELECT count(*) FROM member WHERE role='visual'").fetchone()[0],4)

    def test_shared_pictures_are_proposed_and_decisions_are_reversible(self):
        from test_workflow_sources import indexed
        with tempfile.TemporaryDirectory(dir=Path.home()/"Documents") as media,tempfile.TemporaryDirectory() as temp:
            root=Path(media)
            originals,loose=seed(root)
            before=hashes(root)
            store=indexed(Path(temp),root)
            ids={r["title"]:r["id"] for r in store.list()}
            a,b=ids["北岸影集"],ids["渡口画册"]
            def clues():
                with closing(store.connect()) as db:
                    return {(pid,Path(path).name) for pid,path in db.execute("SELECT project_id,path FROM member WHERE role='visual'")}
            expected={(a,"0001.jpg"),(a,"0002.jpg"),(b,"0002.jpg"),(a,"0010.png")}
            self.assertEqual(clues(),expected)
            path=str(loose/"0002.jpg")
            key=ntpath.normcase(path)
            self.assertFalse(store.for_files([path]))
            matches=store.search(path)
            self.assertEqual({r["id"] for r in matches if r.get("matchedFile",{}).get("visualClue")},{a,b})
            comparison=store.compare_pictures(a,key)
            self.assertFalse(comparison["samePixels"])
            preview=comparison["images"]
            self.assertEqual([r["name"] for r in preview],["0002.jpg","harbour.png"])
            self.assertTrue(all(r["src"].startswith("data:image/jpeg;base64,") for r in preview))
            self.assertEqual(preview[1]["path"],str(originals/"harbour.png"))
            self.assertTrue(store.compare_pictures(a,ntpath.normcase(loose/"0010.png"))["samePixels"])
            with patch("project_image_matches.sample",side_effect=AssertionError("unchanged catalog decoded again")):
                self.assertFalse(store.scan())
            later=store.review(b,key,"deferred")
            self.assertEqual(store.review_queue(True,project_id=b,key=key)["item"]["role"],"visual")
            store.undo_review(later)
            token=store.review(a,key,"confirmed")
            self.assertTrue(store.for_files([path]))
            store.undo_review(token)
            self.assertFalse(store.for_files([path]))
            store.review(b,key,"excluded")
            store.review(a,key,"confirmed")
            store=Projects(store.catalog)
            store.scan(force=True)
            self.assertEqual(clues(),expected)
            self.assertEqual(next(r for r in store.detail(b) if r["key"]==key)["decision"],"excluded")
            self.assertEqual(next(r for r in store.detail(a) if r["key"]==key)["evidence"],"已确认 · "+EVIDENCE)
            self.assertTrue(store.detach(a,key))
            self.assertEqual(store.review_queue(False,project_id=a,key=key)["item"]["role"],"visual")
            self.assertEqual(hashes(root),before)
            (originals/"harbour.png").write_bytes((originals/"pier.png").read_bytes())
            with self.assertRaisesRegex(ValueError,"已变化"):store.review(a,key,"confirmed")
            store.scan(force=True)
            self.assertEqual(clues(),{(pid,file) for pid in (a,b) for file in ("0001.jpg","0010.png")})
            self.assertIsNone(sample(loose/"0009.gif"))

if __name__=="__main__":
    if "--seed" in sys.argv:
        from catalog import APP,Catalog,Everything,Rules
        from library import Library
        profile,root=map(Path,sys.argv[2:4])
        seed(root)
        listing=profile/"pictures.csv"
        with listing.open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f)
            w.writerow(["Filename","Size","Date Modified"])
            for p in root.rglob("*"):
                if p.is_file():w.writerow([str(p),p.stat().st_size,134350000000000000])
        cat=Catalog(profile)
        cat.import_listing(listing,Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
        Library(cat).rebuild(lambda _:None)
        Projects(cat).scan(True)
        (profile/"picture-hashes.json").write_text(json.dumps(hashes(root)),"utf8")
    else:unittest.main()
