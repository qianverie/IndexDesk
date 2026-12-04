from contextlib import ExitStack, closing
import ctypes
import inspect
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from desktop import Desktop
from virtual_index import VirtualIndex
from virtual_scan import directory_entries, fixed_volumes


class VirtualTreeTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.c = self.base / "c"
        self.d = self.base / "d"
        self.state = self.base / "state"
        self.c.mkdir()
        self.d.mkdir()
        self.volumes = [("C:", self.c), ("D:", self.d)]
        self.restart()

    def restart(self):
        self.api = Desktop.__new__(Desktop)
        self.api._virtual = VirtualIndex(self.state, lambda: self.volumes)

    def call(self, method, *args):
        res = getattr(self.api, "virtual_" + method)(*args)
        json.dumps(res, allow_nan=False)
        self.assertTrue(res["ok"], res)
        return res["data"]

    def finish(self):
        until = time.monotonic()+30
        while (job := self.call("status"))["state"] in ("scanning", "grouping"):
            self.assertLess(time.monotonic(), until)
            time.sleep(.01)
        self.assertEqual(job["state"], "done", job)
        return self.call("summary")["snapshot"]

    def refresh(self):
        self.call("refresh")
        return self.finish()

    def make(self, root, path, content=None):
        dest = root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        if content is None:
            dest.mkdir(exist_ok=True)
        else:
            dest.write_bytes(content)
        return dest

    def test_fixed_only_all_profiles_pruning_and_markers(self):
        roots = {"C:\\": 3, "D:\\": 4, "E:\\": 5, "F:\\": 2, "G:\\": 3, "H:\\": 6}
        with patch("catalog.ctypes.windll.kernel32.GetDriveTypeW", side_effect=lambda r: roots.get(r, 1)):
            self.assertEqual([d for d,_ in fixed_volumes()], ["C:", "G:"])
        for path in ("Windows", "Program Files", "Program Files (x86)", "ProgramData", "$Recycle.Bin",
                     "System Volume Information", "Recovery", "PerfLogs", "Users/U1/AppData",
                     "other/node_modules", "project/.git", "other/venv", "other/.venv",
                     "other/__pycache__", "other/.cache"):
            self.make(self.c, path+"/secret.txt", b"ignored")
        for path in ("Users/U1/Documents/A.txt", "Users/U2/Downloads/B.txt", "unusual/collection/X.txt"):
            self.make(self.c, path, b"visible")
        for path in ("工程一/.git", "工程二/package.json", "工程三/pyproject.toml"):
            self.make(self.d, path, b"not parsed")
            self.make(self.d, str(Path(path).parent / "main.py"), b"#")
        self.make(self.d, "工程一/build/secret.txt", b"generated")
        self.make(self.c, "project/source.py", b"work")
        self.make(self.c, "package.json", b"loose manifest at the volume root")
        self.make(self.c, "other/Windows/brief.txt", b"ordinary nested business name")
        with (patch("catalog.Everything.command", side_effect=AssertionError("Everything dependency")),
              patch("catalog.Everything.has_tool", side_effect=AssertionError("Everything dependency"))):
            self.refresh()
        rows = self.call("items")["items"]
        self.assertFalse(any(r["name"] == "secret.txt" for r in rows))
        self.assertTrue({"A.txt","B.txt","X.txt","brief.txt"}.issubset({r["name"] for r in rows}))
        eng = {p["title"]: p["id"] for p in self.call("projects")["items"] if p["kind"]=="engineering"}
        self.assertEqual(set(eng), {"project","工程一","工程二","工程三"})
        for title, pid in eng.items():
            self.assertTrue(any(i["kind"]=="folder" and i["name"]==title for i in self.call("project",pid)["items"]))
        self.assertEqual({(r["drive"],r["location"]) for r in rows if r["name"] in ("A.txt","B.txt")},
                         {("C:","文档"),("C:","下载")})

    def test_cross_drive_stems_folders_and_weak_evidence(self):
        for folder in ("章妹子9月货款明细", "H-89新外观新版详情", "奶酪碗", "微信小店订单_20250930", "鸢尾舟"):
            self.make(self.c, "Users/U1/Downloads/"+folder)
        for name in ("章妹子货款明细.xlsx", "章妹子货款照片.jpg", "章妹子_2024.xlsx",
                     "鸢尾舟封面.png", "鸢尾舟物料.xlsx", "Kestrel River - invoice.xlsx"):
            self.make(self.d, "Users/U2/Documents/"+name, b"sample")
        self.make(self.c, "Downloads/Kestrel River - v2.mp4", b"sample")
        self.make(self.c, "Desktop/MoonSparrowBrief.docx", b"sample")
        self.make(self.d, "Documents/MoonSparrowArtwork.png", b"sample")
        for name in ("Report 2025.xlsx","Report 2026.xlsx","新建文件夹 (2)","2025-05-14",
                     "IMG_0001.png","IMG_0002.png","final v2.xlsx","12345678.pdf",
                     "Quarterly.xlsx", "Quartet.xlsx", "合同明细甲方.xlsx", "合同明细乙方.xlsx", "ABC321.png", "ABC322.png"):
            self.make(self.d,"Documents/"+name, b"" if "." in name else None)
        self.refresh()
        projects = {p["title"]:p for p in self.call("projects")["items"]}
        for name, required in (("章妹子",4),("鸢尾舟",3),("Kestrel River",2),("Moon Sparrow",2)):
            page = self.call("project",projects[name]["id"])
            self.assertEqual(page["total"], required, name)
            self.assertEqual({r["drive"] for r in page["items"]}, {"C:","D:"})
        self.assertTrue({"H-89新外观新版详情","奶酪碗","微信小店订单"}.issubset(projects))
        self.assertFalse({"Report","新建文件夹","2025","IMG","final","Quart"}.intersection(projects))
        reject = {"IMG_0001.png","IMG_0002.png","Report 2025.xlsx","Report 2026.xlsx","12345678.pdf",
                  "Quarterly.xlsx","Quartet.xlsx","final v2.xlsx","合同明细甲方.xlsx","合同明细乙方.xlsx","ABC321.png","ABC322.png"}
        self.assertFalse(any(r["projectId"] for r in self.call("items")["items"] if r["name"] in reject))
        filtered = self.call("projects", {"drive":"d:", "category":"文档表格", "keyword":"章妹子"})
        self.assertEqual([(p["title"],p["total"]) for p in filtered["items"]], [("章妹子",2)])
        detail = self.call("project", projects["章妹子"]["id"], {"drive":"D:","subtype":"表格"},1,1)
        self.assertEqual((detail["total"],len(detail["items"])), (2,1))
        self.assertEqual(detail["groups"][0]["types"],[{"subtype":"表格","total":2}])

    def test_incremental_modification_directory_removal_and_rules_after_restart(self):
        file = self.make(self.c,"Orders Blue/A.txt",b"one")
        obsolete = self.make(self.d,"Old Nest/B.txt",b"two")
        new = self.make(self.d,"Empty Cove")
        for directory in (file.parent, obsolete.parent, new):
            os.utime(directory, (1600000000,1600000000))
        first = self.refresh()
        self.restart()
        self.assertEqual(self.call("summary")["snapshot"],first)
        warm = self.refresh()
        self.assertTrue(all(s["changed"]==0 and s["reused"]==s["directories"] for s in warm["drives"].values()))
        stamp = file.parent.stat()
        file.write_bytes(b"changed without parent time")
        os.utime(file.parent,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        obsolete.unlink()
        obsolete.parent.rmdir()
        self.make(new,"fresh.txt",b"fresh")
        updated = self.refresh()
        self.assertGreater(updated["removedDirectories"],0)
        rows = {r["name"]:r for r in self.call("items")["items"]}
        self.assertNotIn("B.txt",rows)
        self.assertEqual(rows["A.txt"]["size"],len(b"changed without parent time"))
        self.assertIn("fresh.txt",rows)
        rules = self.call("save_rules",[str(self.c),str(new)],[str(file.parent)])
        self.assertTrue(self.call("summary")["snapshot"]["needsRefresh"])
        self.restart()
        self.assertEqual(self.call("rules"), rules)
        self.assertFalse(self.refresh()["needsRefresh"])
        self.assertNotIn("A.txt",{r["name"] for r in self.call("items")["items"]})
        self.assertIn("fresh.txt",{r["name"] for r in self.call("items",{"location":"自定义目录"})["items"]})
        self.call("save_rules",[str(new/"fresh.txt")],[])
        self.refresh()
        self.assertEqual([r["name"] for r in self.call("items")["items"]], ["fresh.txt"])

    def test_replacing_a_directory_with_a_file_at_the_same_path(self):
        path = self.make(self.d, "Raven Peak")
        self.refresh()
        path.rmdir()
        path.write_bytes(b"replacement")
        self.refresh()
        self.assertEqual(self.call("items")["items"][0]["kind"], "file")
        path.unlink()
        path.mkdir()
        self.refresh()
        self.assertEqual(self.call("items")["items"][0]["kind"], "folder")

    def test_background_dedup_atomic_publish_and_aborted_process(self):
        self.make(self.c,"Cold.bin",b"one")
        self.refresh()
        old = self.call("summary")["snapshot"]["jobId"]
        arrived, release = threading.Event(), threading.Event()
        def gated(path, volume):
            arrived.set()
            if not release.wait(8):
                raise RuntimeError("test timeout")
            return directory_entries(path, volume)
        self.make(self.c,"New.bin",b"two")
        with patch("virtual_scan.directory_entries", side_effect=gated):
            job = self.call("refresh")
            self.assertTrue(arrived.wait(3))
            self.restart()
            other = self.call("refresh")
            self.assertEqual((other["started"],other["jobId"]), (False,job["jobId"]))
            try:
                self.assertEqual(self.call("summary")["snapshot"]["jobId"],old)
                self.assertNotIn("New.bin",{r["name"] for r in self.call("items")["items"]})
                self.call("edit","create",None,None,"During scan")
                self.call("save_rules",[str(self.c)],[])
            finally:
                release.set()
            self.assertTrue(self.finish()["needsRefresh"])
        self.assertIn("New.bin",{r["name"] for r in self.call("items")["items"]})
        from virtual_index import put
        with self.api._virtual.settings_db() as db:
            put(db,"job",{**job,"jobId":"aborted","state":"scanning"})
        self.assertEqual(self.call("status")["state"],"interrupted")
        with self.api._virtual.settings_db() as db:
            put(db,"job",{**job,"state":"grouping"})
        self.assertEqual(self.call("status")["state"],"done")
        self.assertFalse(self.refresh()["needsRefresh"])

    def test_cloud_reparse_denied_vanished_and_long_paths(self):
        loop = self.c/"loop"
        subprocess.run(["cmd","/d","/c","mklink","/J",str(loop),str(self.c)],check=True,
                       capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(loop.rmdir)
        path = self.make(self.d,"/".join(["longsection"*4]*7)+"/accepted.txt",b"long")
        for name in ("Denied","Vanished","Offline","Cloud","Recall"):
            self.make(self.c,name)
        def entries(folder, volume):
            if folder.name=="Denied":
                raise PermissionError()
            if folder.name=="Vanished":
                raise FileNotFoundError()
            self.assertNotIn(folder.name, {"loop","Offline","Cloud","Recall"})
            return [(n, a|{"Offline":0x1000,"Cloud":0x40000,"Recall":0x400000}.get(n,0), s,t)
                    for n,a,s,t in directory_entries(folder, volume)]
        with patch("virtual_scan.directory_entries",side_effect=entries):
            c = self.refresh()["drives"]["C:"]
        self.assertEqual((c["denied"],c["vanished"]), (1,1))
        self.assertGreaterEqual(c["pruned"],4)
        self.assertGreater(len(str(path)),260)
        self.assertIn(str(path), {r["path"] for r in self.call("items")["items"]})
        with self.assertRaises(ValueError):
            directory_entries(self.d, "different-volume")

    def test_state_exclusion_and_strict_zero_source_writes_actions_and_persistence(self):
        self.state = self.c/"private-state"
        self.restart()
        root = self.make(self.c,"Neon Ember")
        file = self.make(root,"invoice.xlsx",b"payload")
        empty = self.make(root,"Amber Yarrow")
        tmp = self.make(self.d,"Downloads/stale.tmp",b"left")
        part = self.make(self.d,"Downloads/stale.crdownload",b"left")
        self.make(self.d,"Downloads/fresh.tmp",b"active")
        for p in (tmp, part):
            os.utime(p,(time.time()-10*86400,)*2)
        def snapshot():
            return {str(p): (None if p.is_dir() else p.read_bytes(),p.stat().st_mtime_ns)
                    for source in (self.c,self.d) for p in (source,*source.rglob("*"))
                    if not p.is_relative_to(self.state)}
        before = snapshot()
        with ExitStack() as blocked:
            from cleanup import kernel
            create_file = kernel.CreateFileW
            def audited_handle(name, access, share, security, disposition, flags, template):
                self.assertEqual((access, disposition), (0x81, 3))  # LIST_DIRECTORY | READ_ATTRIBUTES, OPEN_EXISTING
                self.assertTrue(flags & 0x00200000 and flags & 0x00100000)
                self.assertTrue(Path(name).is_dir())
                return create_file(name,access,share,security,disposition,flags,template)
            opens = blocked.enter_context(patch.object(kernel,"CreateFileW",side_effect=audited_handle))
            for target in ("os.rename", "os.replace", "os.remove", "os.unlink", "os.mkdir", "os.rmdir", "os.link",
                           "os.symlink","os.utime","os.chmod","os.open","io.open","cleanup.rename_object",
                           "windows_shell.recycle","organizer.recycle",
                           "os.startfile","subprocess.Popen","pathlib.Path.read_bytes","pathlib.Path.read_text",
                           "builtins.open"):
                blocked.enter_context(patch(target, side_effect=AssertionError(target)))
            self.refresh()
            self.assertFalse(any(r["path"].startswith(str(self.state)) for r in self.call("items")["items"]))
            project = self.call("edit","create",None,None,"Editorial")["projectId"]
            self.call("edit","rename",project,None,"Orchard")
            self.call("edit","pin_project",project,None,True)
            for p in (file, empty):
                self.call("edit","assign",project,str(p))
            self.call("edit","pin_path",None,str(file),True)
            self.call("edit","hide",None,str(empty),True)
            self.restart()
            self.refresh()
            self.assertEqual(self.call("projects")["items"][0]["title"],"Orchard")
            self.assertEqual(self.call("project",project)["total"],1)
            self.assertEqual(self.call("project",project,{"visibility":"hidden"})["items"][0]["path"],str(empty))
            self.call("edit","hide",None,str(empty),False)
            self.assertEqual(self.call("project",project)["items"][0]["path"],str(file))
            self.call("edit","remove",None,str(file))
            self.assertEqual(self.call("project",project)["total"],1)
            self.call("edit","automatic",None,str(file))
            self.call("edit","pin_project",project,None,False)
            self.call("edit","pin_path",None,str(file),False)
            self.call("edit","delete",project)
            self.assertEqual(self.api.virtual_project(project)["error"]["code"],"not_found")
            self.assertEqual({r["path"] for r in self.call("residue")["items"]},{str(part),str(tmp)})
            self.assertGreater(opens.call_count,0)
        with patch("os.startfile") as launch, patch("subprocess.Popen") as explorer, \
                patch.object(self.api,"_clipboard") as clipboard, patch("virtual_api.openable_types",return_value={"xlsx"}):
            self.call("action","open_file",str(file))
            self.call("action","open_directory",str(file))
            self.call("action","open_directory",str(empty))
            self.call("action","locate",str(tmp))
            self.call("action","copy_path",str(file))
            self.assertEqual([c.args[0] for c in launch.call_args_list],list(map(str,(file,root,empty))))
            explorer.assert_called_once_with(["explorer.exe","/select,",str(tmp)], creationflags=subprocess.CREATE_NO_WINDOW)
            clipboard.assert_called_once_with(str(file))
        self.assertEqual(before,snapshot())
        self.assertFalse(any(p.suffix.lower()==".lnk" for p in self.base.rglob("*")))

    def test_manual_destination_survives_missing_anchor_and_recovery_from_scan_failure(self):
        root = self.make(self.c,"Distant Beacon")
        file = self.make(self.d,"Documents/lone.txt",b"keep")
        self.refresh()
        pid = self.call("projects")["items"][0]["id"]
        self.call("edit","assign",pid,str(file))
        root.rmdir()
        with self.assertLogs("virtual_index",level="ERROR"), patch("virtual_scan.build_projects",side_effect=RuntimeError()):
            self.call("refresh")
            until = time.monotonic()+8
            while self.call("status")["state"] in ("scanning","grouping"):
                self.assertLess(time.monotonic(), until)
                time.sleep(.01)
        self.assertEqual(self.call("status")["state"],"failed")
        self.assertIn(str(root),{r["path"] for r in self.call("items")["items"]})
        self.restart()
        self.refresh()
        page = self.call("project",pid)
        self.assertEqual((page["project"]["title"],page["total"]),("Distant Beacon",1))
        self.assertEqual(self.call("projects",{"drive":"D:"})["items"][0]["id"],pid)
        self.call("edit","hide",None,str(file),True)
        self.assertEqual(self.call("projects",{"visibility":"hidden"})["items"][0]["total"],1)
        self.assertEqual(self.call("types",{"visibility":"hidden"})[0]["total"],1)
        self.call("edit","delete",pid)
        self.make(self.c,"Distant Beacon")
        self.refresh()
        self.assertEqual(self.api.virtual_project(pid)["error"]["code"],"not_found")

    def test_filter_totals_type_tree_and_bad_input(self):
        self.assertEqual(inspect.getfullargspec(self.api.virtual_project).args,
                         ["self","project_id","filters_value","offset","limit"])
        for i in range(12):
            self.make(self.c,"Orchid Bay/file"+str(i)+".txt",b"fixture")
        self.refresh()
        page = self.call("items",{"drive":"C:","extension":".TXT"},3,4)
        self.assertEqual((page["total"],len(page["items"])), (12,4))
        following = self.call("items",{"drive":"C:","extension":"txt"},7,4)
        self.assertFalse({r["path"] for r in page["items"]}.intersection(r["path"] for r in following["items"]))
        self.assertEqual(self.call("items",None,1000,4)["items"],[])
        self.assertEqual(self.call("types",{"category":"文档表格"}),page["groups"])
        self.assertEqual(self.call("locations",{"category":"文档表格"})[0]["total"],12)
        self.assertEqual(self.call("projects",{"keyword":"%_"})["total"],0)
        for method, args in [
            ("items",(None,-1,10)),("projects",(None,0,201)),("items",({},True,9)),
            ("project",("invalid",)),("items",({"surprise":0},)),("items",({"drive":"C"},)),
            ("save_rules",(["D:relative"],[])),("save_rules",([r"\\server\share"],[])),
            ("save_rules",([r"C:\a\..\b"],[])),("save_rules",([r"Z:\unavailable"],[])),
            ("edit",("create",None,None," ")),("edit",("assign","bad","relative")),
            ("edit",("delete","topic-"+"f"*32)),("action",("locate",str(self.base/"unindexed"))),
            ("residue",(True,)),("action",("delete",str(self.c))),
        ]:
            with self.subTest(method=method,args=args):
                self.assertFalse(getattr(self.api,"virtual_"+method)(*args)["ok"])

    def test_literal_search_survives_incremental_replacement_and_manual_override(self):
        p = self.make(self.c,"Deep Blue/支出%_Report-Alpha.xlsx",b"first")
        self.refresh()
        manual = self.call("edit","create",None,None,"Review Group")["projectId"]
        self.call("edit","assign",manual,str(p))
        for text in ("支出","%_R","report-alpha","支出%_Report"):
            self.assertEqual(self.call("items",{"keyword":text})["total"],1)
            self.assertEqual(self.call("projects",{"keyword":text})["items"][0]["id"],manual)
        self.assertEqual(self.call("projects",{"keyword":"Review Group"})["items"][0]["total"],1)
        self.assertEqual(self.call("items",{"keyword":'" OR 1=1 --'})["total"],0)
        new = p.with_name("entirely-different.pdf")
        p.rename(new)
        self.refresh()
        self.assertEqual(self.call("items",{"keyword":"report-alpha"})["total"],0)
        self.assertEqual(self.call("items",{"keyword":"different.pdf"})["items"][0]["path"],str(new))

    def test_package_layouts_and_targeted_include(self):
        selected = self.make(self.c, ".hidden/node_modules/client/A.txt", b"selected")
        for name in (".hidden/node_modules/other/B.txt","Conda/conda-meta/history","Conda/envs/X/C.txt",
                     "Scoop/apps/X/D.txt","Scoop/shims/E.txt","Scoop/buckets/F.txt",
                     "Chocolatey/bin/choco.exe","Chocolatey/lib/X/G.txt","go/pkg/mod/H.txt",
                     "Game/UnityPlayer.dll","Game/Test.exe","Game/Test_Data/I.txt",
                     "Browser/resources.pak","Browser/libEGL.dll","Browser/resources/J.txt",
                     "Windows/.hidden/K.txt","Ordinary/go/notes.txt","Ordinary/resources/art.png"):
            self.make(self.c, name, b"x")
        with patch("virtual_scan.directory_entries", wraps=directory_entries) as enum:
            self.refresh()
        visited = {c.args[0] for c in enum.call_args_list}
        for path in (".hidden","Conda/envs","Scoop/apps","Chocolatey/lib","go/pkg/mod",
                     "Game/Test_Data","Browser/resources","Windows"):
            self.assertNotIn(self.c/path,visited)
        self.assertIn(self.c/"Ordinary/resources",visited)
        self.assertIn(self.c/"Ordinary/go",visited)
        self.call("save_rules",[str(selected.parent),str(self.c/"Windows/.hidden")],[])
        self.refresh()
        paths = {r["path"] for r in self.call("items")["items"]}
        self.assertEqual(paths, {str(selected),str(selected.parent)})

    def test_reused_tokens_and_specific_phrases(self):
        for i in range(14):
            self.make(self.c, f"docs/{i}/Universal {chr(65+i)}.pdf", b"")
            self.make(self.c, f"docs/{i}/Thumbnail.jpg", b"")
        for part in ("Tiny Clover map.png","Tiny Clover brief.xlsx","Tiny Bay invoice.pdf","Tiny Bay logo.png"):
            self.make(self.d,"docs/"+part,b"")
        self.refresh()
        projects = {p["title"]:p["total"] for p in self.call("projects")["items"]}
        self.assertEqual(projects, {"Tiny Clover":2,"Tiny Bay":2})

    def test_distinctive_folder_keeps_many_different_suffixes(self):
        self.make(self.c, "Downloads/浮光舟")
        for i in range(20):
            self.make(self.d, f"Documents/{i}/浮光舟{chr(0x4e10+i)}稿.xlsx", b"")
            self.make(self.d, f"Documents/{i}/Kit/data.tmp", b"")
        self.refresh()
        projects = {p["title"]:p["total"] for p in self.call("projects")["items"]}
        self.assertEqual(projects["浮光舟"],21)
        self.assertNotIn("Kit",projects)

    def test_interruption_after_committed_batch(self):
        self.make(self.c, "initial.txt", b"")
        before = self.refresh()
        for i in range(140):
            self.make(self.c, f"sub{i}/item.pdf", b"")
        script = """
import os,sys,time
from pathlib import Path
from virtual_index import VirtualIndex
import virtual_scan
source = virtual_scan.directory_entries
calls = 0
def abort(path,volume):
    global calls
    calls += 1
    if calls == 135:
        os._exit(79)
    return source(path,volume)
virtual_scan.directory_entries = abort
index = VirtualIndex(sys.argv[1],lambda:[("C:",Path(sys.argv[2]))])
index.refresh()
time.sleep(20)
"""
        with self.api._virtual.database() as reader:
            proc = subprocess.run([sys.executable,"-B","-c",script,str(self.state),str(self.c)],
                                  creationflags=subprocess.CREATE_NO_WINDOW, timeout=30, check=False)
            self.assertEqual(proc.returncode,79)
            self.restart()
            self.assertEqual(self.call("status")["state"],"interrupted")
            self.assertEqual(self.call("summary")["snapshot"]["jobId"],before["jobId"])
            self.assertEqual(self.call("items")["total"],1)
            self.refresh()
            self.assertEqual(reader.execute("SELECT count(*) FROM item").fetchone()[0],1)
        self.assertEqual(self.call("items",{"extension":"pdf"})["total"],140)

    def test_old_schema_query_and_rebuild(self):
        import sqlite3
        from virtual_index import slot
        p = self.make(self.c, "合同%_Az😀.pdf", b"")
        self.refresh()
        pid = self.call("edit","create",None,None,"Planning")["projectId"]
        self.call("edit","assign",pid,str(p))
        with self.api._virtual.settings_db() as prefs:
            active = self.api._virtual.slot_path(slot(prefs)[0])
        with closing(sqlite3.connect(active)) as db:
            db.executescript("""
                DROP TRIGGER add_pairs; DROP TRIGGER remove_pairs; DROP TABLE path_pairs;
                DROP INDEX member_page;
                CREATE INDEX item_type ON item(category,subtype);
                CREATE INDEX item_project ON item(project_id,category,subtype,name);
                CREATE VIRTUAL TABLE path_search USING fts5(path,content='item',tokenize='trigram',detail=none);
                INSERT INTO path_search(path_search) VALUES ('rebuild');
                CREATE TRIGGER index_path AFTER INSERT ON item BEGIN SELECT 1; END;
                CREATE TRIGGER forget_path AFTER DELETE ON item BEGIN SELECT 1; END;
            """)
        # Phase 1 has only the original inventory filename and no slot pointer.
        with (closing(sqlite3.connect(active)) as src,
              closing(sqlite3.connect(self.api._virtual.inventory)) as dest):
            src.backup(dest)
        with self.api._virtual.settings_db() as prefs:
            prefs.execute("DELETE FROM settings WHERE key='published'")
        self.restart()
        for phase in range(2):
            for word in ("合同","%_","aZ","😀.","%",str(p.parent)[-1]+chr(92)):
                self.assertEqual(self.call("items",{"keyword":word})["total"],1)
            self.assertEqual(self.call("project",pid)["total"],1)
            if phase == 0:
                self.restart()
                self.refresh()

    def test_alternate_enumerator_and_main_entrypoint(self):
        from virtual_scan import kernel
        from overview_fixture import overview_fixture
        import main
        self.make(self.c,"Sample.txt",b"metadata")
        native_info = kernel.GetFileInformationByHandleEx
        def unsupported(handle, code, buf, length):
            if code == 14:
                ctypes.set_last_error(50)
                return 0
            return native_info(handle,code,buf,length)
        with patch.object(kernel,"GetFileInformationByHandleEx",side_effect=unsupported):
            self.assertEqual([r[0] for r in directory_entries(self.c)],["Sample.txt"])
        profile = self.base/"old"
        profile.mkdir()
        with overview_fixture(profile) as (api,_):
            self.assertEqual(api.virtual_summary()["data"]["projectCount"],0)
            self.assertEqual(api._virtual.home,api._catalog.data)
            with (patch("virtual_index.VirtualIndex",return_value=self.api._virtual),
                  patch.object(sys,"argv",["main.py","--virtual-refresh","--data-dir",str(self.state)]),
                  patch("builtins.print") as output, patch("desktop.Desktop.run",side_effect=AssertionError("GUI"))):
                main.main()
            self.assertEqual(json.loads(output.call_args.args[0])["drives"]["C:"]["files"],1)
