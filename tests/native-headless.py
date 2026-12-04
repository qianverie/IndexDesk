"""Read-only native acceptance against this PC's folders, using a private Edge and catalog."""
import argparse
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from threading import Event

from PIL import Image, ImageColor
from playwright.sync_api import sync_playwright, expect

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from catalog import Catalog, Everything
from desktop import Desktop
from library import Library
from preferences import Preferences
from native_index import KNOWN, save_roots
from library import shell_folder
import thumbnails

FILES = {
    "settings": "01-settings-bento.png",
    "files": "02-files-populated.png",
    "projects": "03-projects-populated.png",
    "organizer": "04-organizer-populated.png",
    "overview": "05-overview-populated.png",
}
CONTROLS = {
    "settings": ["#native-roots .remove-root","#settings-title","#settings legend","#native-mode","#native-roots label","#settings summary",
                 "#settings label","#settings .dialog-note","#settings select","#settings button"],
    "files": ["[data-bsearch]","[data-file-type]", "[data-items] [data-item] .caption",
              ".gallery-context",".gallery-size", "[data-selection] button", "[data-file-directory]"],
    "apps": ["[data-items] [data-item] .caption", "[data-browser] [data-progress]"],
    "projects": [".project-card",".project-name",".project-meta",".project-path","[data-open-project-root]",
                 "[data-organize-project]", "#projects-status"],
    "organizer": [".vt-node", "[data-original]", "[data-title]", ".vt-stats span", ".vt-filters select"],
    "overview": ["[data-home-count]",".apps h3",".app-tile strong",".home-files h3",".home-shortcuts h3",
                 "[data-bsearch]","[data-storage-free]","[data-indexed-size]","[data-audio-state]"],
}
METRICS = Path(__file__).with_name("native-metrics.js").read_text("utf8")
READ = set("""
    summary preferences system_pages page job set_chrome sync_shortcuts launcher_items dashboard
    browse_locations storage_volumes storage_groups activity chronology daily_entries breakdown
    search_projects list_projects project_status project_review_queue project_details last_project_visit
    project_file_location recent_project_visits pending_project_review remember_project project_cover project_image previews
    virtual_status virtual_summary virtual_projects virtual_project virtual_items virtual_rules virtual_locations virtual_types
    related subgroups disk_search asset_search asset_status organizer_workspace organizer_thumbnail
    organizer_config organizer_history index_settings save_preferences
""".split())
SHELL = {"open_item", "locate", "copy_path", "open_project_root", "organizer_open_destination",
         "window_action", "locate_project_file"}


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def open_browser(driver, work):
    return driver.chromium.launch_persistent_context(
        str(Path(tempfile.mkdtemp(dir=work,prefix="edge-"))), channel="msedge", headless=True,
        viewport={"width":1120,"height":700}, device_scale_factor=1, reduced_motion="reduce",
        offline=True, args=["--headless=new","--disable-gpu","--disable-background-networking",
                            "--disable-sync","--no-first-run","--no-default-browser-check"])


def load_app(context, work, api, bridge):
    page=context.pages[0]
    page.set_default_timeout(10000)
    page.expose_function("nativeBridge",bridge)
    page.add_init_script("window.pywebview={api:new Proxy({}, {get:(_,name)=>(...args)=>nativeBridge(name,args)})}")
    html=work/"screen.html"
    html.write_text(api.page_html(organizer=True),encoding="utf8")
    page.goto(html.as_uri())
    return page


