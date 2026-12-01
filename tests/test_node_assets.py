import json
import ntpath
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from node_assets import project_media


class RuntimeMediaTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"Studio"
        self.root.mkdir()
        self.package=self.put("package.json",json.dumps({"main":"main.cjs"}))

    def put(self,name,data="media"):
        p=self.root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(data,"utf8")
        return p

    def discover(self,previous=(),nested=()):
        return {Path(p).relative_to(self.root).as_posix():(why,Path(source).name,present)
                for p,why,source,present in project_media(self.root,self.package,lambda p,a:True,
                {ntpath.normcase(self.root/s) for s in nested},set(previous))}

    def test_catalog_actual_binding_and_negative_controls(self):
        main=self.put("main.cjs","""const {entries:build}=require('./runtime/factory');
        const base=__dirname;
        build({owner:base});
        function unused(){require('./unloaded');}
        const {unused:missing}=require('./runtime/factory');missing({owner:base});
        require('vendor-library');
        """)
        module=self.put("runtime/factory.js","""const p=require('node:path');
        const scenes=[{key:'01'},{key:'02'}];
        function make({owner}){
          return scenes.map(record=>{
            const base=p.join(owner, 'media', record.key);
            return {file:base+'.mp4', poster:base+'.png', tracking:base+'.wav'};
          });
        }
        function notExported({owner}){ return p.join(owner,'private.png'); }
        module.exports={entries:make};
        """)
        self.put("unloaded.js","const p=require('path'); p.join(__dirname,'unused.png');")
        names={f"media/{n}.{ext}" for n in ("01","02") for ext in ("mp4","png")}
        for n in names|{"private.png","unused.png","media/01.wav","media/03.mp4","tmp/01.mp4"}:self.put(n)
        original=module.read_bytes()
        links=self.discover()
        self.assertEqual(set(links),names)
        self.assertEqual(set(links.values()),{("程序作品清单声明的媒体路径","factory.js",1)})
        missing=self.root/"media/01.mp4";missing.unlink()
        self.assertNotIn("media/01.mp4",self.discover())
        self.assertEqual(self.discover([(ntpath.normcase(module),ntpath.normcase(missing))])["media/01.mp4"][-1],0)
        self.assertEqual(module.read_bytes(),original)
        main.write_text("const {entries}=require('./runtime/factory'); entries({owner:process.cwd()});","utf8")
        self.assertFalse(self.discover())

    def test_scopes_nested_projects_and_unsafe_locations(self):
        for n in ("images/ok.png","images/decoy.png","examples/fixture.png","vendor/kit/banner.png","inner/card.png"):
            self.put(n)
        self.put("main.cjs","""const path=require('path');
        const dest=path.join(__dirname,'images','ok.png');
        path.join(__dirname,'examples','fixture.png');path.join(__dirname,'vendor','kit','banner.png');
        path.join(__dirname,'inner','card.png');
        function unrelated(path=other){ path.join(__dirname,'images','decoy.png'); }
        function different(__dirname){path.join(__dirname,'images','decoy.png');}
        function unusedDemo(){path.join(__dirname,'images','decoy.png');}
        const demo=()=>path.join(__dirname,'images','decoy.png');
        function unusedCaller(){demo();unusedDemo();}
        const windowReady=()=>path.join(__dirname,'images','ok.png');
        app.whenReady().then(windowReady);
        const fake={join(){}};fake.join(__dirname,'images','decoy.png');
        require('./bad');require('./loop');
        // path.join(__dirname,'images','decoy.png');
        """)
        self.put("bad.js","x").write_bytes(b"\xff")
        self.put("loop.js","require('./main.cjs');")
        self.assertEqual(set(self.discover(nested=["inner"])),{"images/ok.png"})
        outside=Path(self.temp.name)/"other";outside.mkdir();(outside/"secret.png").write_bytes(b"secret")
        link=self.root/"linked"
        subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",
            "New-Item -ItemType Junction -Path $env:INDEXDESK_TEST_LINK -Target $env:INDEXDESK_TEST_TARGET | Out-Null"],
            env={**os.environ,"INDEXDESK_TEST_LINK":str(link),"INDEXDESK_TEST_TARGET":str(outside)},
            check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            self.put("main.cjs","const path=require('path');path.join(__dirname,'linked','secret.png');")
            self.assertFalse(self.discover())
        finally:link.rmdir()

    def test_module_urls_and_roots(self):
        self.package.write_text('{"main":"entry.js","type":"module"}',"utf8")
        self.put("entry.js","""import './art.mjs'; import {join as place} from 'node:path';
        const active=place(import.meta.dirname,'audio','001.wav');
        const ignored=place(__dirname,'audio','bad.wav');
        """)
        self.put("art.mjs","""const poster=new URL('./poster.webp',import.meta.url);
        function example(URL){return new URL('./fake.webp',import.meta.url);}
        const unknown=new URL('./fake.webp',other.url);""")
        for n in ("poster.webp","fake.webp","audio/001.wav","audio/bad.wav"):self.put(n)
        self.assertEqual(set(self.discover()),{"poster.webp","audio/001.wav"})

if __name__=="__main__":unittest.main()
