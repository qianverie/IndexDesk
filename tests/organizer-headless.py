"""Regression audit of the retired inbox component and organizer RPCs with headless Microsoft Edge and an isolated profile."""
import argparse
from datetime import datetime
from contextlib import closing, ExitStack
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from unittest.mock import patch

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from catalog import Catalog, Everything
from desktop import Desktop
from library import Library


def samples(folder):
    palettes = [
        ("落日", "#f1b982", "#fff0c3", "#ab7069", "#483f58"),
        ("蓝湾", "#b4d4da", "#fff4ca", "#649399", "#315c6d"),
        ("云岭", "#d8c3d5", "#fff4db", "#9686a5", "#53516d"),
        ("松间", "#d4d6b7", "#ffeabc", "#849c80", "#405f5b"),
        ("海岸", "#f6d8b2", "#fff9d8", "#b7a08d", "#756f81"),
    ]
    for i, (name, sky, sun, far, near) in enumerate(palettes):
        image = Image.new("RGB", (640, 400), sky)
        draw = ImageDraw.Draw(image)
        x = 430 - i*55
        draw.ellipse((x, 50, x+84, 134), fill=sun)
        draw.polygon([(0,215),(110,150+i*8),(220,198),(373,112+i*10),(550,208),(640,178),(640,400),(0,400)],fill=far)
        draw.polygon([(0,246),(95,218),(289,284),(425,205),(640,260),(640,400),(0,400)],fill=near)
        image.save(folder / f"截图-{i+1:02d}-{name}.png")
    (folder/"截图-06-损坏.png").write_bytes(b"invalid png")
    for name in ("采访提纲.md","选题笔记.txt","素材清单.csv","交付说明.txt","原始素材.zip","工具安装.msi"):
        (folder/name).write_text(name,encoding="utf8")