def expect_scan(api,work, delay_projects=False):
    started = time.monotonic()
    startup=[]
    initial=api.summary()
    assert not initial["ready"] and not initial["appsReady"], initial
    def startup_rpc(name,args):
        if name=="refresh":
            receipt=api.refresh(*args)
            startup.append({"args":args,"receipt":receipt})
            return receipt
        if name=="scan_projects": return api.project_status()
        if name=="set_chrome":
            return None
        if name not in READ or name=="organizer_config" and args:
            raise AssertionError("Unexpected cold-start RPC "+name)
        return getattr(api,name)(*args)
    release = Event()
    scan = api._projects.scan
    def delayed_scan(*args, **kwargs):
        if delay_projects and not release.wait(30):
            raise AssertionError("project scan gate timed out")
        return scan(*args, **kwargs)
    with patch.object(api._projects, "scan", delayed_scan), sync_playwright() as pw, open_browser(pw,work) as context:
        page=load_app(context,work,api,startup_rpc)
        page.evaluate("window.dispatchEvent(new Event('pywebviewready'))")
        while not startup and time.monotonic()-started<30:
            page.wait_for_timeout(50)
        assert len(startup)==1 and startup[0]["receipt"]["status"]=="running",startup
        if delay_projects:
            try:
                page.locator('.tabs [data-tab="首页"]').click()
                page.wait_for_function("()=>state.data?.ready && !state.activeJob")
                assert page.evaluate("state.data.counts.projects") == 0
                expect(page.locator("[data-home-count=projects]")).to_have_text("0")
            finally:
                release.set()
            page.wait_for_function("()=>state.data.counts.projects>0")
            total = api._projects.count()
            for label in ("文件", "首页"):
                page.locator('.tabs [data-tab="'+label+'"]').click()
            expect(page.locator("[data-home-count=projects]")).to_have_text(str(total))
    for status in (api.job, api.project_status):
        while True:
            job = status()
            state = job.get("status",job.get("state"))
            if state == "done":
                break
            assert state in ("running","idle") and time.monotonic()-started < 1800, job
            time.sleep(.25)
    summary = api.summary()
    assert summary["ready"] and summary["indexMode"] == "native" and not summary["everythingConnected"], summary
    counts = summary["counts"]
    for kind, label in (("文件","files"),("应用","apps")):
        assert counts[label] == api.page({"kind":kind},0)["count"] > 0
    assert counts["projects"] == len(api.list_projects()) > 0
    return {"startedUTC": datetime.fromtimestamp(time.time()-(time.monotonic()-started), timezone.utc).isoformat(),
            "elapsedIncludingProjects": round(time.monotonic()-started,3), "settings":api.index_settings(),
            "nativeStats":summary["nativeStats"], "counts":counts, "indexMode":summary["indexMode"],"coldStart":startup}


def luminance(rgb):
    def linear(channel):
        s = channel/255
        return s/12.92 if s <= .04045 else ((s+.055)/1.055)**2.4
    return sum(linear(c)*weight for c,weight in zip(rgb, (.2126,.7152,.0722)))


