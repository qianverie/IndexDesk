"""Exercise the shipped virtual tree through Desktop RPCs in a private headless Edge."""
import argparse
from collections import Counter
from contextlib import closing, ExitStack
from io import BytesIO
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from PIL import Image, ImageColor
from playwright.sync_api import expect, sync_playwright

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from overview_fixture import overview_fixture
from run_virtual_unittest import guard_desktop
from virtual_index import VirtualIndex
import virtual_scan


def rpc(api, name, *args):
    result = getattr(api, "virtual_" + name)(*args)
    assert result["ok"], result
    return result["data"]


def inventory(base, api, stack):
    """Enumerate real files under two private roots. Only the second drive address is simulated."""
    local = base / "工作盘"
    drive_root = base / "资料盘"
    archive = drive_root / "工作资料"
    drive = Path("D:/")
    remote = drive / "工作资料"
    files = [
        (local, "Documents/鸢尾舟/春季发布提纲.txt"), (local, "Documents/鸢尾舟/交付预算.xlsx"),
        (local, "Desktop/鸢尾舟封面.png"), (archive, "设计部/鸢尾舟/视觉规范.pdf"),
        (archive, "设计部/鸢尾舟/海报终稿.jpg"), (archive, "影音/春季片头.mp4"),
        (archive, "影音/现场采访.wav"), (archive, "工程/素材校验器/pyproject.toml"),
        (archive, "工程/素材校验器/校验清单.py"), (local, "Downloads/往期素材.zip"),
        (local, "Downloads/未完成的预览.crdownload"), (local, "Downloads/转码缓存.tmp"),
        (local, "Downloads/今天的下载.tmp"), (local,"Pictures/春季色板.png"),
    ]
    for idx in range(68):
        files.append((archive, f"拍摄记录/现场记录-{idx+1:03}.txt"))
    for root, name in files:
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(name, encoding="utf8")
    for name in ("未完成的预览.crdownload", "转码缓存.tmp"):
        os.utime(local/"Downloads"/name, (time.time()-21*86400,)*2)
    def mapping(path):
        return drive_root / path.relative_to(drive) if path.is_relative_to(drive) else path
    entries, volume = virtual_scan.directory_entries, virtual_scan.volume_name
    gate = threading.Event()
    gate.set()

    def read(path, vol):
        if not gate.wait(25):
            raise RuntimeError("fixture refresh gate timed out")
        return entries(mapping(path), vol)

    stack.enter_context(patch.object(virtual_scan, "directory_entries", read))
    stack.enter_context(patch.object(virtual_scan, "volume_name", lambda p: volume(mapping(p))))
    api._virtual = VirtualIndex(api._catalog.data, lambda: [("C:", local), ("D:", drive)])
    rpc(api, "save_rules", [str(local), str(remote)], [str(remote/"缓存")])
    rpc(api, "refresh")
    while rpc(api, "status")["state"] in ("scanning", "grouping"):
        time.sleep(.03)
    assert rpc(api, "status")["state"] == "done"
    project = rpc(api, "edit", "create", None, None, "鸢尾舟 · 春季发布")["projectId"]
    for parent, name in files[:7]:
        shown = (remote if parent == archive else parent)/name
        rpc(api, "edit", "assign", project, str(shown))
    for path in (local/"Documents/鸢尾舟", remote/"设计部/鸢尾舟"):
        rpc(api, "edit", "assign", project, str(path))
    rpc(api, "edit", "pin_project", project, None, True)
    rpc(api, "edit", "pin_path", None, str(local/"Documents/鸢尾舟/春季发布提纲.txt"), True)
    for p in rpc(api,"projects")["items"]:
        if p["kind"] in ("engineering","topic") and p["total"]:
            rpc(api,"edit","pin_project",p["id"],None,True)
            rpc(api,"edit","rename",p["id"],None,"阶段资料 · "+p["title"])
    recorded=0
    for team in ("内容策划", "视觉设计", "影像制作", "渠道运营", "供应协作", "展务跟进"):
        for name in ("春季上新", "新品发布", "品牌年鉴", "线下市集", "季度交付"):
            group=rpc(api, "edit", "create", None, None, f"{team} · {name}")["projectId"]
            for _ in range(2):
                recorded+=1
                rpc(api,"edit","assign",group,str(remote/f"拍摄记录/现场记录-{recorded:03}.txt"))
    return local, archive, project, gate


def luminance(color):
    channels = [v/255 for v in color]
    return sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
               for w,v in zip((.2126,.7152,.0722),channels))


