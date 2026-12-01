from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from desktop import Desktop
from catalog import Catalog
from library import Entry, Library, SCHEMA_VERSION
from preferences import Preferences


class LaunchMatchTest(unittest.TestCase):
    def test_long_quoted_paths_keep_the_filename_in_library_and_project_search(self):
        root=Path(self.enterContext(TemporaryDirectory()))
        catalog=Catalog(root)
        library=Library(catalog)
        desktop=object.__new__(Desktop)
        desktop._catalog=catalog
        desktop._preferences=Preferences(root)
        desktop._projects=Mock()
        directory=root.joinpath(*(["same directory"]*32))
        paths=[str(directory/name) for name in ("01.txt","02.txt")]
        with closing(library.connect()) as db, db:
            db.execute("CREATE TABLE entries(key,name,kind,category,extension,path,target,preview,area,size,modified,searchable)")
            db.execute("INSERT INTO library_meta VALUES('schema',?)",(SCHEMA_VERSION,))
            for path in paths:
                item=Entry("file:"+path.lower(),Path(path).name,"文件","文档","txt",path,"","","",3,"")
                db.execute("INSERT INTO entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",item.values())
        query='"'+paths[1].replace("\\","/")+'"'
        matches=library.page(desktop._filter({"text":query,"typeFirst":True}),0,10)[2]
        self.assertEqual([row.path for row in matches],[paths[1]])
        desktop.search_projects(query)
        desktop._projects.search.assert_called_once_with(paths[1],False)

    def test_opening_one_pin_only_resolves_that_target(self):
        root=Path(self.enterContext(TemporaryDirectory()))
        desktop=object.__new__(Desktop)
        desktop._preferences=Preferences(root)
        desktop._preferences.set_link("project","unrelated",{"name":"Other"})
        desktop._preferences.set_link("path",str(root),{"name":"Here","folder":True})
        desktop._disk_search_secret=b"test"
        desktop.disk_file_action=Mock()
        desktop.open_pinned_path(str(root))
        desktop.disk_file_action.assert_called_once_with("open",str(root),desktop._disk_access(str(root)))

    def test_installed_windows_targets_and_user_choices(self):
        from library import WINDOWS_APP_QUERIES, LibraryFilter
        tmp=self.enterContext(TemporaryDirectory())
        lib=Library(Catalog(Path(tmp)))
        with closing(lib.connect()) as db:
            db.execute("CREATE TABLE entries(key,name,kind,category,extension,path,target,preview,area,size,modified,searchable)")
            db.execute("INSERT INTO library_meta VALUES('schema',?)",(SCHEMA_VERSION,))
            db.execute("CREATE VIRTUAL TABLE search_trigrams USING fts5(searchable,tokenize='trigram')")
            for name in ("设置","照片"):
                native=WINDOWS_APP_QUERIES[name]
                path=native.removeprefix("app:")
                other=str(Path.home()/"Desktop"/(name+".lnk"))
                key="shortcut:"+other.lower()
                db.executemany("INSERT INTO entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",[
                    Entry(key,name,"应用","其他应用","lnk",other,"","", "",None,"").values(),
                    Entry(native,name,"应用","其他应用","",path,"","", "",None,"").values()])
                db.execute("INSERT INTO search_trigrams(rowid,searchable) SELECT rowid,searchable FROM entries WHERE name=?",(name,))
                db.commit()
                def found(query,preferred=()):
                    filters=LibraryFilter(text=query,type_first=True,relevance=True,preferred_apps=preferred,work_titles=())
                    return [item.key for item in lib.page(filters,0,8)[2]]
                self.assertEqual(found(name),[native,key])
                self.assertEqual(found(name,(key,)),[key,native])
                self.assertEqual(found("Windows "+name,(key,)),[native])
                self.assertEqual(found('"'+other+'"'),[key])
                db.execute("DELETE FROM search_trigrams WHERE rowid IN (SELECT rowid FROM entries WHERE key=?)",(native,))
                db.execute("DELETE FROM entries WHERE key=?",(native,))
                db.commit()
                self.assertEqual(found(name),[key])
                self.assertFalse(found("Windows "+name))

    def test_preferred_entry_for_equal_name_and_pinyin(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            catalog=Catalog(root)
            lib=Library(catalog)
            prefs=Preferences(root)
            desk=object.__new__(Desktop)
            desk._catalog=catalog
            desk._preferences=prefs
            custom=root/"我的快捷方式"
            paths=[custom/"微信.lnk",root/"工作"/"Weixin.exe",root/"临时"/"微信.lnk",
                   custom/"微信管理.lnk",root/"普通.txt",custom/"嵌套"/"微信.lnk"]
            names=["微信","Weixin","微信","微信管理","weixin","微信"]
            rows=[]
            for p,name in zip(paths,names):
                is_file=p.suffix==".txt"
                kind="文件" if is_file else "应用"
                key=("shortcut:" if p.suffix==".lnk" else "file:" if is_file else "app:")+str(p).lower()
                rows.append(Entry(key,name,kind,"文档" if is_file else "办公",p.suffix[1:],str(p),"","","",3,"2026-01-01"))
            with closing(lib.connect()) as db, db:
                db.execute("create table entries(key text primary key,name,kind,category,extension,path,target,preview,area,size,modified,searchable)")
                db.executemany("insert into entries values(?,?,?,?,?,?,?,?,?,?,?,?)",[r.values() for r in rows])
                db.execute("insert into library_meta values('schema',?)",(SCHEMA_VERSION,))
            def first(q):
                f=desk._filter({"text":q,"typeFirst":True})
                return lib.page(f,0,8)[2][0].path
            with patch("desktop.desktop_directories",return_value=[custom]):
                self.assertEqual(first("weixin"),str(paths[0]))
                self.assertEqual(first("wx"),str(paths[0]))
                prefs.launched(rows[1].key)
                self.assertEqual(first("weixin"),str(paths[1]))
                prefs.save({"pinned":[rows[3].key,rows[0].key]})
                self.assertEqual(first("weixin"),str(paths[0]))
                self.assertEqual(first('"'+str(paths[1])+'"'),str(paths[1]))
                self.assertEqual(first(str(paths[4])),str(paths[4]))

if __name__=="__main__":
    unittest.main()