def write_report(output, report, fixture=False):
    scan=json.loads((output/"scan.json").read_text("utf8"))
    stats=scan["nativeStats"]
    count=scan["counts"]
    lines=["# 本机索引与 Bento 实机验收","",report["browser"],"",
           f"采集起点（UTC）为 {scan['startedUTC']}。本地扫描用时 {stats['seconds']} 秒，共读取 "
           f"{stats['files']:,} 个文件，跳过 {stats['skipped']:,} 项，记录 {stats['errors']:,} 个错误。"
           f"含应用库和项目识别的总时间为 {scan['elapsedIncludingProjects']} 秒。","",
           f"首页显示 {count['files']:,} 个文件、{count['apps']:,} 个应用和 {count['projects']:,} 个项目。"
           "三个计数分别与文件分页、应用分页和项目列表核对。","",
           "## 本机扫描范围","",*["- `"+s+"`" for s in stats["roots"]],"",
           ("扫描目录、文件、应用注册和 Everything 命令行工具均由测试创建。" if fixture else "六个目录由 Windows 用户文件夹注册信息解析。测试从空的私有 SQLite 库启动，并禁用 Everything 工具发现。"
           "应用注册读取自本机。")+"临时文件、设置、索引以及 Edge 用户数据均位于本报告旁的 isolated 目录内。"
           "可选的后台 OCR 已关闭，Windows 缩略图只读缓存。","",
           "## 实际页面检查","","| 页面 | 视口 | 文本样本 | 最低对比度 | 低于阈值 | 几何问题 |",
           "| --- | --- | ---: | ---: | ---: | ---: |"]
    findings=[]
    for layout in report["layouts"]:
        w,h=layout["viewport"]
        colors=layout["colors"]
        low=[r for r in colors if r["ratio"]<r["required"]]
        minimum=min((r["ratio"] for r in colors),default=0)
        lines.append(f"| {layout['page']} | {w}×{h} | {len(colors)} | {minimum:.2f} | {len(low)} | {len(layout['issues'])} |")
        for selector in sorted({r["selector"] for r in low}):
            sample=min((r for r in low if r["selector"]==selector),key=lambda r:r["ratio"])
            findings.append(f"- {layout['page']} {w}×{h} `{selector}` 最低 {sample['ratio']:.2f}，阈值 {sample['required']:.1f}。")
        findings.extend(f"- {layout['page']} {w}×{h} {issue}" for issue in layout["issues"])
    lines.extend(["","文本颜色来自实际渲染节点。背景从相同几何位置的无字形副本读取，保留渐变与背景。"
                  "按 WCAG 相对亮度计算，普通文字使用 4.5，大号文字使用 3.0。检查范围是 measurements.json 所列的可见控件与标签。"
                  "几何检查覆盖文档溢出、导航遮挡与重叠、同级卡片或筛选区重叠，并记录控件相对窗口的实际位置。",""])
    if findings:
        lines.extend(["### 待复核项目","",*findings,""])
    settings=next(l for l in report["layouts"] if l["page"]=="settings" and l["viewport"]==[1120,700])
    lines.extend(["### 设置页背景亮度","","| 表面 | 像素 RGB | 相对亮度 |","| --- | --- | ---: |"])
    for s in settings["surfaces"]:
        lines.append(f"| {s['name']} | {', '.join(map(str,s['rgb']))} | {s['luminance']:.3f} |")
    lines.extend(["## 交互与截图","",
        "在 Edge 中切换文件、项目、整理、首页及应用浏览，打开与取消设置，检查扫描范围复选框；"
        "按名称搜索、切换文件类型、近 30 天与目录，核对实际分页请求及返回总数。"
        "项目目录与文件打开、定位及复制均经过后端，并拦截系统调用。整理读取虚拟位置及项目并切换视角。","",
        "| 文件 | 像素 | SHA-256 |","| --- | --- | --- |"])
    for name in FILES.values():
        path=output/name
        with Image.open(path) as img:
            size=img.size
            assert size==(1120,700)
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"| [{name}]({name}) | {size[0]}×{size[1]} | `{digest}` |")
    lines.extend(["","[原生扫描统计](scan.json) · [交互记录、对比度与几何坐标](measurements.json)","",
                  "## 复现","","使用项目现有 Python 运行环境、Playwright 和本机 Edge，从工作树运行。","",
                  "```powershell",f"Set-Location -LiteralPath '{REPO}'",
                  f"$env:PYTHONPATH = '{os.environ.get('PYTHONPATH','')}'",
                  "$env:PYTHONDONTWRITEBYTECODE = '1'","$env:PYTHONUTF8 = '1'",
                  f"$auditOut = Join-Path '{output.parent}' ('indexdesk-native-' + [guid]::NewGuid())",
                  f"& '{sys.executable}' -B tests/native-headless.py $auditOut"+(" --fixture" if fixture else ""),
                  *([] if fixture else [f"& '{sys.executable}' -B tests/native-headless.py $auditOut --reuse-scan"]),"```",""])
    (output/"report.md").write_text("\n".join(lines),encoding="utf8")
    assert not findings,"; ".join(findings)
    assert all(l["colors"] for l in report["layouts"])
    assert all(s["luminance"]>.5 for s in settings["surfaces"]),settings["surfaces"]