def audit(base, output):
    desktop_dir, downloads = base/"Desktop", base/"Downloads"
    desktop_dir.mkdir()
    downloads.mkdir()
    samples(desktop_dir)
    catalog = Catalog(base/"profile")
    library = Library(catalog)
    desktop = Desktop(catalog,library,Everything(catalog.data,"",base/"missing-es.exe"))
    desktop.organizer_config({**desktop.organizer_config(),"archive":str(base/"归档")})
    page_html = base/"app.html"
    # Retain the physical-inbox component's transaction and undo coverage in isolation.
    # The shipped page has its own cold-start and read-only tests in virtual-headless.py.
    legacy = (Path(__file__).resolve().parents[1]/"interface"/"organizer.js").read_text("utf8")
    html = desktop.page_html(organizer=True).replace('<main class="virtual-workspace" data-organizer',
                                                    '<main class="org-main" data-organizer')
    html = html.replace("window.mountVirtualTree(root,c);",
                        'window.mountInboxOrganizer(root,c,p=>view("项目",p),()=>{window.themeHost.bentoHomeMode="overview";organizerHome=false;top();});')
    page_html.write_text(html.replace("</body>", "<script>"+legacy+"</script></body>"), encoding="utf8")
    rpc_names = {"virtual_rules","virtual_projects","preferences","summary","page","dashboard","organizer_workspace","organizer_thumbnail",
                 "index_settings","organizer_targets","organizer_config","organizer_execute","organizer_undo","organizer_history","organizer_open_destination"}
    picked = []
    opened = []
    undo_calls = []
    rpc_names.update(("list_projects", "project_status", "search_projects", "recent_project_visits"))
    scan_failure = False
    def rpc(method, args):
        if method=="organizer_workspace" and scan_failure:
            raise OSError("测试目录扫描失败")
        if method=="organizer_undo": undo_calls.append(args[0])
        if method=="organizer_open_destination":
            with patch("desktop.os.startfile",side_effect=opened.append):
                return desktop.organizer_open_destination(*args)
        if method=="organizer_choose_folder": return str(picked.pop(0))
        if method in rpc_names:
            return getattr(desktop,method)(*args)
        if method=="refresh": return {"id":0,"message":""}
        if method=="job": return {"id":0,"status":"idle"}
        return []
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="msedge",headless=True,args=["--headless=new","--disable-gpu"])
        page=browser.new_page(viewport={"width":1120,"height":700},device_scale_factor=1)
        page.set_default_timeout(7500)
        page.expose_function("bridge",rpc)
        page.add_init_script("window.pywebview={api:new Proxy({}, {get:(_,name)=>(...args)=>bridge(name,args)})}")
        page.goto(page_html.as_uri())
        page.evaluate("window.dispatchEvent(new Event('pywebviewready'))")
        page.locator(".gallery-grid").wait_for()
        assert not (base/"归档").exists()
        page.locator(".gal-thumb img").nth(4).wait_for()
        assert page.locator(".gal-thumb img").count()==5
        def layout():
            return page.locator(".org-main").evaluate("""host=>{
              const root=host.parentElement, visible=e=>e.getBoundingClientRect().width>0;
              const check=(v,msg)=>{if(!v)throw Error(msg)};
              for(const e of [root,host,...root.querySelectorAll('.top,.desk-nav,.stage,.summary-card,.cat-row,.right-panel,.right-head,.dest-strip,.right-foot,.zen-card,.hist-row')].filter(visible)){
                const r=e.getBoundingClientRect();
                check(e.scrollWidth<=e.clientWidth+1 && e.scrollHeight<=e.clientHeight+1,e.className+' overflow '+e.scrollWidth+'/'+e.clientWidth+' '+e.scrollHeight+'/'+e.clientHeight);
                check(r.x>=-1 && r.right<=innerWidth+1 && r.top>=-1 && r.bottom<=innerHeight+1,e.className+' clipped');
              }
              const rect=s=>root.querySelector(s).getBoundingClientRect();
              for(const el of root.querySelectorAll('.desk-nav button,.desk-nav select,.summary-card button,.right-head button,.dest-strip button,.zen-card button,.hist-row button')){
                if(!visible(el)||el.disabled)continue;
                const r=el.getBoundingClientRect(),top=el.getRootNode().elementFromPoint(r.x+r.width/2,r.y+r.height/2);
                check(el.contains(top),'covered action '+el.textContent);
              }
              if(root.querySelector('.stage')){
                check(rect('.left-col').right<rect('.right-panel').left,'pane overlap');
                check(rect('.right-body').bottom<=rect('.right-foot').top+1,'footer overlap');
              }
              const controls=[...root.querySelectorAll('.desk-nav > *, .top .window-controls')].filter(visible);
              for(const [i,el] of controls.entries()){
                const a=el.getBoundingClientRect();
                for(const other of controls.slice(i+1)){
                  const b=other.getBoundingClientRect();
                  check(a.right<=b.left+1||b.right<=a.left+1||a.bottom<=b.top+1||b.bottom<=a.top+1,'toolbar overlap');
                }
              }
              for(const el of root.querySelectorAll('.gal-thumb')){const b=el.getBoundingClientRect();check(Math.abs(b.width/b.height-1.6)<.02,'thumbnail aspect')}
              return [innerWidth,innerHeight];
            }""")
        sizes=[(960,600),(1440,900),(1280,800),(1120,700)]
        def verify_sizes(state):
            for w,h in sizes:
                page.set_viewport_size({"width":w,"height":h})
                assert layout()==[w,h]
                print(state,w,h,"OK",flush=True)
        def shot(name):
            page.screenshot(path=output/(name+"-1120x700.png"))
        def click(action):
            page.locator('[data-do="'+action+'"]').first.click()
        verify_sizes("gallery")
        shot("01-indexdesk2-gallery")
        click("downloads")
        page.locator(".zen-card").wait_for()
        verify_sizes("empty")
        click("desktop")
        page.locator(".cat-row-left").filter(has_text="文档").first.click()
        page.locator(".file-list").wait_for()
        verify_sizes("list")
        shot("02-indexdesk2-list")
        page.locator(".file-row input").first.uncheck()
        assert page.locator("[data-count]").inner_text()=="11"
        click("invert")
        assert page.locator(".file-row input:checked").count()==1
        click("all")
        click("apply")
        page.locator(".zen-card").wait_for()
        assert len(list((base/"归档").rglob("*.*")))==12 and not list(desktop_dir.iterdir())
        verify_sizes("completed")
        shot("03-indexdesk2-zen")
        page.locator(".top [data-action=settings]").click()
        page.locator("#settings[open]").wait_for()
        assert not page.locator('[data-do=last]').is_visible()
        assert page.locator('[data-do=last]').is_disabled()
        shot("settings-blocks-undo")
        page.keyboard.press("Control+z")
        page.locator("#settings [data-cancel-settings]").click()
        assert undo_calls == []
        assert len(list((base/"归档").rglob("*.*"))) == 12 and not list(desktop_dir.iterdir())
        print("PASS settings Ctrl+Z issued zero undo calls and kept all 12 archived files",flush=True)
        page.locator(".top [data-action=theme]").click()
        page.locator("#theme-dialog[open]").wait_for()
        page.keyboard.press("Control+z")
        page.keyboard.press("Escape")
        page.locator("#theme-dialog").wait_for(state="hidden")
        assert not undo_calls and page.locator('[data-do=last]').is_enabled()
        click("openRoot")
        assert opened==[base/"归档"]
        click("history")
        page.locator(".hist-row").wait_for()
        verify_sizes("history")
        shot("04-indexdesk2-history")
        click("undo")
        page.get_by_text("已撤销 12",exact=False).wait_for()
        assert len(list(desktop_dir.iterdir()))==12 and not (base/"归档").exists()
        click("history")
        page.locator(".cat-stack-card").wait_for()
        # Compare both selection states against the bytes actually published.
        destination=base/"归档"/"文档"
        destination.mkdir(parents=True)
        (destination/"a.txt").write_text("occupied")
        names=["a (1).txt","a.txt","b.txt"]
        for name in names:
            (downloads/name).write_text(name)
        padding = [downloads / f"{i:02}.txt" for i in range(59)]
        for path in padding:
            path.write_bytes(b"x")
        click("downloads")
        def target(name,expected):
            row=page.get_by_label("选择 "+name,exact=True).locator("..")
            row.locator('[data-target-path]').filter(has_text=expected).wait_for()
            assert Path(row.locator('[data-target-path]').get_attribute("title")).name==expected

        box = page.locator(".file-row input").nth(59)
        assert box.get_attribute("aria-label") == "选择 a (1).txt"
        group = page.get_by_label("勾选整组 文档")
        apply = page.locator('[data-do="apply"]')

        def remember_focus():
            box.focus()
            return box.evaluate("""el=>{
                el.scrollIntoView({block:'center'});
                const body=el.closest('.right-body');
                window.savedSelection={box:el, body, top:body.scrollTop};
                return body.scrollTop;
            }""")

        def verify_selection(count, checked, ready=True):
            assert page.locator("[data-count]").inner_text() == str(count)
            assert page.locator(".cat-row-count").inner_text() == f"{count} 项"
            assert group.is_checked() == (count == 62)
            assert group.evaluate("el=>el.indeterminate") == (0 < count < 62)
            assert apply.is_enabled() == (bool(count) and ready)
            assert box.is_checked() == checked
            metrics = box.evaluate("""el=>{
                const {box,body,top}=window.savedSelection;
                return [el===box,el.closest('.right-body')===body,el.getRootNode().activeElement===box,
                        body.scrollTop,top];
            }""")
            assert metrics[:3] == [True]*3 and metrics[3] == metrics[4] > 0, metrics
            print("PASS row 60", "selected", count, "same box/container/focus", metrics[:3],
                  "scrollTop", metrics[3], flush=True)

        assert remember_focus() > 0
        target("a.txt", "a (2).txt")
        verify_selection(62, True)
        # Hold the next target reply so focus and the apply lock are checked during the RPC too.
        page.evaluate("""()=>{
            const original=window.bridge;
            window.bridge=async(method,args)=>{
                if(method==='organizer_targets'){
                    window.bridge=original;
                    await new Promise(resolve=>window.releaseTargets=resolve);
                }
                return original(method,args);
            };
        }""")
        page.keyboard.press("Space")
        page.wait_for_function("()=>!!window.releaseTargets")
        verify_selection(61, False, ready=False)
        page.evaluate("window.releaseTargets()")
        target("a.txt", "a (1).txt")
        verify_selection(61, False)
        shot("row-60-unchecked")
        # Occupy the old preview name so a fresh 61-file calculation is observable.
        occupied = destination/"a (1).txt"
        occupied.write_text("occupied during retry")
        page.evaluate("""()=>{
            const original=window.bridge;
            window.targetRequests=[];
            window.bridge=(method,args)=>{
                if(method==='organizer_targets'){
                    targetRequests.push(Object.values(args[0]).flat());
                    if(targetRequests.length===1)
                        return new Promise((_,reject)=>window.rejectTargets=()=>reject(Error('obsolete targets')));
                    window.bridge=original;
                }
                return original(method,args);
            };
        }""")
        page.keyboard.press("Space")
        page.wait_for_function("()=>!!window.rejectTargets")
        verify_selection(62, True, ready=False)
        page.keyboard.press("Space")
        verify_selection(61, False, ready=False)
        page.evaluate("window.rejectTargets()")
        page.wait_for_function("""()=>targetRequests.length===2 ||
            savedSelection.box.getRootNode().querySelector('[data-selection-error]')""")
        requests = page.evaluate("targetRequests")
        assert [len(ids) for ids in requests] == [62, 61], [len(ids) for ids in requests]
        excluded_id = box.get_attribute("data-file")
        assert requests[1] == [i for i in requests[0] if i != excluded_id]
        target("a.txt", "a (2).txt")
        verify_selection(61, False)
        expect(page.locator("[data-selection-error]")).to_have_count(0)
        shot("row-60-stale-failure-recovered")
        print("PASS stale 62-file failure retried latest 61 files and updated collision target", flush=True)
        occupied.unlink()
        page.evaluate("""()=>{
            const original=window.bridge;
            window.bridge=(method,args)=>{
                if(method==='organizer_targets'){
                    window.bridge=original;
                    return Promise.reject(Error('latest targets failed'));
                }
                return original(method,args);
            };
        }""")
        page.keyboard.press("Space")
        expect(page.locator("[data-selection-error]")).to_have_text("latest targets failed")
        verify_selection(62, True, ready=False)
        page.keyboard.press("Space")
        target("a.txt", "a (1).txt")
        verify_selection(61, False)
        expect(page.locator("[data-selection-error]")).to_have_count(0)
        print("PASS latest failure kept apply locked until the next selection succeeded", flush=True)
        page.keyboard.press("Space")
        target("a.txt", "a (2).txt")
        verify_selection(62, True)
        shot("row-60-checked")
        click("invert")
        page.get_by_text("留在原位",exact=True).first.wait_for()
        assert remember_focus() > 0
        verify_selection(0, False)
        page.keyboard.press("Space")
        target("a (1).txt", "a (1).txt")
        verify_selection(1, True)
        page.keyboard.press("Space")
        box.locator("..").get_by_text("留在原位",exact=True).wait_for()
        verify_selection(0, False)
        for path in padding:
            path.unlink()
        click("refresh")
        expect(page.locator(".file-row")).to_have_count(3)
        for include in (False,True):
            click("all")
            box=page.get_by_label("选择 a (1).txt",exact=True)
            target("a.txt","a (2).txt")
            box.uncheck()
            target("a.txt","a (1).txt")
            if include:
                box.check()
                target("a.txt","a (2).txt")
                target("a (1).txt","a (1).txt")
            target("b.txt","b.txt")
            shot("collision-all" if include else "collision-subset")
            click("apply")
            page.get_by_role("heading",name="整理完成").wait_for()
            expected={"a.txt":"occupied","a (1).txt":"a.txt","b.txt":"b.txt"}
            if include: expected.update({"a (1).txt":"a (1).txt","a (2).txt":"a.txt"})
            assert {p.name:p.read_text() for p in destination.iterdir()}==expected
            assert {p.name:p.read_text() for p in downloads.iterdir()}==({} if include else {"a (1).txt":"a (1).txt"})
            page.keyboard.press("Control+z")
            page.locator(".file-list").wait_for()
            assert {p.name:p.read_text() for p in downloads.iterdir()}=={name:name for name in names}
        for name in names:
            (downloads/name).unlink()
        click("desktop")
        print("PASS selected collision targets match published bytes in both subsets; visible Ctrl+Z restores both batches",flush=True)
        # Exercise all eight groups, then the two-group layout and a real subset move.
        for name in ("肖像.jpg","录音.wav","样本.xyz","春季交付.txt"):
            (desktop_dir/name).write_bytes(b"sample")
        click("projects")
        page.locator("textarea").fill("春季：交付")
        click("saveProjects")
        page.locator(".cat-row").nth(7).wait_for()
        verify_sizes("eight groups")
        page.locator("[data-option=days]").select_option("7")
        page.locator(".zen-card").wait_for()
        page.locator("[data-option=days]").select_option("0")
        page.locator(".cat-row").nth(7).wait_for()
        custom = base/"自定义"
        custom.mkdir()
        for name in ("留下.txt","归档.txt","另组.tar"):
            (custom/name).write_text(name,encoding="utf8")
        picked.append(custom)
        click("custom")
        page.get_by_label("选择 留下.txt",exact=True).wait_for()
        assert page.locator(".cat-row").count()==2
        verify_sizes("two groups")
        page.locator("[data-option=layout]").select_option("month")
        page.locator(".dest-code").filter(has_text="文档").wait_for()
        picked.append(base/"文件交付")
        click("destination")
        page.locator(".dest-code").filter(has_text="文件交付").wait_for()
        page.get_by_label("选择 留下.txt",exact=True).uncheck()
        page.get_by_label("勾选整组 压缩包").uncheck()
        click("apply")
        page.get_by_role("heading",name="整理完成").wait_for()
        assert (base/"文件交付"/"归档.txt").is_file()
        assert sorted(p.name for p in custom.iterdir())==["另组.tar","留下.txt"]
        page.keyboard.press("Control+z")
        page.get_by_label("选择 归档.txt",exact=True).wait_for()
        picked.append(base/"新的归档根")
        click("archive")
        page.locator('[data-do="archive"][title$="新的归档根"]').wait_for()
        assert Desktop(catalog,library,None).organizer_config()["archive"]==str(base/"新的归档根")
        assert not (base/"新的归档根").exists()
        (custom/"截图-矢量.svg").write_text("<svg/>",encoding="utf8")
        click("refresh")
        page.get_by_role("button",name="截图",exact=False).first.click()
        page.locator(".gal-thumb").wait_for()
        assert page.locator(".gal-thumb img").count()==0
        # Drive the real selection, confirmation, journal and archive through the UI.
        # Replace only the Shell handoff so every test file stays in this sandbox.
        for month in (3,4):
            tool=downloads/f"tool-{month}.msi"
            tool.write_bytes(tool.name.encode())
            when=datetime(2023,month,15).timestamp()
            os.utime(tool,(when,when))
        (downloads/"legacy.txt").touch()
        os.utime(downloads/"legacy.txt",(-43200,-43200))
        # The saved custom source is now protected. Downloads must still work.
        (custom/"Widget.sln").touch()
        click("downloads")
        march=page.locator(".cat-row-left").filter(has_text="2023-03")
        april=page.locator(".cat-row-left").filter(has_text="2023-04")
        march.click()
        click("recycle")
        april.click()
        assert "2023-04" in page.locator(".dest-code").inner_text()
        assert page.locator('[data-do="recycle"]').inner_text()=="切换为回收站"
        march.click()
        assert page.locator(".dest-code").inner_text()=="Windows 回收站"
        verify_sizes("monthly recycle selection")
        shot("05-indexdesk2-monthly-recycle")
        click("apply")
        dialog=page.get_by_role("dialog")
        dialog.wait_for()
        assert dialog.locator("li").all_text_contents()==[str(Path("安装包")/"2023-03")+" · 1 项"]
        assert "1 组共 1 项" in dialog.inner_text()
        for control in dialog.get_by_role("button").all():
            assert control.evaluate("""el=>{const r=el.getBoundingClientRect();
                return el.contains(el.getRootNode().elementFromPoint(r.x+r.width/2,r.y+r.height/2));}""")
        shot("06-indexdesk2-recycle-confirm")
        click("cancel")
        assert sorted(p.name for p in downloads.iterdir())==["legacy.txt","tool-3.msi","tool-4.msi"]
        click("apply")
        shell=base/"shell-fixture"
        shell.mkdir()
        def recycle(path, *, verify):
            verify()
            assert Path(path).parent==downloads
            Path(path).rename(shell/Path(path).name)
        with patch("organizer.recycle",side_effect=recycle):
            click("confirmRecycle")
            page.get_by_role("heading",name="整理完成").wait_for()
        assert [p.read_bytes() for p in shell.iterdir()]==[b"tool-3.msi"]
        assert (base/"新的归档根"/"安装包"/"2023-04"/"tool-4.msi").is_file()
        assert (base/"新的归档根"/"文档"/"1969-12"/"legacy.txt").is_file()
        # Start with no cached snapshot and an RPC failure. History must read the journal.
        scan_failure=True
        page.reload()
        page.evaluate("window.dispatchEvent(new Event('pywebviewready'))")
        page.get_by_text("测试目录扫描失败",exact=False).first.wait_for()
        click("history")
        page.locator(".hist-row").first.wait_for()
        assert "已完成 3" in page.locator(".hist-row").first.inner_text()
        shot("07-indexdesk2-history-after-scan-error")
        print("PASS two installer months, cancel and confirm, 1969 archive, history after scan failure",flush=True)
        scan_failure=False
        # Each file has one candidate ID. Their two distinct projects have equivalent
        # Windows folder names, so both moves must use the ordinary type route.
        projects=desktop._projects
        project_ids={}
        for title,stem in (("Studio","north"),("STUDIO","south")):
            project_root=base/(stem+" project")
            project_root.mkdir()
            anchor=project_root/"scene.blend"
            anchor.touch()
            pid=projects.create_and_attach(title,str(project_root),str(anchor))
            project_ids[title]=pid
            path=downloads/(stem+".png")
            path.write_bytes(stem.encode())
            with closing(projects.connect()) as db, db:
                db.execute("INSERT INTO member VALUES(?,?,?,'folder','fixture','',1)",
                           (pid,os.path.normcase(str(path)),str(path)))
        assert len(set(project_ids.values()))==2
        projects.display_action(project_ids["STUDIO"],"archive")
        click("downloads")
        page.locator(".dest-code").filter(has_text=str(Path("项目")/"Studio")).wait_for()
        projects.display_action(project_ids["STUDIO"],"restore")
        click("apply")
        page.get_by_role("status").filter(has_text="重新扫描").wait_for()
        assert all((downloads/(stem+".png")).exists() for stem in ("north","south"))
        assert not (base/"新的归档根"/"项目").exists()
        click("refresh")
        page.locator(".gallery-grid").wait_for()
        page.locator("[data-option=layout]").select_option("flat")
        destination=base/"新的归档根"/"图片"
        page.get_by_text(str(destination),exact=True).wait_for()
        assert page.locator(".cat-row").count()==1
        assert set(page.locator(".gal-name").all_text_contents())=={"north.png","south.png"}
        click("apply")
        page.get_by_role("heading",name="整理完成").wait_for()
        for stem in ("north","south"):
            assert (destination/(stem+".png")).read_bytes()==stem.encode()
            assert not (downloads/(stem+".png")).exists()
        assert not (destination.parent/"项目").exists()
        print("PASS separate Studio and STUDIO IDs: north.png and south.png archived by type",flush=True)
        print("PASS protected inactive inbox and rejected stale project preview after restore",flush=True)
        (downloads/"north.png").write_bytes(b"new north")
        projects.display_action(project_ids["STUDIO"], "archive")
        def open_related(pid):
            page.locator('.tabs [data-tab="项目"]').click()
            page.locator('[data-organize-project="'+pid+'"]').click()
        open_related(project_ids["Studio"])
        click("apply")
        page.get_by_role("heading",name="整理完成").wait_for()
        a = desktop.organizer_history()[0]["id"]
        projects.display_action(project_ids["STUDIO"], "restore")
        open_related(project_ids["STUDIO"])
        page.get_by_role("heading", name="此目录没有该项目的待整理文件").wait_for()
        assert page.locator('[data-do="last"]').is_disabled()
        previous = list(undo_calls)
        page.keyboard.press("Control+z")
        click("history")
        page.locator('[data-do="undo"][data-id="'+a+'"]').click()
        page.get_by_text("已撤销 1",exact=False).first.wait_for()
        assert undo_calls == previous + [a]
        print("PASS empty project B ignores Ctrl+Z, explicit history restores A",flush=True)
        click("overview")
        page.locator("[data-first-library]").wait_for()
        for w,h in [*sizes,(650,480)]:
            page.set_viewport_size({"width":w,"height":h})
            grid=page.locator("[data-home]").evaluate("""g=>{
              const cards=[...g.children].filter(el=>el.getClientRects().length);
              const boxes=cards.map(el=>el.getBoundingClientRect());
              return {cols:getComputedStyle(g).gridTemplateColumns.split(' ').length,
                overlap:boxes.some((a,i)=>boxes.slice(i+1).some(b=>a.right>b.left+1&&b.right>a.left+1&&a.bottom>b.top+1&&b.bottom>a.top+1)),
                horizontal:g.scrollWidth>g.clientWidth+1};
            }""")
            assert grid=={"cols":2 if w>=900 else 1,"overlap":False,"horizontal":False},(w,grid)
        page.locator('.tabs [data-tab="文件"]').click()
        for action in ("theme","settings","refresh"):
            control=page.locator(f'.top [data-action="{action}"]')
            control.evaluate("""el=>el.addEventListener('click',e=>{
                el.dataset.hit=String(e.isTrusted);e.stopImmediatePropagation();
            },{capture:true,once:true})""")
            control.click()
            assert control.get_attribute("data-hit")=="true"
        print("PASS empty library grid at five sizes and narrow toolbar hit tests",flush=True)
        browser.close()
        print("PASS overview, preview, selection, transactions and undo",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    args.output.mkdir(exist_ok=True,parents=True)
    # Playwright starts its transport through asyncio's subprocess.Popen.
    original=subprocess.Popen
    class HiddenProcess(original):
        def __init__(self,*args,**kw):
            kw["creationflags"]=kw.get("creationflags",0)|subprocess.CREATE_NO_WINDOW
            super().__init__(*args,**kw)
    with tempfile.TemporaryDirectory(prefix="IndexDesk-Audit-",dir=Path.home(),ignore_cleanup_errors=True) as tmp, ExitStack() as stack:
        base=Path(tmp)
        stack.enter_context(patch("subprocess.Popen",HiddenProcess))
        stack.enter_context(patch.dict(os.environ,{"LOCALAPPDATA":str(base/"local"),"APPDATA":str(base/"roaming")}))
        stack.enter_context(patch("organizer_rules.shell_folder",side_effect=lambda key,default:base/default.name))
        audit(base,args.output)
