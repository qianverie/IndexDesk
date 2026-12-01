"""Exercise web project ownership, media evidence, bundled Blender assets and rescan migration."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from preferences import Preferences
from projects import Projects, bundled_blender_asset
from cleanup import Cleanup


class Catalog:
    def __init__(self, path):
        self.data=path

    def connect(self):
        return sqlite3.connect(self.data/"catalog.sqlite3")


class ProjectAssets(unittest.TestCase):
    def test_owned_declarations_and_stock_migration(self):
        with tempfile.TemporaryDirectory(dir=Path.home()/"Documents") as directory:
            base=Path(directory)
            def put(name,text=""):
                p=base/name
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text(text,"utf8")
                return p

            put("Outer/.git/HEAD","ref: refs/heads/main")
            put("Outer/Nested/.git/HEAD","ref: refs/heads/main")
            artwork=put("Outer/media/001.png")
            responsive=put("Outer/media/002,small.png")
            background=put("Outer/media/background.png")
            font=put("Outer/media/font.woff2")
            poster=put("Shared/poster.png")
            nested_image=put("Outer/Nested/picture.png")
            ignored=put("Outer/media/comment.png")
            unused=put("Outer/media/dead.png")
            script=put("Outer/media/catalog.js", """const MEDIA=[{src:"001.png"}];
                // const BAD=[{src:"comment.png"}];
                function demonstration(){const UNUSED=[{src:"dead.png"}];}
                const template="const X=[{src:'comment.png'}]";""")
            page=put("Outer/studio/view.html",'''<base href="../media/">
                <video poster="../../Shared/poster.png"></video><link rel="stylesheet" href="styles/sheet.css">
                <picture><source srcset="data:image/png;base64,AA 1x, 002,small.png 2x"></picture>
                <script src="catalog.js"></script><template><img src="dead.png"></template>
                <script type="application/json">const x=[{src:"dead.png"}]</script>''')
            css=put("Outer/media/styles/font.css",'''@import "sheet.css";
               @media screen { @font-face { font-family: part; src: url("../font.woff2"); } }
               .art { background-image:url(../background.png) }
               /* .no {background:url(../comment.png)} */''')
            put("Outer/media/styles/sheet.css",'@import url("font.css");')
            put("Outer/Nested/index.html",'<img src="picture.png">')
            put("Outer/media/remote.html",'<base href="https://invalid.example/"><img src="dead.png">')
            put("Outer/dist/example.html",'<img src="../media/dead.png">')

            stock=put("Tools/5.2/scripts/startup/bl_app_templates_system/VFX/startup.blend")
            brush=put("Tools/5.2/datafiles/assets/brushes/essentials_brushes-gp_draw.blend")
            custom=put("Tools/5.2/datafiles/assets/brushes/my-brush.blend")
            lookalike=put("Sketch/5.2/scripts/startup/bl_app_templates_system/VFX/startup.blend")
            catalog=Catalog(base)
            files=[p for p in base.rglob("*") if p.is_file()]
            with closing(catalog.connect()) as db, db:
                db.execute("CREATE TABLE meta (key PRIMARY KEY,value)")
                db.execute("INSERT INTO meta VALUES('time','first')")
                db.execute("CREATE TABLE files(path PRIMARY KEY,name,extension,area,modified,size)")
                db.executemany("INSERT INTO files VALUES(?,?,?,'个人目录','2026-11-30',?)",
                    [(str(p),p.name,p.suffix[1:],p.stat().st_size) for p in files])
            store=Projects(catalog)
            self.assertTrue(store.scan())
            projects={Path(p["anchor"]):p for p in store.list()}
            outer=projects[base/"Outer"]["id"]
            inner=projects[base/"Outer/Nested"]["id"]
            members={Path(m["path"]):m for m in store.detail(outer)}
            for asset,source in [(artwork,script),(poster,page),(background,css),(font,css),(responsive,page)]:
                self.assertTrue(members[asset]["present"])
                self.assertEqual(members[asset]["dependency"],asset==font)
                self.assertIn(str(source),[r["source"] for r in members[asset]["reasons"]])
            for asset in (ignored,unused,nested_image):self.assertNotIn(asset,members)
            self.assertIn(nested_image,{Path(m["path"]) for m in store.detail(inner)})
            self.assertFalse(bundled_blender_asset(str(stock)))
            put("Tools/blender.exe")
            self.assertTrue(bundled_blender_asset(str(stock)))
            self.assertTrue(bundled_blender_asset(str(brush)))
            cleaner=Cleanup(base,base,lambda:{},catalog)
            for path in (stock,brush):
                verdict=cleaner.describe(path,({},set(),{},set()))
                self.assertEqual(verdict["kind"],"protect")
                self.assertIn("Blender",verdict["reason"])
            for path in (custom,lookalike):self.assertFalse(bundled_blender_asset(str(path)))
            pinned=projects[stock]["id"]
            Preferences(base).set_link("project",pinned,{"name":"我的模板"})
            self.assertTrue(store.scan(force=True))
            after={Path(p["anchor"]) for p in store.list()}
            self.assertIn(stock,after)
            self.assertNotIn(brush,after)
            self.assertIn(custom,after)
            self.assertIn(lookalike,after)
            store.attach(pinned,str(artwork))
            Preferences(base).set_link("project",pinned,None)
            self.assertTrue(store.scan(force=True))
            self.assertIn(pinned,{p["id"] for p in store.list()})
            self.assertFalse(store.scan())


if __name__=="__main__":
    unittest.main()