def measure(page, name, output, report):
    for w,h in [(1120,700),(960,600)]:
        page.set_viewport_size({"width":w,"height":h})
        page.evaluate("() => document.fonts.ready")
        page.evaluate("() => new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))")
        section=name.split("-")[0]
        metrics = page.evaluate(METRICS, {"page":section,"selectors":[".tabs button",*CONTROLS[section]]})
        metrics["page"]=name
        if w == 1120 and name in FILES:
            data = page.screenshot(path=output / FILES[name], animations="disabled")
            assert Image.open(BytesIO(data)).size == (1120,700)
        # A separate raster with transparent glyph fill preserves gradients, shadows and backgrounds.
        bg = Image.open(BytesIO(page.screenshot(animations="disabled",
            style="* { -webkit-text-fill-color: transparent !important; text-shadow:none !important }"))).convert("RGB")
        for sample in metrics["surfaces"]:
            color=bg.getpixel(tuple(sample["xy"]))
            sample.update(rgb=list(color),luminance=round(luminance(color),3))
        for sample in metrics["colors"]:
            background = bg.getpixel(tuple(sample["xy"]))
            foreground = ImageColor.getrgb(sample["color"])
            if len(foreground)==4:
                alpha = foreground[3]/255
                foreground = tuple(f*alpha+b*(1-alpha) for f,b in zip(foreground,background))
            a,b = sorted((luminance(foreground),luminance(background)))
            sample.update(background=list(background),ratio=round((b+.05)/(a+.05),3),
                          required=3 if sample["size"]>=24 or sample["size"]>=18.67 and sample["weight"]>=700 else 4.5)
        report["layouts"].append(metrics)
    page.set_viewport_size({"width":1120,"height":700})