def audit(base, output, stack, retry_only=False):
    api, _ = stack.enter_context(overview_fixture(base))
    local, archive, project, gate = inventory(base, api, stack)
    api._library.rebuild(lambda _: None, apps_only=True)
    api._preferences.save({"theme":"bento", "auto_refresh":False, "bento_motion":"reduced"})
    source = lambda: {str(p): (p.stat().st_size, p.stat().st_mtime_ns, p.read_bytes())
                      for root in (local,archive) for p in root.rglob("*") if p.is_file()}
    before = source()
    anchor=local/"Documents/鸢尾舟"
    legacy=api._projects.create_and_attach("发布素材交接",str(anchor),str(anchor/"春季发布提纲.txt"))
    endpoints={method.__name__:method for method in api._virtual_methods()}
    calls, dispatches, faults = Counter(), [], []
    break_action = set()
    menu_rows, menu_offsets, details = [], [], []
    anchor_detail_fault = {}
    fail_search = None

    def bridge(name, args):
        nonlocal fail_search
        calls[name] += 1
        if name == "virtual_projects" and fail_search and args[0] == {"keyword": fail_search}:
            fail_search = None
            with patch.object(api._virtual, "database", side_effect=sqlite3.OperationalError("busy")):
                result = endpoints[name](*args)
            assert result["error"]["code"] == "unavailable"
            return result
        if name == "virtual_projects" and args[0] is None and menu_rows:
            _, offset, limit = args
            menu_offsets.append(offset)
            return {"ok":True, "data":{"items":menu_rows[offset:offset+limit], "total":len(menu_rows)}}
        if name == "virtual_project":
            details.append((args[0],args[2]))
            if args[3]==1 and args[0] in anchor_detail_fault:
                fault=anchor_detail_fault.pop(args[0])
                if fault=="unavailable":
                    with patch.object(api._virtual,"database",side_effect=sqlite3.OperationalError("busy")):
                        return endpoints[name](*args)
                rpc(api,"edit","delete",args[0])
        if name == "virtual_action":
            action, path = args
            def boundary(system, actual):
                expected={"open_file":"startfile","open_directory":"startfile","copy_path":"clipboard","locate":"explorer"}
                assert system==expected[action] and actual==path
                dispatches.append((action, actual))
                if action in break_action:
                    raise OSError("fixture failure")
            with patch("os.startfile", side_effect=lambda p: boundary("startfile",p)), patch.object(api,"_clipboard",side_effect=lambda p: boundary("clipboard",p)), \
                    patch("subprocess.Popen", side_effect=lambda argv, **kw: boundary("explorer" if argv[:2]==["explorer.exe","/select,"] else "",argv[-1])):
                return endpoints[name](*args)
        if name.startswith("virtual_"):
            return endpoints[name](*args)
        assert not name.startswith("organizer_"), name
        if name == "set_chrome":
            return None
        return getattr(api, name)(*args)

    pw = stack.enter_context(sync_playwright())
    browser = pw.chromium.launch(channel="msedge", headless=True, args=["--headless=new","--disable-gpu"])
    stack.callback(browser.close)
    page = browser.new_page(viewport={"width":1120,"height":700}, device_scale_factor=1, reduced_motion="reduce")
    page.set_default_timeout(6500)
    page.on("pageerror", lambda e: faults.append(str(e)))
    page.expose_function("bridge",bridge)
    page.add_init_script("""window.pywebview={api:new Proxy({}, {get:(_,name)=>async(...args)=>{
      const held=window.hold===name;if(held)window.hold=null;
      const data=await bridge(name,args);
      if(held){
        const error=await new Promise(r=>window.release=r);
        if(error)return {ok:false,error};
      }
      return data;
    }})}""")
    html=base/"screen.html"
    html.write_text(api.page_html(organizer=True),"utf8")
    page.goto(html.as_uri())
    page.evaluate("window.dispatchEvent(new Event('pywebviewready'))")
    loc=page.locator
    act=lambda key: loc(f'[data-v="{key}"]')
    mode=lambda key: loc(f'[data-mode-key="{key}"]').click()
    tab=lambda key: loc(f'.tabs [data-tab="{key}"]').click()
    row=lambda name: loc(".vt-entry").filter(has=page.get_by_text(name,exact=True))
    metrics=(REPO/"tests/virtual-metrics.js").read_text("utf8")
    checks=[]
    def measure(state, shot=None, scan_scroll=False):
        if shot:
            expect(loc("#notice")).to_be_hidden(timeout=8500)
        for width,height in ((960,600),(1120,700)):
            page.set_viewport_size({"width":width,"height":height})
            page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
            scrolls=loc(".vt-tree:visible,.vt-list:visible,.settings-groups:visible")
            positions=scrolls.evaluate_all("els=>els.map(e=>e.scrollTop)")
            steps=scrolls.evaluate_all("els=>Math.max(1,...els.map(e=>Math.ceil(e.scrollHeight/Math.max(1,e.clientHeight-32))))") if scan_scroll else 1
            for step in range(steps):
                if scan_scroll:
                    scrolls.evaluate_all("(els,i)=>els.forEach(e=>e.scrollTop=i*(e.clientHeight-32))", step)
                measured=page.evaluate(metrics)
                assert not measured["faults"], (state,width,measured["faults"][:12])
                bg=Image.open(BytesIO(page.screenshot(animations="disabled",style="*{ -webkit-text-fill-color:transparent!important;text-shadow:none!important } ::placeholder{-webkit-text-fill-color:transparent!important} button svg{visibility:hidden!important}"))).convert("RGB")
                ratios=[]
                for s in measured["samples"]:
                    bg_color=bg.getpixel(tuple(s["xy"]))
                    rgba=ImageColor.getcolor(s["color"],"RGBA")
                    alpha=rgba[3]/255*s["opacity"]
                    fg=[f*alpha+b*(1-alpha) for f,b in zip(rgba,bg_color)]
                    a,b=sorted((luminance(fg),luminance(bg_color)))
                    ratio=(b+.05)/(a+.05)
                    assert ratio>=4.5,(state,width,s,bg_color,ratio)
                    ratios.append(ratio)
                assert ratios
                checks.append((state,width,len(ratios),min(ratios)))
            scrolls.evaluate_all("(els,positions)=>els.forEach((e,i)=>e.scrollTop=positions[i])",positions)
        if shot:
            png=page.screenshot(path=output/shot)
            assert Image.open(BytesIO(png)).size==(1120,700)
    def total(n):
        expect(loc("[data-total]")).to_have_text(f"{n:,} 项")
    def name_dialog(act_name,title):
        act(act_name).click()
        loc("[data-name]").fill(title)
        measure(act_name+" 名称编辑")
        loc("[data-name]").press("Enter")
        expect(loc("[data-title]")).to_have_text(title)
    def scroll_end(selector,other):
        for width,height in ((960,600),(1120,700)):
            page.set_viewport_size({"width":width,"height":height})
            stationary=loc(other).evaluate("el=>el.scrollTop")
            reached=loc(selector).evaluate("""el=>{
              el.scrollTop=el.scrollHeight;
              const last=el.lastElementChild.getBoundingClientRect(),viewport=el.getBoundingClientRect();
              return el.scrollTop>0 && last.bottom<=viewport.bottom+1 && last.top>=viewport.top-1;
            }""")
            assert reached and loc(other).evaluate("el=>el.scrollTop")==stationary

    # Retry the same project search by leaving and reopening the workspace.
    query = "影像制作"
    target = rpc(api, "projects", {"keyword": query})["items"][0]
    expected_paths = [item["path"] for item in rpc(api, "project", target["id"])["items"]]
    tab("整理")
    mode("types")
    expect(act("facet").first).to_be_visible()
    page.evaluate("window.release=null;window.hold='virtual_project'")
    mode("projects")
    page.wait_for_function("()=>typeof window.release==='function'")
    chosen = loc('[data-v=project][aria-pressed=true]')
    expect(chosen).to_have_count(1)
    default_id = chosen.get_attribute("data-id")
    assert default_id != target["id"]
    fail_search = query
    items_before = calls["virtual_items"]
    details_before = len(details)
    loc("[data-project-search]").fill(query)
    error = "本地数据库或系统操作暂不可用"
    expect(loc(".vt-tree")).to_have_text(error)
    footer = loc("[data-v-range]")
    expect(footer).not_to_have_text("正在读取…")
    before_release = footer.inner_text()
    page.evaluate("async()=>{window.release();await new Promise(requestAnimationFrame)}")
    after_release = footer.inner_text()
    error_visible = footer.is_visible() and before_release == after_release == error
    tab("项目")
    tab("整理")
    expect(loc("[data-project-search]")).to_have_value(query)
    expect(act("project").first).to_have_attribute("data-id", target["id"])
    expect(footer).not_to_have_text("正在读取…")
    ids = chosen.evaluate_all("els=>els.map(el=>el.dataset.id)")
    paths = loc("[data-original]").all_text_contents()
    items_calls = calls["virtual_items"] - items_before
    print("search retry", query, "default", default_id, "footer before/after late detail",
          (before_release, after_release), "error visible", error_visible, "virtual_items", items_calls,
          "selected", ids, "expected", target["id"], "detail requests", details[details_before:],
          "paths", paths, "expected paths", expected_paths, flush=True)
    assert fail_search is None and error_visible and items_calls == 0
    assert ids == [target["id"]] and details[details_before:] == [(target["id"], 0)]
    assert len(expected_paths) == 2 and paths == expected_paths
    if retry_only:
        assert source() == before and not faults, faults
        return

    title="鸢尾舟 · 春季发布"
    # Feed the real project-page button a persisted anchor in Windows display spelling.
    fallback=rpc(api,"edit","create",None,None,"发布素材交接")["projectId"]
    saved=str(anchor)
    mixed=saved[0].lower()+saved[1:].replace("\\","/",1)
    for spelling,expected in ((mixed,project),(mixed.replace("Documents","documents"),fallback),
                              (mixed.replace("é","e\u0301"),fallback)):
        with closing(api._projects.connect()) as db, db:
            db.execute("UPDATE project SET anchor=? WHERE id=?",(spelling,legacy))
        tab("项目")
        loc(f'[data-organize-project="{legacy}"]').click()
        chosen=loc('[data-v=project][aria-pressed=true]')
        expect(chosen).to_have_count(1)
        expect(loc("[data-v-range]")).not_to_have_text("正在读取…")
        actual=chosen.get_attribute("data-id")
        paths=loc("[data-original]").all_text_contents()
        print("anchor",spelling,"selected",actual,"expected",expected,"entries",len(paths),flush=True)
        assert actual==expected
        assert (saved in paths) if expected==project else not paths
    with closing(api._projects.connect()) as db, db:
        db.execute("UPDATE project SET anchor=? WHERE id=?",(saved,legacy))
    rpc(api,"edit","delete",fallback)

    # Complete the default detail in the same event turn as input, or after the
    # new search has settled. Read the DOM before the 120 ms debounce can fire.
    for query,timing in (("影像制作","immediate"),("没有这个项目XYZ","immediate"),
                         ("影像制作","late success"),("影像制作","late not_found")):
        mode("types")
        page.evaluate("window.release=null;window.hold='virtual_project'")
        mode("projects")
        page.wait_for_function("()=>typeof window.release==='function'")
        expect(act("project").first).to_have_attribute("aria-pressed","true")
        initial=act("project").first.get_attribute("title")
        interim=loc("[data-project-search]").evaluate("""async (el,[query,late])=>{
            el.value=query;el.dispatchEvent(new Event('input',{bubbles:true}));
            if(!late)window.release();
            await new Promise(r=>setTimeout(r,0));
            return el.closest('[data-organizer]').querySelectorAll('.vt-entry').length;
        }""",[query,timing!="immediate"])
        assert interim==0, (initial,query,interim)
        matches=rpc(api,"projects",{"keyword":query})["items"]
        expect(act("project")).to_have_count(len(matches))
        if timing!="immediate":
            expect(loc("[data-title]")).to_have_text(matches[0]["title"])
            expect(loc(".vt-entry").first).to_be_visible()
            page.evaluate("""async error=>{window.release(error);
                await new Promise(r=>setTimeout(r,0))}""",
                {"code":"not_found","message":"obsolete"} if timing=="late not_found" else None)
        expect(loc("[data-v-range]")).not_to_have_text("正在读取…")
        current=loc("[data-title]").inner_text()
        paths=loc("[data-original]").all_text_contents()
        print("detail race",query,timing,"initial",initial,"interim rows",interim,
              "final",current,"rows",len(paths),flush=True)
        if matches:
            target=matches[0]
            expected_paths=[i["path"] for i in rpc(api,"project",target["id"])["items"]]
            assert current==target["title"] and paths==expected_paths
            expect(act("project").first).to_have_attribute("aria-pressed","true")
        else:
            assert current=="没有匹配的项目" and not paths and loc("[data-v-range]").inner_text()=="共 0 项"
    mode("projects")
    act("project").filter(has_text=title).click()
    expect(loc("[data-title]")).to_have_text(title)
    total(9)
    assert {"file","folder"}=={r["kind"] for r in rpc(api,"project",project)["items"]}
    expect(loc(".vt-list")).to_contain_text("D:\\工作资料\\设计部")
    expect(loc(".vt-list")).to_contain_text(str(local))
    assert loc("[data-original]").evaluate_all("els=>els.every(el=>el.textContent===el.title)")
    measure("项目","01-projects-tree.png",True)
    for action,name in (("open_file","春季发布提纲.txt"),("open_directory","鸢尾舟"),("locate","春季发布提纲.txt"),("copy_path","春季发布提纲.txt")):
        target=row(name).filter(has_text=str(local))
        button=target.locator(f'[data-v="{action}"]')
        button.click()
        success={"open_file":"已打开文件","open_directory":"已打开目录","locate":"已定位条目","copy_path":"已复制路径"}
        expect(loc("#notice")).to_have_text(success[action])
        break_action.add(action)
        button.click()
        expect(loc("#notice.error")).to_have_text("本地数据库或系统操作暂不可用")
        break_action.clear()
    measure("桌面操作失败")
    assert len(dispatches)==8
    loc('[data-filter=drive]').select_option("D:")
    total(5)
    loc('[data-filter=category]').select_option("图片视觉")
    total(1)
    expect(loc(".vt-entry strong")).to_have_text("海报终稿.jpg")
    loc('[data-filter=keyword]').fill("失配")
    total(0)
    loc('[data-filter=keyword]').fill("海报")
    total(1)
    loc('[data-filter=category]').select_option("")
    loc('[data-filter=drive]').select_option("")
    loc('[data-filter=keyword]').fill("")
    total(9)
    act("subtype").filter(has_text="文件夹").click()
    total(2)
    act("subtype").filter(has_text="清除").click()
    total(9)
    scroll_end(".vt-tree",".vt-list")
    act("more").click()
    expect(act("more")).to_have_count(0)
    loc("[data-project-search]").fill("影像制作")
    expect(act("project")).to_have_count(5)
    loc("[data-project-search]").fill("")
    expect(act("project")).to_have_count(30)
    act("all").click()
    expect(loc(".vt-entry")).to_have_count(50)
    scroll_end(".vt-list",".vt-tree")
    act("next").focus()
    page.keyboard.press("Enter")
    expect(loc("[data-v-range]")).to_contain_text("51–")
    gate.clear()
    act("refresh").click()
    expect(loc(".vt-progress")).to_be_visible()
    measure("刷新进行中")
    act("prev").click()
    expect(loc(".vt-entry")).to_have_count(50)
    act("next").click()
    gate.set()
    expect(loc(".vt-progress")).to_be_hidden(timeout=20000)
    expect(loc("[data-v-range]")).to_contain_text("1–50")
    mode("types")
    assert act("facet").count()==7
    act("facet").filter(has_text="文档表格").click()
    expect(loc("[data-title]")).to_have_text("文档表格")
    expect(act("facet").filter(has_text="表格").last).to_be_visible()
    measure("类型","02-types-tree.png",True)
    loc('[data-v=facet][data-child="表格"]').click()
    total(1)
    expect(loc(".vt-entry")).to_contain_text("交付预算.xlsx")
    loc('[data-v=expand][data-key="文档表格"]').click()
    expect(loc('[data-child="表格"]')).to_have_count(0)
    mode("locations")
    loc('[data-v=expand][data-key="C:"]').click()
    loc('[data-v=facet][data-key="D:"]').click()
    loc('[data-v=facet][data-key="D:"][data-child]').first.click()
    expect(loc("[data-title]")).to_have_text("D: · 自定义目录")
    expect(loc(".vt-entry").first).to_contain_text("D:")
    measure("位置","03-locations-view.png",True)
    mode("residue")
    total(2)
    measure("临时残留")
    loc("[data-days]").fill("30")
    loc("[data-days]").press("Enter")
    loc("[data-days]").press("Tab")
    total(0)
    loc("[data-days]").fill("7")
    loc("[data-days]").press("Tab")
    total(2)
    assert set(loc(".vt-actions button").all_text_contents())=={"定位","复制路径"}
    act("locate").first.click()
    expect(loc("#notice")).to_have_text("已定位条目")
    mode("projects")
    name_dialog("create","待交付")
    total(0)
    name_dialog("rename","联合交付")
    act("pinProject").click()
    expect(act("pinProject")).to_have_text("取消置顶")
    dest=next(p["id"] for p in rpc(api,"projects",{"keyword":"联合交付"})["items"] if p["title"]=="联合交付")
    act("project").filter(has_text=title).click()
    target=row("春季发布提纲.txt")
    target.locator("[data-v=options]").click()
    loc("[data-dest-query]").fill("联合交付")
    expect(loc("[data-dest]")).to_have_value(dest)
    measure("归入","04-residue-and-edit.png")
    act("assign").click()
    total(8)
    act("project").filter(has_text="联合交付").click()
    total(1)
    expect(target).to_contain_text("手动归属")
    def manage(key):
        target.locator("[data-v=options]").click()
        act(key).click()
        expect(loc(".vt-dialog")).not_to_be_visible()
    manage("pin_path")
    expect(target).not_to_contain_text("置顶")
    manage("pin_path")
    expect(target).to_contain_text("置顶")
    manage("hide")
    total(0)
    loc("[data-filter=visibility]").select_option("hidden")
    total(1)
    expect(target).to_contain_text("已隐藏")
    loc("[data-filter=visibility]").select_option("all")
    total(1)
    manage("hide")
    manage("remove")
    total(0)
    act("all").click()
    loc("[data-filter=keyword]").fill("春季发布提纲")
    total(1)
    manage("automatic")
    total(1)
    data=rpc(api,"items",{"keyword":"春季发布提纲"})["items"][0]
    assert not data["manualAssignment"] and data["projectId"]!=dest
    act("project").filter(has_text="联合交付").click()
    act("delete").click()
    expect(loc(".vt-dialog")).to_contain_text("仅删除软件内虚拟分组，不动硬盘原文件")
    measure("删除确认")
    page.get_by_role("button",name="确认删除").click()
    expect(act("project").filter(has_text="联合交付")).to_have_count(0)
    # Return an obsolete page after a newer view has rendered.
    page.evaluate("window.hold='virtual_project'")
    act("project").filter(has_text=title).click()
    page.wait_for_function("()=>!!window.release")
    mode("residue")
    total(2)
    page.evaluate("window.release()")
    expect(loc("[data-title]")).to_have_text("临时下载与缓存")
    total(2)
    for name in ("文件","应用","项目","首页"):
        tab(name)
        expect(loc(f'.tabs [data-tab="{name}"]')).to_have_attribute("aria-current","page")
        measure(name+"页签")
    # The overview may initially show an apps-only layout; use a published native snapshot.
    menu=loc("[data-virtual-jump]:visible")
    menu.select_option("图片视觉")
    expect(loc("[data-title]")).to_have_text("图片视觉")
    tab("项目")
    loc("[data-virtual-jump]:visible").select_option(project)
    expect(loc("[data-title]")).to_have_text(title)
    tab("项目")
    loc(f'[data-organize-project="{legacy}"]').click()
    expect(loc("[data-title]")).to_have_text(title)
    expect(loc(".vt-entry").first).to_be_visible()
    expect(act("project").filter(has_text=title)).to_have_attribute("aria-pressed","true")
    page.keyboard.press("Control+f")
    expect(loc("[data-filter=keyword]")).to_be_focused()
    measure("键盘焦点")
    act("pinProject").hover()
    measure("按钮悬停")
    loc(".top [data-action=settings]").click()
    includes=loc("[data-rule-list=include] input")
    expect(includes).to_have_count(2)
    loc("[data-add-rule=exclude]").click()
    exclude=loc("[data-rule-list=exclude] input").last
    exclude.fill("相对目录")
    page.get_by_role("button",name="保存设置").click()
    expect(loc("#virtual-rule-message")).to_have_text("需要固定盘的本地绝对路径")
    exclude.fill(r"D:\旧稿")
    measure("包含排除","05-settings-rules.png",True)
    page.get_by_role("button",name="保存设置").click()
    expect(loc("#settings")).to_be_hidden()
    expect(loc("[data-job]")).to_have_text("刷新后应用索引规则")
    loc(".top [data-action=settings]").click()
    expect(loc("[data-rule-list=exclude] input")).to_have_count(2)
    loc("[data-rule-list=exclude] button").last.click()
    page.get_by_role("button",name="保存设置").click()
    expect(loc("#settings")).to_be_hidden()
    measure("待刷新规则")
    assert len(rpc(api,"rules")["exclude"])==1

    def hold(method):
        page.evaluate("method=>{window.release=null;window.hold=method}",method)
    def held():
        page.wait_for_function("()=>typeof window.release==='function'")
    def release():
        page.evaluate("async()=>{window.release();await new Promise(requestAnimationFrame)}")

    # Hold a page-two reply, then hold the project list while switching views.
    mode("types")
    expect(act("next")).to_be_enabled()
    hold("virtual_items")
    act("next").click()
    held()
    page.evaluate("window.oldRelease=window.release")
    # Return to a pageable type view before testing the previous pager.
    mode("types")
    expect(act("next")).to_be_enabled()
    hold("virtual_projects")
    assert act("mode").filter(has_text="按项目").evaluate("""b=>{
        const next=b.closest('[data-organizer]').querySelector('[data-v=next]');
        b.click();next.click();next.dispatchEvent(new MouseEvent('click',{bubbles:true}));
        return next.disabled;
    }""")
    held()
    # A filter change is also possible before auto-selection completes.
    loc('[data-filter=visibility]').select_option("all")
    details.clear()
    release()
    first = act("project").first
    expect(first).to_have_attribute("aria-pressed","true")
    first_id = first.get_attribute("data-id")
    total(rpc(api,"project",first_id)["total"])
    assert details == [(first_id,0)], details
    page.evaluate("async()=>{window.oldRelease();await new Promise(requestAnimationFrame)}")
    expect(loc("[data-title]")).to_have_text(first.get_attribute("title"))
    total(rpc(api,"project",first_id)["total"])

    act("more").click()
    offpage = act("project").nth(30)
    selected = offpage.get_attribute("data-id")
    selected_title = offpage.get_attribute("title")
    offpage.click()
    loc("[data-project-search]").fill("没有这个项目XYZ")
    expect(act("project")).to_have_count(0)
    expect(loc("[data-title]")).to_have_text(selected_title)
    total(rpc(api,"project",selected)["total"])
    loc("[data-project-search]").fill("")
    expect(act("project")).to_have_count(30)
    tab("首页")
    tab("整理")
    expect(act("project")).to_have_count(30)
    expect(loc(f'[data-v=project][data-id="{selected}"]')).to_have_count(0)
    total(rpc(api,"project",selected)["total"])
    expect(loc("[data-title]")).to_have_text(selected_title)
    rpc(api,"edit","delete",selected)
    loc("[data-filter=keyword]").fill("obsolete")
    expect(loc("[data-title]")).to_have_text("全部索引条目")
    expect(loc("[data-v-range]")).to_contain_text("1–50")

    stale = act("project").nth(12)
    doomed = stale.get_attribute("data-id")
    stale.click()
    total(rpc(api,"project",doomed)["total"])
    rpc(api,"edit","delete",doomed)
    hold("virtual_project")
    loc("[data-filter=keyword]").fill("gone")
    held()
    first.click()
    total(rpc(api,"project",first_id)["total"])
    release()
    expect(loc("[data-title]")).to_have_text(first.get_attribute("title"))
    total(rpc(api,"project",first_id)["total"])

    # An overlapping server row verifies that raw offsets and displayed IDs
    # are tracked separately, including the last, partially filled page.
    for i in range(33):
        rpc(api,"edit","create",None,None,f"菜单分页 {i:02}")
    expected = rpc(api,"projects",None,0,200)["items"]
    menu_rows[:] = expected[:30]+[expected[29]]+expected[30:]
    for section in ("首页","项目"):
        menu_offsets.clear()
        tab(section)
        menu=loc("[data-virtual-jump]:visible")
        options=menu.locator('optgroup[label="虚拟项目"] option')
        expect(options).to_have_count(30)
        for count in (59,len(expected)):
            hold("virtual_projects")
            menu.evaluate("""el=>{for(let i=0;i<6;i++){
                el.value='more';el.dispatchEvent(new Event('change'));
            }}""")
            held()
            release()
            expect(options).to_have_count(count)
        assert menu_offsets==[0,30,60], (section,menu_offsets)
        assert options.evaluate_all("opts=>opts.map(o=>o.value)") == [p["id"] for p in expected]
        expect(menu.locator('option[value="more"]')).to_have_count(0)
    # Reenter the same menu with its prior continuation still outstanding.
    tab("首页")
    expect(menu.locator('optgroup[label="虚拟项目"] option')).to_have_count(30)
    menu_offsets.clear()
    hold("virtual_projects")
    menu.select_option("more")
    held()
    tab("项目")
    expect(menu.locator('optgroup[label="虚拟项目"] option')).to_have_count(30)
    tab("首页")
    menu.evaluate("el=>{el.value='more';el.dispatchEvent(new Event('change'))}")
    assert menu_offsets == [30,0], menu_offsets
    release()
    expect(menu.locator('optgroup[label="虚拟项目"] option')).to_have_count(30)
    menu.select_option("more")
    expect(menu.locator('optgroup[label="虚拟项目"] option')).to_have_count(59)
    assert menu_offsets == [30,0,0,30], menu_offsets
    print("PASS delayed view switch, obsolete pages/errors, missing and off-page selections, both jump menus 0/30/60")

    assert {k for k in calls if k.startswith("virtual_")}==endpoints.keys() and len(endpoints)==13,calls
    # Reproduce the publication, first-search and legacy-navigation races on the shipped page.
    tab("整理")
    large = rpc(api,"edit","create",None,None,"分页竞态")["projectId"]
    for item in rpc(api,"items",None,0,200)["items"][:58]:
        rpc(api,"edit","assign",large,item["path"])
    mode("projects")
    search = loc("[data-project-search]")
    search.fill("分页竞态")
    act("project").filter(has_text="分页竞态").click()
    act("next").click()
    expect(loc("[data-v-range]")).to_contain_text("51–")
    gate.clear()
    act("refresh").click()
    expect(loc(".vt-progress")).to_be_visible()
    hold("virtual_projects")
    gate.set()
    held()
    expect(act("prev")).to_be_disabled()
    expect(act("next")).to_be_disabled()
    details.clear()
    act("prev").evaluate("b=>{b.click();b.dispatchEvent(new MouseEvent('click',{bubbles:true}))}")
    release()
    expect(loc("[data-v-range]")).to_contain_text("1–50")
    assert details==[(large,0)], details

    # A response for the old snapshot can arrive even after the new first page.
    hold("virtual_project")
    act("next").click()
    held()
    act("refresh").click()
    expect(loc("[data-v-range]")).to_contain_text("1–50")
    release()
    expect(loc("[data-v-range]")).to_contain_text("1–50")
    expect(act("prev")).to_be_disabled()
    print("PASS published page resets synchronously; obsolete pager and late detail ignored",flush=True)

    search_results=[]
    for query in ("分页竞态","没有这个项目XYZ"):
        mode("types")
        hold("virtual_projects")
        mode("projects")
        held()
        search.fill(query)
        expect(act("project")).to_have_count(1 if query=="分页竞态" else 0)
        release()
        expect(loc("[data-v-range]")).not_to_have_text("正在读取…")
        if query=="分页竞态":
            expect(act("project").first).to_have_attribute("aria-pressed","true")
            assert loc("[data-original]").all_text_contents()==[i["path"] for i in rpc(api,"project",large,None,0,50)["items"]]
        search_results.append((act("project").count(),loc("[data-title]").inner_text(),
                               loc("[data-v-range]").inner_text()))
    print("first search",search_results,flush=True)

    # The legacy anchor lookup returns real inventory data. Remove the selected
    # group before releasing that lookup, so the following real detail RPC fails.
    for fault in ("stale","unavailable","not_found"):
        owner=rpc(api,"edit","create",None,None,"导航竞态")["projectId"]
        rpc(api,"edit","assign",owner,str(anchor))
        tab("项目")
        anchor_detail_fault[owner]=fault
        hold("virtual_project")
        loc(f'[data-organize-project="{legacy}"]').click()
        held()
        assert not anchor_detail_fault, details
        if fault=="stale":
            mode("projects")
            act("project").filter(has_text="分页竞态").click()
            expect(loc("[data-v-range]")).to_contain_text("1–50")
        observed=calls.copy()
        release()
        if fault=="stale":
            expect(loc("[data-title]")).to_have_text("分页竞态")
            expect(loc("[data-v-range]")).to_contain_text("1–50")
        elif fault=="unavailable":
            expect(loc("[data-v-range]")).to_have_text("本地数据库或系统操作暂不可用")
            expect(loc("[data-title]")).to_have_text("发布素材交接")
            rpc(api,"edit","delete",owner)
        else:
            expect(loc("[data-v-range]")).to_contain_text("1–50")
            services=("virtual_summary","virtual_status","virtual_projects","virtual_items")
            resumed=[k for k in services if calls[k]>observed[k]]
            print("anchor recovery",loc("[data-title]").inner_text(),loc("[data-v-range]").inner_text(),
                  act("project").count(),resumed,flush=True)
            assert resumed==list(services) and act("project").count() and "1–50" in loc("[data-v-range]").inner_text()
    assert search_results[0][1]=="分页竞态" and search_results[0][2].startswith("1–50")
    assert search_results[1]==(0,"没有匹配的项目","共 0 项")

    assert source()==before and not faults, faults
    print("PASS 13 RPCs, 4 successful and 4 rejected desktop actions, sealed source contents",flush=True)
    for state,w in dict.fromkeys((c[0],c[1]) for c in checks):
        samples=[c for c in checks if c[:2]==(state,w)]
        print(f"{state} {w}px {sum(c[2] for c in samples)} text/icon samples, minimum contrast {min(c[3] for c in samples):.3f}, 0 layout faults")
    print("PASS",len(checks),"layout/contrast states;",sum(c[2] for c in checks),"samples; min",min(c[3] for c in checks))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--project-retry-only", action="store_true")
    args=parser.parse_args()
    dest=args.output.resolve()
    dest.mkdir(exist_ok=True,parents=True)
    sys.addaudithook(guard_desktop)
    original=subprocess.Popen.__init__
    def hidden(proc,*args,**kwargs):
        kwargs["creationflags"]=kwargs.get("creationflags",0)|subprocess.CREATE_NO_WINDOW
        return original(proc,*args,**kwargs)
    with tempfile.TemporaryDirectory(prefix="IndexDesk-Café-",dir=Path.home(),ignore_cleanup_errors=True) as tmp, ExitStack() as stack:
        stack.enter_context(patch.object(subprocess.Popen,"__init__",hidden))
        audit(Path(tmp),dest,stack,args.project_retry_only)
