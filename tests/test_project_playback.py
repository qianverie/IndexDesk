import sys
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request,urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from project_playback import ProjectPlayback,byte_range

class PlaybackTest(unittest.TestCase):
    def test_ranges(self):
        for header,expected in ((None,(0,42)),("bytes=6-",(6,42)),("bytes=2-4",(2,5)),
                                ("bytes=-8",(34,42)),("bytes=-420",(0,42)),("bytes=4-100",(4,42))):
            self.assertEqual(byte_range(header,42),expected)
        for header in ("bytes=42-","bytes=4-2","bytes=-","bytes=-0","bytes=0-1,4-5","bytes=hi-"):
            with self.assertRaises(ValueError):byte_range(header,42)

    def test_selected_media_range_release_and_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            media=Path(folder)/"共享 0001.wav";media.write_bytes(bytes(range(256)))
            player=ProjectPlayback();self.addCleanup(player.close)
            current=player.open(str(media))
            def fetch(url,method="GET",**headers):
                return urlopen(Request(url,method=method,headers=headers),timeout=3)
            with fetch(current["url"],"HEAD") as res:
                self.assertEqual(res.headers["Content-Length"],"256");self.assertEqual(res.read(),b"")
            with fetch(current["url"],Range="bytes=122-125") as res:
                self.assertEqual((res.status,res.headers["Content-Range"],res.read()),(206,"bytes 122-125/256",bytes(range(122,126))))
            for url,headers,code in ((current["url"],{"Range":"bytes=256-"},416),
                                     (current["url"]+"X",{},404),(current["url"],{"Host":"elsewhere"},404)):
                with self.assertRaises(HTTPError) as failure:fetch(url,**headers)
                self.assertEqual(failure.exception.code,code);failure.exception.close()
            other=player.open(str(media));player.release(current["token"])
            with self.assertRaises(HTTPError) as revoked:fetch(current["url"])
            self.assertEqual(revoked.exception.code,404);revoked.exception.close()
            media.write_bytes(b"changed")
            with self.assertRaises(HTTPError) as replaced:fetch(other["url"])
            self.assertEqual(replaced.exception.code,410);replaced.exception.close()
            bad=media.with_suffix(".txt");bad.write_bytes(b"private")
            with self.assertRaises(ValueError):player.open(str(bad))

if __name__=="__main__":unittest.main()
