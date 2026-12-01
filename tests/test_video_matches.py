"""Exercise visual video review using actual encodes and the project database."""
from contextlib import closing
import csv
import hashlib
import json
import ntpath
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if "--seed" not in sys.argv:
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import project_video_matches as video
from projects import Projects


def seed(root):
    originals=root/"Originals"
    loose=root/"Downloads"/"Mixed"
    originals.mkdir()
    loose.mkdir(parents=True)
    def encode(path,*args):
        subprocess.run([video.ffmpeg_executable(),"-nostdin","-v","error",*map(str,args),"-an","-threads","1",
                        "-pix_fmt","yuv420p","-c:v","libx264","-crf","24",str(path)],check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    source=originals/"river-walk.mp4"
    encode(source,"-f","lavfi","-i","testsrc2=size=240x160:rate=12:duration=4")
    encode(loose/"0001.mp4","-i",source,"-vf","scale=180:120")
    # Identical intro, textured and moving throughout, but a different second half.
    encode(loose/"0002.mp4","-i",source,"-vf","hue=h=135:enable='gte(t,2)'")
    encode(loose/"0003.mp4","-i",source,"-vf","scale=180:120","-t","2.5")
    encode(loose/"0006.mp4","-ss","1.08","-i",source,"-vf","drawbox=x=0:y=ih*0.8:w=iw:h=ih/5:color=black:t=fill,scale=180:120","-t","2.5")
    encode(loose/"0004.mp4","-i",source,"-vf","select=eq(n\\,0),tpad=stop_mode=clone:stop_duration=4","-t","4")
    (loose/"0005.mp4").write_bytes(b"unreadable")
    cache=loose/"Thumb"
    cache.mkdir()
    shutil.copyfile(loose/"0001.mp4",cache/"0011.mp4")
    for title in ("河畔影片","剪辑稿"):
        folder=root/title
        folder.mkdir()
        (folder/(title+".md")).write_text("[原片](../Originals/river-walk.mp4)","utf8")
    return source,loose


def hashes(root):
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}