def run_ui(api, work, output, report, fixture=False):
    calls, errors, handoffs, denied = Counter(), [], [], []
    queries = []
    directory_calls = []
    folders = []
    picked_roots = []
    sections = {}
    report.update(layouts=[], sections=sections, errors=errors, shellRequests=handoffs, denied=denied)
    def rpc(name, args):
        calls[name] += 1
        if fixture and name == "pick_index_root":
            return str(picked_roots.pop(0))
        if fixture and name in {"save_index_roots", "refresh"}:
            return getattr(api, name)(*args)
        if name=="disk_file_action" and fixture:
            assert args[0]=="copy"
            with patch.object(api,"_clipboard") as clipboard:
                api.disk_file_action(*args)
                clipboard.assert_called_once_with(args[1])
            handoffs.append([name,args])
            return None
        if name in SHELL:
            with patch("os.startfile") as launch, patch("subprocess.Popen") as explorer, patch.object(api,"_clipboard") as copy:
                getattr(api,name)(*args)
                assert launch.called or explorer.called or copy.called, name
            handoffs.append([name,args])
            return None
        if name == "set_chrome":  # No WinForms window in a browser-only run.
            return None
        if name == "scan_projects":  # Startup recheck of the completed private project snapshot.
            return api.project_status()
        if name not in READ or (name=="organizer_config" and args):
            denied.append(name)
            raise AssertionError("Unapproved RPC "+name)
        value = getattr(api,name)(*args)
        if name == "project_file_location": folders.append(value)
        if name == "disk_search": directory_calls.append(args)
        if name == "page":
            queries.append((args[0],value["count"]))
        return value

    roots=api.summary()["nativeStats"]["roots"]
    assert roots and api.virtual_save_rules(roots,[])["ok"]
    assert api.virtual_refresh()["ok"]
    while api.virtual_status()["data"]["state"] in ("scanning","grouping"):
        time.sleep(.05)
    assert api.virtual_status()["data"]["state"]=="done"
    with sync_playwright() as pw:
        context=open_browser(pw,work)
        try:
            page=load_app(context,work,api,rpc)
            page.on("pageerror", lambda error:errors.append(str(error)))
            page.evaluate("""() => new MutationObserver(()=>{
              const el=document.querySelector('#notice');
              if(el.matches('.error:not([hidden])'))(window.auditErrors??=[]).push(el.textContent);
            }).observe(document.querySelector('#notice'),{attributes:true,childList:true,subtree:true})""")
            report["browser"] = page.evaluate("navigator.userAgent")
            page.evaluate("window.dispatchEvent(new Event('pywebviewready'))")
            controls = page.locator
            def tab(label):
                controls('.tabs [data-tab="'+label+'"]').click()
            tab("首页")
            controls("[data-home-count=files]").wait_for()
            for key,value in api.summary()["counts"].items():
                el = controls(f"[data-home-count={key}]")
                expect(el).to_contain_text(f"{value:,}")
            apps = controls("[data-apps] .app-tile:visible")
            apps.first.wait_for()
            tiles = apps.evaluate_all("els=>els.map(el=>{const r=el.getBoundingClientRect();return [r.x,r.y,r.width,r.height]})")
            sections["overview"] = {"counts":api.summary()["counts"], "launcherTiles":tiles}
            assert all(x>=0 and y>=0 and x+w<=1121 and y+h<=701 for x,y,w,h in tiles)
            assert apps.evaluate_all("""els=>els.every(el=>{
              const r=el.getBoundingClientRect(),root=el.getRootNode();
              return [[r.x+6,r.y+6],[r.right-6,r.bottom-6]].every(([x,y])=>el.contains(root.elementFromPoint(x,y)))
            })""")
            measure(page,"overview",output,report)

            controls(".top [data-action=settings]").click()
            boxes = controls("#native-roots input[type=checkbox]")
            boxes.first.wait_for()
            before = boxes.evaluate_all("els=>els.map(el=>el.checked)")
            boxes.first.click()
            assert boxes.first.is_checked() != before[0]
            boxes.first.click()
            assert boxes.first.is_checked() == before[0]
            sections["settings"] = {"checkboxStates":before,"rootLabels":controls("#native-roots").inner_text()}
            measure(page,"settings",output,report)
            controls("#settings details summary").click()
            controls("#settings-theme").scroll_into_view_if_needed()
            assert controls("#settings-theme").evaluate("""el=>{const r=el.getBoundingClientRect();
              return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}""")
            measure(page,"settings-bottom",output,report)
            controls("#settings [data-cancel-settings]").click()

            tab("文件")
            cards = controls("[data-items] [data-item]")
            cards.first.wait_for()
            folder=api.summary()["nativeStats"]["roots"][0]
            controls("[data-file-directory]").select_option(folder)
            page.wait_for_function("dir=>state.items.length && state.items.every(i=>i.path.toLowerCase().startsWith(dir.toLowerCase()+'\\\\'))",arg=folder)
            controls("[data-mode=compact]").click()
            expect(controls("[data-mode=compact]")).to_have_attribute("aria-pressed","true")
            shown_files=page.evaluate("state.items.map(i=>({key:i.key,ext:i.extension}))")
            chosen=next((i for i,f in enumerate(shown_files) if f["ext"].lower().lstrip(".") not in ("url","lnk")),0)
            item=cards.nth(chosen)
            item.click()
            actions = controls("[data-selection] [data-result-action]")
            actions.first.wait_for()
            item_key = item.get_attribute("data-item")
            for action,method in [("open","open_item"),("locate","locate"),("copy","copy_path")]:
                controls(f'[data-selection] [data-result-action="{action}"]').click()
                assert handoffs[-1] == [method,[item_key]], handoffs
            expect(controls("#notice")).to_be_hidden(timeout=7000)
            actual_path=api._item(item_key).path
            assert item.locator(".gallery-context").get_attribute("title") == actual_path
            sections["files"] = {"selected":actual_path,"friendlyPath":item.locator(".gallery-context").inner_text(),
                                 "actions":actions.all_text_contents()}
            expect(controls("[data-format] option:checked")).to_have_text("所有格式")
            measure(page,"files",output,report)
            controls("[data-file-directory]").select_option("")
            search=controls("[data-bsearch]")
            name=api._item(item_key).name
            search.fill(name)
            expect(cards.first).to_be_visible()
            page.wait_for_function("name=>state.filters.text===name && state.items.some(e=>e.name===name)",arg=name)
            search.fill("")
            page.wait_for_function("()=>state.filters.text===''")
            tab("文件")
            filters=controls("[data-file-type]")
            sections["files"]["typeFilters"]=filters.locator("option").all_text_contents()
            sections["files"]["dateOptions"]=controls("[data-range] option").all_text_contents()
            observed = {}
            def filter_check(control, value, matches):
                start=len(queries)
                control.select_option(value)
                until=time.monotonic()+8
                while time.monotonic()<until:
                    for query,count in queries[start:]:
                        if matches(query):
                            observed[str(value)]={"filter":query,"count":count}
                            return
                    page.wait_for_timeout(40)
                raise AssertionError(("filter failed to reach library",value,queries[start:]))
            for val in ("screenshots","文档","压缩文件","安装包","media","代码"):
                filter_check(filters,val,lambda q:q.get("fileType")==val or q.get("category")==val)
            filter_check(filters,"",lambda q:not q.get("fileType") and not q.get("category"))
            filter_check(controls("[data-range]"),"last30",lambda q:bool(q.get("dateFrom")))
            filter_check(controls("[data-range]"),"",lambda q:not q.get("dateFrom"))
            folder=api.summary()["nativeStats"]["roots"][0]
            filter_check(controls("[data-file-directory]"),folder,lambda q:q.get("folder")==folder)
            sections["files"]["observedFilters"]=observed
            tab("首页")
            controls("[data-home-count=apps]").click()
            page.wait_for_function("()=>state.view.kind==='应用' && state.items.length>0 && state.items[0].kind==='应用'")
            tab("首页")
            tab("应用")
            page.wait_for_function("()=>state.view.kind==='应用' && state.items.length>0 && state.items[0].kind==='应用'")
            measure(page,"apps",output,report)

            # Search from the overview. Verify application, file, and project results in the DOM.
            app_name=page.evaluate("state.items[0].name")
            project_sample=api.list_projects()[0]
            for kind,query in [("app",app_name),("file",name),("project",project_sample["title"])]:
                tab("首页")
                search.fill(query)
                if kind=="project":
                    expect(controls("[data-project-match]").filter(has_text=query).first).to_be_visible(timeout=15000)
                else:
                    item_kind="文件" if kind=="file" else "应用"
                    page.wait_for_function("([q,k])=>state.filters.text===q && state.items.some(i=>i.kind===k && i.name===q)",
                                           arg=[query,item_kind])
                sections["overview"].setdefault("searchResults",{})[kind]=query
            tab("首页")
            tab("项目")
            if fixture:
                for workflow in (False, True):
                    controls("[data-project-id$='harbour series_00001_.png']").click()
                    row=controls("[data-member-key$='harbour series_00001_.png']")
                    page.evaluate("""() => {
                      const rpc=window.nativeBridge;
                      window.nativeBridge=async(name,args)=>{
                        if(name==="disk_search" && args.length===6){
                          window.nativeBridge=rpc;
                          await new Promise(r=>window.releaseDirectory=r);
                        }
                        return rpc(name,args);
                      };
                    }""")
                    if workflow:
                        row.locator("summary").filter(has_text="制作工作流").click()
                        row.locator("[data-workflow-source]").filter(has_text="Blue Studio").click()
                    else:
                        row.locator("[data-member-folder]").click()
                    member=folders[-1]["member"]
                    card=controls(".disk-result").filter(has_text=member["name"]).first
                    expect(card).to_be_focused()
                    expect(card).to_have_attribute("aria-pressed","true")
                    page.wait_for_function("()=>typeof releaseDirectory==='function'")
                    assert controls(".disk-result").count()==1
                    controls('[data-selection] [data-result-action="copy"]').click()
                    assert handoffs[-1]==["disk_file_action",["copy",member["path"],member["access"]]]
                    page.evaluate("()=>{releaseDirectory();delete window.releaseDirectory;}")
                    expect(controls("[data-disk-status]")).to_contain_text("项")
                    assert directory_calls[-1][-2:]==[folders[-1]["path"],folders[-1]["access"]]
                    tab("项目")
                    if controls("#projects-back").is_visible():
                        controls("#projects-back").click()
            projects=api.list_projects()
            # Prefer a real project outside leftover QA directories when both exist.
            personal=next((p for p in projects if not re.search(r"(?:review|fixture|audit|test)[-_]",p["anchor"],re.I)),projects[0])
            if personal != projects[0]:
                anchor=Path(personal["anchor"])
                source_root=next((Path(r) for r in api.summary()["nativeStats"]["roots"] if anchor.is_relative_to(r)),None)
                query=(anchor.relative_to(source_root).parts or (personal["title"],))[0] if source_root else personal["title"]
                controls("#projects-search").fill(query)
            project=controls("[data-open-project-root]").first
            project.wait_for()
            shown=controls(".project-path").first
            if personal != projects[0]:
                expect(shown).to_have_attribute("title",re.compile(re.escape(query),re.I))
            sections["projects"]={"total":len(projects),"sample":shown.get_attribute("title")}
            assert Path(shown.get_attribute("title")).exists()
            project.click()
            assert handoffs[-1][0]=="open_project_root"
            measure(page,"projects",output,report)
            controls("[data-organize-project]").first.click()
            expect(controls("[data-mode-key=projects]")).to_have_attribute("aria-pressed","true")
            controls("[data-mode-key=locations]").click()
            facets = api.virtual_locations()["data"]
            for drive in facets:
                controls('.vt-branch [data-v=facet]').filter(has_text=drive["drive"]).click()
                for loc in drive["locations"]:
                    controls('[data-child="'+loc["location"]+'"]').click()
                    expect(controls("[data-total]")).to_have_text(f'{loc["total"]:,} 项')
            path=controls("[data-original]").first
            assert Path(path.get_attribute("title")).exists()
            sections["organizer"]={"locations":facets,"path":path.get_attribute("title")}
            measure(page,"organizer",output,report)
            for mode in ("types","projects"):
                controls(f'[data-mode-key="{mode}"]').click()
                expect(controls(f'[data-mode-key="{mode}"]')).to_have_attribute("aria-pressed","true")
            if fixture:
                tab("文件")
                missing = "absent-in-library"
                search.fill(missing)
                controls(".bento-empty").filter(has_text="没有匹配项").wait_for()
                assert controls(".bento-empty [data-scope=disk]").count() == 0
                # Configure the private executable and verify its live search receives the query.
                from overview_fixture import make_es
                exe = make_es(work)
                with patch("catalog.find_es",return_value=exe):
                    api.configure_index_source(None,None,verify=True)
                    parent = work/"scope"
                    child = parent/"Atlas"
                    child.mkdir(parents=True)
                    sample = child/"scope-proof.txt"
                    sample.write_text("fixture")
                    with patch.dict(os.environ, {"USERPROFILE":str(parent)}):
                        def settings():
                            controls(".top [data-action=settings]").click()
                            expect(controls("#add-native-root")).to_be_enabled()
                        def save():
                            controls('#settings button[value=save]').filter(has_text="保存设置").click()
                            page.wait_for_function("()=>!settingsDialog.open && !state.activeJob")
                            assert api.job()["status"] == "done", api.job()
                        settings()
                        picked_roots.extend([parent, child])
                        for folder in (parent, child):
                            controls("#add-native-root").click()
                            expect(page.get_by_title(str(folder),exact=True)).to_be_visible()
                        child_row = controls(".native-root-line").filter(has=page.get_by_title(str(child),exact=True))
                        child_row.locator("input").uncheck()
                        save()
                        assert api.page({"kind":"文件","text":sample.name},0)["count"] == 0
                        subprocess.run(["git","init","--quiet",str(child)],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
                        assert str(child) in api.index_settings()["defaultRoots"]
                        saved = next(r for r in api.index_settings()["roots"] if r["path"] == str(child))
                        assert saved == {"path":str(child),"enabled":False,"manual":True}
                        settings()
                        child_row.get_by_role("button",name="移除",exact=False).click()
                        save()
                        assert str(child) not in [r["path"] for r in api.index_settings()["roots"]]
                        assert api.page({"kind":"文件","text":sample.name},0)["count"] == 1
                        print("PASS disabled manual root remains removable after git init; parent scan restores its file")
                    for suffix in ("-refresh","-refilter"):
                        if suffix == "-refilter":
                            page.evaluate("startRefresh(true)")
                            page.wait_for_function("()=>!state.activeJob && !requestingRefresh")
                        assert api.summary()["indexMode"] == "native" and api.summary()["everythingConnected"]
                        tab("文件")
                        search.fill(missing+suffix)
                        controls(".bento-empty [data-scope=disk]").click()
                        expect(controls("[data-disk-status]")).to_contain_text("1 项")
                        assert [missing+suffix,0] in directory_calls
            errors.extend(page.evaluate("window.auditErrors || []"))
            assert not errors and not denied,(errors,denied)
        finally:
            report["rpcCounts"]=dict(calls)
            context.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--fixture",action="store_true",help="Scan only generated samples and app registrations.")
    parser.add_argument("--scan-only",action="store_true")
    parser.add_argument("--reuse-scan",action="store_true",help="Use a private snapshot previously created here.")
    args=parser.parse_args()
    output=args.output.resolve()
    if output.is_relative_to(REPO):
        parser.error("use an output directory outside the worktree")
    if not args.reuse_scan and output.is_dir() and any(output.iterdir()):
        parser.error("choose a new or empty output directory")
    output.mkdir(parents=True,exist_ok=True)
    work=output/"isolated"
    marker=work/"native-acceptance-v1"
    if args.reuse_scan:
        if not marker.is_file() or not (output/"scan.json").is_file(): parser.error("missing private scan")
    else:
        work.mkdir()
        marker.touch()
    env={key:str(work/directory) for key,directory in [
        ("LOCALAPPDATA","local"),("APPDATA","roaming"),("TEMP","temp"),("TMP","temp")]}
    for directory in set(env.values()):
        Path(directory).mkdir(exist_ok=True)
    class HiddenProcess(subprocess.Popen):
        def __init__(self,*args,**kwargs):
            kwargs["creationflags"]=kwargs.get("creationflags",0)|subprocess.CREATE_NO_WINDOW
            super().__init__(*args,**kwargs)
    original_image=thumbnails.GET_IMAGE
    def cached_image(address):
        method=original_image(address)
        return lambda item,size,flags,handle:method(item,size,flags|thumbnails.SIIGBF_INCACHEONLY,handle)
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ,env))
        stack.enter_context(patch.object(tempfile,"tempdir",env["TEMP"]))
        stack.enter_context(patch("subprocess.Popen",HiddenProcess))
        stack.enter_context(patch.object(thumbnails,"GET_IMAGE",cached_image))
        stack.enter_context(patch.object(Desktop,"scan_assets",return_value=None))  # Optional background OCR.
        catalog=Catalog(work/"profile")
        Preferences(catalog.data).save({"auto_refresh":False,"theme":"bento","bento_motion":"reduced"})
        source=Everything(catalog.data,"",None)
        # Production native fallback runs with no discoverable ES; never contact an instance.
        stack.enter_context(patch("catalog.find_es",side_effect=ValueError("Everything disabled for acceptance")))
        if args.fixture:
            from overview_fixture import overview_fixture
            from test_workflow_sources import seed
            home = work/"user"
            home.mkdir()
            api, _ = stack.enter_context(overview_fixture(home))
            custom = home/"设计素材"
            custom.mkdir()
            (custom/"样稿.txt").write_text("sample")
            seed(home/"Documents"/"Studio")
            api._preferences.save({"auto_refresh":False,"theme":"bento","bento_motion":"reduced"})
            roots = [custom, home/"Desktop", home/"Documents", home/"Downloads"]
            save_roots(api._catalog.data,[{"path":str(p),"enabled":True} for p in roots])
            dump(output/"scan.json",expect_scan(api,work,delay_projects=True))
            # make_es writes its CSV sample in Documents.
            (work/"Documents").mkdir()
            report={}
            try:
                run_ui(api,work,output,report,fixture=True)
            finally:
                dump(output/"measurements.json",report)
            write_report(output,report,fixture=True)
            print("PASS generated native profile, delayed recognition, both member locations and live search")
            return
        api=Desktop(catalog,Library(catalog),source)
        stack.callback(api._previews.shutdown)
        if not args.reuse_scan:
            # Explicit scope avoids traversing other checkouts or prior audit profiles under the user's home.
            roots=[shell_folder(key,Path.home()/name) for key,name in KNOWN]
            save_roots(catalog.data,[{"path":str(path),"enabled":True} for path in roots],prefer_native=False)
            scan=expect_scan(api,work)
            dump(output/"scan.json",scan)
            print(json.dumps(scan,ensure_ascii=False),flush=True)
        if not args.scan_only:
            report={}
            try:
                run_ui(api,work,output,report)
            finally:
                dump(output/"measurements.json",report)
            write_report(output,report)
            print("Captured",len(FILES),"screenshots in",output,flush=True)


if __name__=="__main__":
    main()