def seed_montage(root):
    source=root/"Originals"/"city-camera.mp4"
    clip=root/"Downloads"/"Mixed"/"0070.mp4"
    project=root/"城市剪辑"
    project.mkdir()
    def encode(path,*args):
        subprocess.run([video.ffmpeg_executable(),"-nostdin","-v","error","-filter_complex_threads","1",*map(str,args),
                        "-an","-threads","1","-pix_fmt","yuv420p","-c:v","libx264",str(path)],check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    encode(source,"-f","lavfi","-i","testsrc2=size=256x144:rate=20:duration=13")
    segments=[arg for start in (7,1,10) for arg in ("-ss",start,"-t",2,"-i",source)]
    encode(clip,*segments,"-filter_complex","[0:v][1:v][2:v]concat=n=3:v=1:a=0")
    (project/"城市剪辑.md").write_text("[原始素材](../Originals/city-camera.mp4)","utf8")
    return source,clip


@unittest.skipUnless(video.available(),"local FFmpeg and FFprobe required")
class VideoMatchesTest(unittest.TestCase):
    def test_offcentre_crop_and_slow_clip_longer_than_its_original(self):
        with tempfile.TemporaryDirectory(dir=Path.home()/"Documents") as tmp:
            root=Path(tmp)
            (root/"Originals").mkdir()
            (root/"Downloads"/"Mixed").mkdir(parents=True)
            source,_=seed_montage(root)
            registry=video.Originals({str(source):["city"]})
            for name,scale,filter_ in (("wide",.65,"scale=192:108"),("crop",1.6,"crop=80:144:46:0")):
                path=root/(name+".mp4")
                subprocess.run([video.ffmpeg_executable(),"-nostdin","-v","error","-ss","0.5","-t","12",
                                "-i",str(source),"-vf",filter_+f",setpts=PTS/{scale},fps=20","-an","-threads","1",
                                "-c:v","libx264",str(path)],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
                hint=registry.candidates(str(path))["city"]
                comparison=video.comparison(str(path),str(source),hint)
                self.assertEqual(comparison["edit"]["cropped"],name=="crop")
                self.assertAlmostEqual(comparison["edit"]["rate"],scale,delta=.06)
                for frame,original in zip(*(v["frames"] for v in comparison["videos"])):
                    self.assertAlmostEqual(original["time"],.5+scale*frame["time"],delta=.18)

    def test_montage_tracks_source_positions_after_a_backward_cut(self):
        with tempfile.TemporaryDirectory(dir=Path.home()/"Documents") as tmp:
            root=Path(tmp)
            (root/"Originals").mkdir()
            (root/"Downloads"/"Mixed").mkdir(parents=True)
            source,clip=seed_montage(root)
            match=video.Originals({str(source):["city"]}).candidates(str(clip))["city"]
            self.assertIsNone(match["rate"])
            pair=video.comparison(str(clip),str(source),match)
            self.assertIsNone(pair["edit"]["rate"])
            for frame,original in zip(*(entry["frames"] for entry in pair["videos"])):
                t=frame["time"]
                self.assertAlmostEqual(original["time"],(7,1,10)[int(t//2)]+t%2,delta=.22)

    def test_neighbor_frame_requires_four_other_matching_positions(self):
        from PIL import Image
        frames=tuple(Image.new("RGB",(48,36),(j,j//2,60)) for j in (25,120,80,180,60))
        target=video.Sample(0,frames)
        changed=Image.new("RGB",(48,36),"white")
        original=video.Sample(0,(frames[0],changed,*frames[2:]))
        markers=video.times(4)
        matched=round(markers[1]-.04,3)
        def read(_,t):
            return (0,frames[1] if t==matched else changed)
        with patch.object(video,"sample_frame",side_effect=read):
            self.assertEqual(video.aligned_positions(target,original,"source",4),[markers[0],matched,*markers[2:]])
            self.assertIsNone(video.aligned_positions(target,video.Sample(0,(changed,*original.frames[1:])),"source",4))

    def test_shared_original_and_mismatching_clips(self):
        from test_workflow_sources import indexed
        with tempfile.TemporaryDirectory(dir=Path.home()/"Documents") as media,tempfile.TemporaryDirectory() as temp:
            root=Path(media)
            source,loose=seed(root)
            before=hashes(root)
            store=indexed(Path(temp),root)
            ids={r["title"]:r["id"] for r in store.list()}
            a,b=ids["河畔影片"],ids["剪辑稿"]
            key=ntpath.normcase(loose/"0001.mp4")
            with closing(store.connect()) as db:
                rows={tuple(r) for r in db.execute("SELECT project_id,key,source FROM member WHERE role='visual' AND evidence=?",(video.EVIDENCE,))}
                edits={tuple(r) for r in db.execute("SELECT project_id,key FROM member WHERE role='visual' AND evidence=?",(video.EDIT_EVIDENCE,))}
            self.assertEqual(rows,{(pid,key,str(source)) for pid in (a,b)})
            self.assertEqual(edits,{(pid,ntpath.normcase(loose/name)) for pid in (a,b) for name in ("0003.mp4","0006.mp4")})
            excerpt=ntpath.normcase(loose/"0006.mp4")
            pair=store.compare_pictures(a,excerpt)
            self.assertAlmostEqual(pair["edit"]["start"],1.08,delta=.22)
            self.assertEqual(pair["videos"][1]["key"],ntpath.normcase(source))
            for received,reference in zip(pair["videos"][0]["frames"],pair["videos"][1]["frames"]):
                self.assertAlmostEqual(reference["time"]-received["time"],1.08,delta=.22)
            decision=store.review(a,excerpt,"confirmed")
            self.assertIn(a,{p["id"] for p in store.search("0006.mp4")})
            store.undo_review(decision)
            self.assertFalse(store.for_files([str(loose/"0001.mp4")]))
            self.assertEqual({r["id"] for r in store.search("0001.mp4") if r.get("matchedFile",{}).get("videoClue")},{a,b})
            clips=store.compare_pictures(a,key)["videos"]
            self.assertEqual([v["path"] for v in clips],[str(loose/"0001.mp4"),str(source)])
            for clip in clips:
                self.assertEqual([f["time"] for f in clip["frames"]],video.times(4))
                self.assertEqual(len({f["src"] for f in clip["frames"]}),5)
            with patch.object(video,"sample",side_effect=AssertionError("unchanged catalog decoded again")):
                self.assertFalse(store.scan())
            later=store.review(a,key,"deferred")
            store.undo_review(later)
            store.review(b,key,"excluded")
            accepted=store.review(a,key,"confirmed")
            self.assertTrue(store.for_files([str(loose/"0001.mp4")]))
            store.undo_review(accepted)
            self.assertFalse(store.for_files([str(loose/"0001.mp4")]))
            store.review(a,key,"confirmed")
            store=Projects(store.catalog)
            store.scan(force=True)
            self.assertEqual(next(r["evidence"] for r in store.detail(a) if r["key"]==key),"已确认 · "+video.EVIDENCE)
            self.assertEqual(next(r["decision"] for r in store.detail(b) if r["key"]==key),"excluded")
            self.assertTrue(store.detach(a,key))
            self.assertFalse(store.for_files([str(loose/"0001.mp4")]))
            self.assertEqual(hashes(root),before)
            other=source.with_name("second-original.mp4")
            shutil.copyfile(source,other)
            registry=video.Originals({str(source):[a,b],str(other):[a]})
            self.assertEqual(registry.candidates(str(loose/"0001.mp4")),{b:str(source)})
            repeated=source.with_name("repeated.mp4")
            subprocess.run([video.ffmpeg_executable(),"-nostdin","-v","error","-stream_loop","1","-i",str(source),"-c","copy",str(repeated)],
                           check=True,creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(video.Originals({str(repeated):[a]}).candidates(str(loose/"0006.mp4")),{})
            shutil.copyfile(loose/"0002.mp4",source)
            with self.assertRaisesRegex(ValueError,"已变化"):store.review(a,key,"confirmed")


if __name__=="__main__":
    if "--seed" in sys.argv:
        from catalog import APP,Catalog,Everything,Rules
        from library import Library
        profile,root=map(Path,sys.argv[2:4])
        seed(root)
        seed_montage(root)
        listing=profile/"video-fixtures.csv"
        with listing.open("w",encoding="utf-8-sig",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(["Filename","Size","Date Modified"])
            for p in root.rglob("*"):
                if p.is_file():writer.writerow([str(p),p.stat().st_size,134350000000000000])
        catalog=Catalog(profile)
        catalog.import_listing(listing,Rules(APP/"分类规则.json"),Everything(profile,""),lambda _:None)
        Library(catalog).rebuild(lambda _:None)
        Projects(catalog).scan(True)
        (profile/"video-hashes.json").write_text(json.dumps(hashes(root)),"utf8")
    else:unittest.main()
