"""Audit the shipped overview using Desktop RPCs and an isolated, headless Microsoft Edge."""
import argparse
from contextlib import closing
import json
from pathlib import Path
from shutil import copy2
import struct
import subprocess
import sys
import tempfile
import time
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from overview_fixture import make_es, overview_fixture
from catalog import PORTABLE_INSTANCE, read_source_options
from main import main


LAYOUT = """grid => {
  const root=grid.getRootNode(), doc=document.scrollingElement, app=grid.parentElement;
  const visible=el=>el.getClientRects().length>0, rect=el=>el.getBoundingClientRect();
  const assert=(ok,message)=>{if(!ok)throw Error(message)};
  const fits=(a,b)=>a.left>=b.left-.5 && a.right<=b.right+.5 && a.top>=b.top-.5 && a.bottom<=b.bottom+.5;
  const metrics=el=>[el.scrollHeight,el.clientHeight,el.scrollWidth,el.clientWidth];
  const cards=[...grid.children].filter(visible);
  const setup=!grid.querySelector('.first-library').hidden;
  const view={left:0,top:0,right:innerWidth,bottom:innerHeight};
  let buttons=0,titles=0;
  const visibleToast=document.querySelector('#notice:not([hidden])');
  function checkHit(el){
    const b=rect(el);
    assert(fits(b,view),'offscreen '+el.outerHTML.slice(0,140));
    const title=el.matches('h2,h3,.disk-heading');
    if(title)titles++;else if(el.matches('button'))buttons++;
    const label=document.createRange();
    const textNode=[...el.childNodes].find(n=>n.nodeType===Node.TEXT_NODE && n.textContent.trim());
    if(title && textNode)label.selectNodeContents(textNode);
    const target=title && textNode?label.getBoundingClientRect():b;
    assert(el.contains(root.elementFromPoint(target.x+target.width/2,target.y+target.height/2)),
           'covered '+el.outerHTML.slice(0,140));
    if(visibleToast)assert(b.bottom<=rect(visibleToast).top,'toast covers '+el.outerHTML.slice(0,140));
  }
  for(const el of [doc,app,grid,...grid.querySelectorAll('section,.ag,.home-shortcut-grid,.app-tile')].filter(visible)){
    assert(el.scrollHeight<=el.clientHeight && el.scrollWidth<=el.clientWidth,el.className+' overflow '+metrics(el)+' '+cards.map(c=>c.className+':'+Math.round(rect(c).height)));
  }
  assert(cards.length===(setup?4:8),'visible cards '+cards.map(c=>c.className));
  for(const [i,card] of cards.entries()){
    const bounds=rect(card);
    assert(fits(bounds,rect(grid)),card.className+' clipped');
    for(const other of cards.slice(i+1)){
      const b=rect(other);
      assert(bounds.right<=b.left || b.right<=bounds.left || bounds.bottom<=b.top || b.bottom<=bounds.top,'overlapping cards');
    }
    for(const el of card.querySelectorAll('h2,h3,p,input,button,.app-tile,i,strong,small,.disk-heading')){
      if(!visible(el))continue;
      assert(fits(rect(el),bounds),card.className+' clips '+el.textContent);
      if(el.matches('h2,h3,.disk-heading,button,input'))checkHit(el);
    }
  }
  const tiles=[...grid.querySelectorAll('.app-tile')].filter(visible);
  for(const el of root.querySelectorAll('.top button')){
    if(!visible(el))continue;
    checkHit(el);
  }
  for(const tile of tiles){
    for(const el of tile.querySelectorAll('strong,i,small')){
      if(visible(el))assert(fits(rect(el),rect(tile)),'clipped launcher content');
    }
  }
  const first=tiles.filter(el=>Math.abs(rect(el).top-rect(tiles[0]).top)<1);
  assert(first.length>0 && visible(grid.querySelector('[data-launch-all]')), 'missing launcher');
  assert(fits(rect(grid.querySelector('.apps h3')),rect(grid)), 'launcher title clipped');
  const links=grid.querySelector('.home-shortcut-grid'), more=grid.querySelector('[data-expand-places]');
  assert(rect(more).top-rect(links).bottom<16,'floating places expander');
  if(innerWidth===960)assert(first.length===tiles.length,'compact launcher should have one row');
  return {viewport:[innerWidth,innerHeight],page:metrics(doc),surface:metrics(app),grid:metrics(grid),
          tiles:tiles.length,firstRow:first.length,firstRowBottom:rect(first[0]).bottom,buttons,titles,covered:0};
}"""


def overview_page(browser, base, api, rpc):
    page = browser.new_page(viewport={"width":1104, "height":661}, device_scale_factor=1)
    page.clock.install()
    errors = []
    page.on("pageerror", lambda error:errors.append(str(error)))
    page.set_default_timeout(10000)
    html = base / "index.html"
    html.write_text(api.page_html(organizer=True), encoding="utf8")
    page.expose_function("bridge", rpc)
    page.add_init_script("""window.holdNext=new Set(); window.releaseReply={};
      window.pywebview={api:new Proxy({}, {get:(_,name)=>async(...args)=>{
        const hold=holdNext.delete(name);
        const result=await bridge(name,args);
        if(hold)await new Promise(resolve=>releaseReply[name]=resolve);
        return result;
      }})}""")
    page.goto(html.as_uri())
    page.evaluate("""() => {
        window.redNotices=[];
        const n=document.getElementById('notice');
        new MutationObserver(()=>{if(!n.hidden&&n.classList.contains('error'))redNotices.push(n.textContent)})
            .observe(n,{attributes:true,childList:true,subtree:true});
    }""")
    return page, errors


def connection_settings(page):
    page.locator('.top [data-action="settings"]').click()
    options = page.locator("#settings details")
    if not options.evaluate("el => el.open"):
        options.locator("summary").click()


def audit_local_settings(browser, base, output):
    base.mkdir()
    with overview_fixture(base) as (api, _):
        custom = base / "Documents" / "自定义素材目录"
        custom.mkdir()
        sample = custom / "selected-source.py"
        sample.touch()
        api._library.rebuild(lambda _: None, apps_only=True)
        api._preferences.save({"auto_refresh": False})
        api._window = Mock(native=None)
        api._window.create_file_dialog.return_value = [str(custom)]
        page, errors = overview_page(browser, base, api, lambda name, args: getattr(api, name)(*args))
        page.evaluate("holdNext.add('virtual_summary'); window.dispatchEvent(new Event('pywebviewready'))")
        page.wait_for_function("()=>state.data?.indexMode==='native' && !state.activeJob")
        assert api.page({"kind":"文件","text":"整理样本"}, 0)["count"] == 1
        page.wait_for_function("()=>!!releaseReply.virtual_summary")
        page.locator('.tabs [data-tab="首页"]').click()
        page.locator('[data-home-count="files"]').wait_for()
        page.evaluate("()=>releaseReply.virtual_summary()")
        settings = page.locator('.top [data-action="settings"]')
        settings.click()
        roots = page.locator("#native-roots input")
        roots.first.wait_for()
        for checkbox in roots.all():
            checkbox.uncheck()
        page.locator("#add-native-root").click()
        added = page.locator("#native-roots label").filter(has_text=custom.name)
        added.wait_for()
        assert added.locator("input").is_checked()
        page.get_by_role("button", name="保存设置").click()
        page.locator("#settings").wait_for(state="hidden")
        page.wait_for_function("()=>!state.activeJob && state.data?.counts.files===1")
        assert [i["path"] for i in api.page({"kind":"文件"}, 0)["items"]] == [str(sample)]
        settings.click()
        added.wait_for()
        assert added.locator("input").is_checked() and page.locator("#native-roots input:checked").count() == 1
        page.set_viewport_size({"width":1120, "height":700})
        line = added.locator("..")
        remove = line.get_by_role("button", name="移除 "+str(custom))
        remove.scroll_into_view_if_needed()
        assert line.evaluate("""el=>{
          const [label,button]=el.children, a=label.getBoundingClientRect(), b=button.getBoundingClientRect();
          return a.right<=b.left && a.left>=0 && b.right<=innerWidth && b.bottom<=innerHeight &&
            button.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2));
        }""")
        png=page.screenshot(path=output/"custom-root-1120x700.png")
        assert struct.unpack(">II",png[16:24])==(1120,700)
        page.emulate_media(forced_colors="active")
        assert remove.evaluate("el=>getComputedStyle(el).color!==getComputedStyle(el).backgroundColor")
        added.locator("input").focus()
        page.keyboard.press("Tab")
        assert remove.evaluate("el=>document.activeElement===el")
        assert remove.evaluate("el=>getComputedStyle(el).outlineStyle!=='none'")
        page.emulate_media(forced_colors="none")
        added.locator("input").uncheck()
        page.locator('#native-roots input').evaluate_all("(els,path)=>els.find(el=>el.value===path).click()", str(custom.parent))
        page.get_by_role("button", name="保存设置").click()
        page.wait_for_function("()=>!state.activeJob && state.data.counts.files===0")
        settings.click()
        remove.click()
        page.get_by_role("button", name="保存设置").click()
        page.wait_for_function("()=>!state.activeJob && state.data.counts.files===1")
        assert [i["path"] for i in api.page({"kind":"文件"},0)["items"]] == [str(sample)]
        assert all(r["path"]!=str(custom) for r in api.index_settings()["roots"])
        offline = custom.with_name("offline")
        custom.rename(offline)
        before = api.job()["id"]
        connection_settings(page)
        page.locator("#rebuild").click()
        page.wait_for_function("()=>!state.activeJob && !requestingRefresh")
        assert api.job()["id"] == before+1 and api.job()["status"] == "done"
        assert [i["path"] for i in api.page({"kind":"文件"},0)["items"]] == [str(sample)]
        offline.rename(custom)
        # A recent out-of-scope file event must not postpone yesterday's full refresh.
        with closing(api._catalog.connect()) as db, db:
            db.execute("UPDATE meta SET value='2000-01-01T00:00:00Z' WHERE key='full_scan_time'")
        api._library.sync_file_paths([base/"outside.txt"])
        settings.click()
        page.locator("#auto-refresh").check()
        page.get_by_role("button", name="保存设置").click()
        page.locator("#settings").wait_for(state="hidden")
        before=api.job()["id"]
        page.evaluate("loadSummary()")
        page.clock.fast_forward(2 * 3_600_000)
        page.evaluate("refreshIfDue()")
        page.wait_for_function("()=>state.data.fullScanTime.slice(0,4)!=='2000' && !state.activeJob")
        assert api.job()["automatic"] and api.job()["id"]==before+1
        assert not errors, errors
        page.close()
        print("PASS apps-only migration and saved checkbox selection, including custom directory", flush=True)


def audit_startup_save(browser, base, output):
    base.mkdir()
    with overview_fixture(base) as (api, _):
        exe = make_es(base)
        api._window = Mock(native=None)
        api._window.create_file_dialog.return_value = [str(exe)]
        api.configure_index_source("", api.pick_index_tool(), verify=True)
        api._catalog.refresh(api._source, lambda _: None)
        api._library.rebuild(lambda _: None)
        exports = exe.with_name("exports.txt")
        summaries, refreshes = [], []

        def rpc(name, args):
            result = getattr(api, name)(*args)
            if name == "summary":
                summaries.append((args, result["source"], result["sourceRevision"], result["ready"]))
            if name == "refresh":
                refreshes.append((args, result["sourceRevision"]))
            return result

        page, errors = overview_page(browser, base, api, rpc)
        page.evaluate("""() => {
            holdNext.add('summary');
            holdNext.add('refresh');  // Let the export run, but defer UI job polling.
            const load = loadSummary;
            loadSummary = (...args) => {
                const result = load(...args);
                window.firstLoad ??= result;
                return result;
            };
            window.dispatchEvent(new Event('pywebviewready'));
        }""")
        page.wait_for_function("()=>!!releaseReply.summary")
        assert summaries == [([True], "", 1, True)] and page.evaluate("state.data === null")
        page.locator('.tabs [data-tab="首页"]').click()
        settings = page.locator('.top [data-action="settings"]')
        connection_settings(page)
        page.locator("#source").select_option(PORTABLE_INSTANCE)
        page.locator("#pick-index-tool").click()
        page.get_by_text(str(exe), exact=True).wait_for()
        page.get_by_role("button", name="保存设置").click()
        page.wait_for_function("()=>!settingsDialog.open || !id('index-source-error').hidden")
        disk = base / "profile" / "source.json"
        expected_disk = {"instance": PORTABLE_INSTANCE, "es": str(exe)}
        assert json.loads(disk.read_text("utf8")) == expected_disk
        assert not page.locator("#settings").is_visible(), page.locator("#index-source-error").inner_text()
        page.wait_for_function("()=>!!releaseReply.refresh")
        deadline = time.monotonic() + 10
        while (job := api.job())["status"] == "running" and time.monotonic() < deadline:
            time.sleep(.025)
        assert job["status"] == "done", job
        instances = exports.read_text().splitlines()
        assert instances == ["(default)", PORTABLE_INSTANCE], (instances, refreshes, api.job())
        assert refreshes == [([PORTABLE_INSTANCE, False, False, True], 2)]
        assert page.evaluate("[state.data,state.source,state.sourceRevision]") == [None, PORTABLE_INSTANCE, 2]

        # No newer request has superseded the old request. Block subsequent summaries
        # until after checking the UI so a current reply cannot conceal a rollback.
        page.evaluate("""async () => {
            const rpc = window.bridge, gate = Promise.withResolvers();
            window.resumeSummaries = gate.resolve;
            window.bridge = async (name, args) => {
                if (name === 'summary') await gate.promise;
                return rpc(name, args);
            };
            releaseReply.summary();
            await firstLoad;
        }""")
        assert summaries == [([True], "", 1, True)]
        assert page.evaluate("[state.source,state.sourceRevision]") == [PORTABLE_INSTANCE, 2]
        assert page.evaluate("state.data === null")
        connection_settings(page)
        assert page.locator("#source").input_value() == PORTABLE_INSTANCE
        assert page.locator("#index-tool").inner_text() == str(exe)
        assert json.loads(disk.read_text("utf8")) == expected_disk
        assert api.summary()["sourceRevision"] == 2
        page.screenshot(path=output / "startup-after-old-summary.png")
        page.locator("#settings [data-cancel-settings]").click()
        page.evaluate("()=>{resumeSummaries(); releaseReply.refresh();}")
        page.wait_for_function("()=>state.data?.ready && !state.activeJob && !requestingRefresh")
        assert page.evaluate("[state.data.source,state.data.sourceRevision]") == [PORTABLE_INSTANCE, 2]
        assert len(refreshes) == 1 and not errors and not page.evaluate("redNotices")
        print("PASS startup summary(default, v1) held; settings closed with data=null; one FileCatalog v2 "
              "refresh and export; old reply consumed before fresh summaries, UI and source.json kept "
              "FileCatalog and selected es.exe; loaded snapshot at v2", flush=True)
        page.close()


def audit_partial_save(browser, base, output, field):
    base.mkdir()
    with overview_fixture(base) as (api, _):
        exe = make_es(base)
        api._window = Mock(native=None)
        api._window.create_file_dialog.return_value = [str(exe)]
        api.configure_index_source(PORTABLE_INSTANCE, api.pick_index_tool(), verify=True)
        api._catalog.refresh(api._source, lambda _: None)
        api._library.rebuild(lambda _: None)
        disk = api._source.data / "source.json"
        original = {"instance": PORTABLE_INSTANCE, "es": str(exe)}
        original_bytes = json.dumps(original, indent=3).encode("utf-8-sig")
        disk.write_bytes(original_bytes)
        expected = original.copy()
        export_log = exe.with_name("exports.txt")
        calls = {"configure_index_source": [], "refresh": [], "save_preferences": [], "summary": []}

        def rpc(name, args):
            if name in calls:
                calls[name].append(args)
            return getattr(api, name)(*args)

        page, errors = overview_page(browser, base, api, rpc)
        page.evaluate("""()=>{holdNext.add('summary'); window.dispatchEvent(new Event('pywebviewready'));}""")
        page.wait_for_function("()=>!!releaseReply.summary")
        assert calls["summary"] == [[True]] and page.evaluate("state.data === null")
        page.locator('.tabs [data-tab="首页"]').click()
        settings = page.locator('.top [data-action="settings"]')
        connection_settings(page)
        source = page.locator("#source")
        picker = page.locator("#pick-index-tool")
        tool = page.locator("#index-tool")
        if field == "clear":
            # A canceled session and its pending picker reply cannot dirty the new one.
            source.select_option("")
            page.evaluate("holdNext.add('pick_index_tool'); void 0")
            picker.click()
            page.wait_for_function("()=>!!releaseReply.pick_index_tool")
            page.locator("#settings [data-cancel-settings]").click()
            connection_settings(page)
            page.evaluate("()=>releaseReply.pick_index_tool()")
            assert not page.evaluate("settingsDialog.preserveOnSummon()")
        if field == "preferences":
            page.locator("#auto-refresh").uncheck()
        elif field == "instance":
            source.select_option("")  # Explicit default, same value as the initial blank control.
            expected["instance"] = ""
        else:
            # Exercise the selected executable or automatic lookup using a private copy.
            folder = base / "replacement" if field == "tool" else api._source.data
            folder.mkdir(exist_ok=True)
            replacement = copy2(exe, folder)
            copy2(exe.with_name("files.csv"), folder)
            export_log = folder / "exports.txt"
            if field == "tool":
                api._window.create_file_dialog.return_value = [str(replacement)]
                picker.click()
                page.get_by_text(str(replacement), exact=True).wait_for()
                expected["es"] = str(replacement)
            else:
                page.locator("#reset-index-tool").click()
                page.evaluate("()=>releaseReply.summary()")
                page.wait_for_function("()=>state.data?.ready")
                assert source.input_value() == PORTABLE_INSTANCE and tool.inner_text() == "自动查找"
                expected["es"] = ""

        page.get_by_role("button", name="保存设置").click()
        page.locator("#settings").wait_for(state="hidden")
        if field != "clear":
            page.evaluate("()=>releaseReply.summary()")
        page.wait_for_function("()=>state.data?.ready && !state.activeJob && !requestingRefresh")
        assert read_source_options(api._source.data) == expected
        assert page.evaluate("[state.data.source, state.data.indexTool]") == [expected["instance"], expected["es"]]
        assert api._source.instance == expected["instance"] and str(api._source.es_path or "") == expected["es"]
        if field == "preferences":
            assert calls["save_preferences"] == [[{"auto_refresh": False}]] and not api.preferences()["auto_refresh"]
            assert calls["configure_index_source"] == calls["refresh"] == [] and api.job()["id"] == 0
            assert disk.read_bytes() == original_bytes and export_log.read_text().splitlines() == [PORTABLE_INSTANCE]
            print(f"PASS auto_refresh=False persisted, all {len(original_bytes)} original source.json bytes retained")
        else:
            assert not calls["save_preferences"] and len(calls["configure_index_source"]) == len(calls["refresh"]) == 1
            assert calls["configure_index_source"][0][:2] == (
                ["", None] if field == "instance" else [None, expected["es"]])
            assert api.job()["status"] == "done"
            exports = [PORTABLE_INSTANCE, "(default)"] if field == "instance" else [PORTABLE_INSTANCE]
            assert export_log.read_text().splitlines() == exports
        connection_settings(page)
        assert source.input_value() == expected["instance"] and tool.inner_text() == (expected["es"] or "自动查找")
        assert page.locator("#auto-refresh").is_checked() == (field != "preferences")
        page.screenshot(path=output / f"startup-{field}.png")
        assert not errors and not page.evaluate("redNotices"), errors
        print(f"PASS startup {field}: configure={len(calls['configure_index_source'])}, "
              f"refresh={len(calls['refresh'])}, disk={expected}, exports={export_log.read_text().splitlines()}", flush=True)
        page.close()


def audit_cli_connection(browser, base, output, instance):
    base.mkdir()
    disk = base / "profile" / "source.json"
    original = json.dumps({"instance": "", "es": ""}, indent=3).encode("utf-8-sig")
    exe = base / "tools" / "es.exe"

    def from_command_line(catalog):
        disk.write_bytes(original)
        make_es(base)
        # Keep auto-discovery local and offline, even on machines with es.exe on PATH.
        copy2(exe, catalog.data)
        (catalog.data / "offline").touch()
        exe.with_name("offline").touch()
        argv = ["main.py", "--data-dir", str(catalog.data), "--es", str(exe)]
        if instance:
            argv.extend(["--instance", instance])
        with patch.object(sys, "argv", argv), patch("launcher_signal.LauncherSignal") as signal, \
                patch("desktop.Desktop.run", autospec=True) as run:
            signal.return_value.existing = False
            main()
        return run.call_args.args[0]

    with overview_fixture(base, create_desktop=from_command_line) as (api, _):
        api._window = Mock(native=None)
        calls = []

        def rpc(name, args):
            result = getattr(api, name)(*args)
            if name in ("configure_index_source", "refresh"):
                calls.append((name, args, result))
            return result

        page, errors = overview_page(browser, base, api, rpc)
        page.evaluate("window.dispatchEvent(new Event('pywebviewready'))")
        page.wait_for_function("()=>state.data?.appsReady && !state.activeJob && !requestingRefresh")
        calls.clear()
        exe.with_name("offline").unlink()
        page.locator('.tabs [data-tab="首页"]').click()
        connection_settings(page)
        assert page.locator("#source").input_value() == instance
        assert page.locator("#index-tool").inner_text() == str(exe)
        page.locator("#verify-index").click()
        page.wait_for_function("()=>!settingsDialog.open || !id('index-source-error').hidden")
        assert not page.locator("#settings").is_visible(), page.locator("#index-source-error").inner_text()
        page.wait_for_function("()=>state.data?.ready && !state.activeJob && !requestingRefresh")
        assert [(name, args) for name, args, _ in calls] == [
            ("configure_index_source", [None, None, True]), ("refresh", [instance, False, False, True])]
        saved, started = (result for _, _, result in calls)
        assert saved["everythingConnected"] and (saved["source"], saved["indexTool"]) == (instance, str(exe))
        assert started["status"] == "running" and api.job()["status"] == "done"
        assert exe.with_name("exports.txt").read_text().splitlines() == [instance or "(default)"]
        assert disk.read_bytes() == original
        assert not errors and not page.evaluate("redNotices"), errors
        page.screenshot(path=output / f"{base.name}.png")
        print(f"PASS untouched CLI connection: tool={exe}, export instance={instance or '(default)'}, "
              f"one verified refresh, retained {len(original)} source.json bytes", flush=True)
        page.close()


def audit(base, output):
    allowed = {"preferences","system_pages","set_chrome","summary","refresh","job","page","dashboard",
               "virtual_summary","virtual_status","virtual_projects","virtual_items","virtual_project","virtual_rules","browse_locations","storage_volumes",
               "storage_groups","project_status","list_projects","sync_shortcuts","previews","related",
               "pick_index_tool","configure_index_source","launcher_items","asset_status","scan_projects",
               "recent_project_visits","search_projects","asset_search","disk_search","chronology","daily_entries",
               "index_settings"}
    with overview_fixture(base) as (api, _), sync_playwright() as pw:
        api._window = Mock(native=None)
        receipts, finished, refresh_args = [], [], []
        def rpc(name, args):
            assert name in allowed, name
            result = getattr(api, name)(*args)
            if name == "refresh":
                receipts.append(result)
                refresh_args.append(args)
            if name == "job" and result["status"] in ("done","error"):
                finished.append(result)
            return result

        browser = pw.chromium.launch(channel="msedge", headless=True, args=["--headless=new","--disable-gpu"])
        print("Microsoft Edge", browser.version, flush=True)
        audit_local_settings(browser, base / "native-settings", output)
        for instance in ("", "WorkIndex"):
            audit_cli_connection(browser, base / ("cli-" + (instance or "default")), output, instance)
        for field in ("preferences", "instance", "tool", "clear"):
            audit_partial_save(browser, base / field, output, field)
        audit_startup_save(browser, base / "startup", output)
        page, errors = overview_page(browser, base, api, rpc)
        page.evaluate("window.dispatchEvent(new Event('pywebviewready'))")

        def done(n):
            page.wait_for_function("""()=>window.themeHost.core.state.data?.appsReady &&
                !window.themeHost.core.state.activeJob && !requestingRefresh""")
            assert len(receipts) == len(finished) == n, (receipts, finished)
            start, end = receipts[-1], finished[-1]
            assert start["status"]=="running" and start["id"]==end["id"]==n
            assert end["status"] == "done" and start["message"] and end["message"] and end["appsReady"]

        page.locator(".virtual-workspace [data-v-range]").filter(has_text="共 0 项").wait_for()
        done(1)
        assert receipts[0]["automatic"]
        overview = page.locator('.tabs [data-tab="首页"]')
        overview.click()
        grid = page.locator(".bento-overview")
        grid.locator('[data-home-count="apps"]').filter(has_text="134").wait_for()
        assert api.page({"kind":"文件"}, 0)["count"] > 0
        refresh = page.locator('.top [data-action="refresh"]')
        for n in (2,3):
            refresh.click()
            done(n)
        page.locator("[data-organizer-entry]").click()
        page.locator(".virtual-workspace [data-v-range]").filter(has_text="共 0 项").wait_for()
        overview.click()
        connection_settings(page)
        picker = page.locator("#pick-index-tool")
        assert picker.is_visible()
        save = page.locator("#verify-index")
        save.click()
        error = page.locator("#index-source-error")
        error.wait_for()
        assert "es.exe" in error.inner_text() and page.get_by_role("alert").count()==1
        assert page.locator("#notice").is_hidden(), page.evaluate("redNotices")
        page.locator("#settings [data-cancel-settings]").click()
        connection_settings(page)
        page.locator("#rebuild").click()
        done(4)
        grid.locator(".app-tile i.has-image").first.wait_for()
        for w,h in [(1104,661),(1120,700),(960,600),(1280,800)]:
            page.set_viewport_size({"width":w,"height":h})
            page.evaluate("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
            result = grid.evaluate(LAYOUT)
            print(json.dumps(result), flush=True)
            if w==1120:
                path = output / f"overview-{w}x{h}.png"
                png = page.screenshot(path=path)
                assert struct.unpack(">II", png[16:24]) == (w,h)
        grid.locator("[data-launch-all]").click()
        page.wait_for_function("()=>window.themeHost.core.state.view.kind==='应用' && window.themeHost.core.state.result.count===134")
        page.locator("[data-organizer-entry]").click()
        overview.click()
        toast = page.locator("#notice.error")
        summaries = "window.themeHost.core.state.data"

        def measure(scenario, width, height):
            page.set_viewport_size({"width":width, "height":height})
            page.evaluate("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
            result = grid.evaluate(LAYOUT)
            print(scenario, json.dumps(result), flush=True)
            return result["grid"][:2]

        def click_failure(action, expected_id, message="导出失败（8）"):
            toast.wait_for(state="hidden")
            count = page.evaluate("redNotices.length")
            action()
            toast.wait_for()
            failure = api.job()
            assert failure["status"] == "error" and failure["id"] == expected_id, failure
            assert message in failure["message"] == toast.inner_text()
            assert page.evaluate("redNotices")[count:] == [failure["message"]]
            assert failure["message"] not in grid.inner_text() and error.is_hidden()
            assert toast.bounding_box()["y"] >= grid.evaluate("g=>g.getBoundingClientRect().bottom")

        def expire_toast():
            page.clock.fast_forward(7100)
            toast.wait_for(state="hidden")

        exe = make_es(base)
        export_error = exe.with_name("export-error")
        export_error.touch()
        api._window.create_file_dialog.return_value = [str(exe)]
        before = measure("native snapshot before toast", 1104, 661)
        connection_settings(page)
        picker.click()
        page.get_by_text(str(exe), exact=True).wait_for()
        click_failure(save.click, 5)
        assert measure("native snapshot with toast", 1104, 661) == before
        png = page.screenshot(path=output/"overview-1104x661-error.png")
        assert struct.unpack(">II", png[16:24]) == (1104,661) and toast.is_visible()
        places = grid.locator("[data-expand-places]")
        places.click()
        assert places.get_attribute("aria-expanded") == "true" and toast.is_visible()
        places.click()
        assert places.get_attribute("aria-expanded") == "false"
        expire_toast()
        before = measure("native snapshot before toast", 1120, 700)
        click_failure(refresh.click, 6)
        assert measure("native snapshot with toast", 1120, 700) == before
        expire_toast()
        export_error.unlink()

        # Hold an already-read default summary and the reply to a committed save.
        # Deliver the timer RPC between that commit and the UI receiving its receipt.
        connection_settings(page)
        page.locator("#source").select_option(PORTABLE_INSTANCE)
        page.evaluate("""()=>{holdNext.add('summary'); window.oldSummary=loadSummary();
            holdNext.add('configure_index_source');}""")
        page.wait_for_function("()=>!!releaseReply.summary")
        save.click()
        page.wait_for_function("()=>!!releaseReply.configure_index_source")
        assert read_source_options(api._source.data) == {"instance":PORTABLE_INSTANCE,"es":str(exe)}
        assert page.evaluate("state.source") == ""
        with patch("desktop.save_source_options", side_effect=AssertionError("refresh wrote source settings")):
            page.clock.fast_forward(24 * 3_600_000 + 60_000)
            page.wait_for_function("()=>state.activeJob===7")
            assert refresh_args[-1][:3] == ["",False,True] and receipts[-1]["source"] == PORTABLE_INSTANCE
            page.wait_for_function("()=>state.data.ready && state.source==='FileCatalog'")
            done(7)
            assert exe.with_name("exports.txt").read_text().splitlines() == [PORTABLE_INSTANCE]
            page.evaluate("()=>releaseReply.configure_index_source()")
            page.locator("#settings").wait_for(state="hidden")
            page.wait_for_function("()=>state.activeJob===8")
            done(8)
        page.evaluate("async()=>{releaseReply.summary(); await oldSummary;}")
        assert page.evaluate("[state.source,state.data.source,state.data.indexTool]") == [PORTABLE_INSTANCE,PORTABLE_INSTANCE,str(exe)]
        assert read_source_options(api._source.data) == {"instance":PORTABLE_INSTANCE,"es":str(exe)}
        assert exe.with_name("exports.txt").read_text().splitlines() == [PORTABLE_INSTANCE]*2
        with closing(api._catalog.connect()) as db:
            assert db.execute("SELECT value FROM meta WHERE key='source'").fetchone()[0] == PORTABLE_INSTANCE
        assert api.page({"kind":"文件", "text":"快照示例"},0)["count"] == 1
        snapshot = api.summary()["catalogTime"]
        assert grid.locator(".home-files").is_visible() and page.evaluate(summaries+".everythingConnected")
        print("PASS held settings reply, old default timer, delayed summary, disk and actual export FileCatalog")
        export_error.touch()
        before = measure("connected before toast", 1120, 700)
        click_failure(refresh.click, 9)
        assert not refresh_args[-1][2] and not refresh_args[-1][3]
        assert measure("connected with toast", 1120, 700) == before
        assert page.evaluate(summaries+".everythingConnected") and api.summary()["catalogTime"] == snapshot
        assert api.page({"kind":"文件", "text":"快照示例"},0)["count"] == 1
        expire_toast()
        offline = exe.with_name("offline")
        offline.touch()
        refresh.click()
        page.get_by_text("历史快照", exact=False).first.wait_for()
        done(10)
        assert grid.locator(".home-files").is_visible() and grid.locator(".disk").is_visible()
        grid.locator("[data-search]").fill("快照示例")
        page.locator("[data-items] [data-item]").filter(has_text="快照示例").first.wait_for()
        assert len(page.evaluate("redNotices"))==3 and not errors, errors
        page.locator("[data-organizer-entry]").click()
        overview.click()
        before = measure("history before toast", 1280, 800)
        offline.unlink()
        connection_settings(page)
        def disconnect_after_verification():
            page.evaluate("holdNext.add('configure_index_source'); void 0")
            save.click()
            page.wait_for_function("()=>!!releaseReply.configure_index_source")
            offline.touch()
            page.evaluate("()=>releaseReply.configure_index_source()")
        page.evaluate("delete releaseReply.configure_index_source")
        click_failure(disconnect_after_verification, 11, "未连接")
        assert not page.evaluate(summaries+".everythingConnected")
        assert measure("history with toast", 1280, 800) == before
        expire_toast()
        offline.unlink()
        connection_settings(page)
        click_failure(save.click, 12)
        assert page.evaluate(summaries+".everythingConnected") and api.summary()["catalogTime"] == snapshot
        assert api.page({"kind":"文件", "text":"快照示例"},0)["count"]==1
        assert len(finished) == len(receipts) == 12 and len(page.evaluate("redNotices")) == 5
        assert not errors, errors
        print("PASS cold organizer, 134 apps, repeat updates, both actions, inline error, cached search, export recovery, four viewports")
        print("Refresh receipts:", json.dumps(list(zip(receipts, finished)), ensure_ascii=False), flush=True)
        print("PASS five real failed updates and five error notices", flush=True)
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=True)

    class HiddenProcess(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
            super().__init__(*args, **kwargs)

    with tempfile.TemporaryDirectory(prefix="IndexDesk-overview-", dir=Path.home()/"Documents",
                                     ignore_cleanup_errors=True) as temp:
        with patch("subprocess.Popen", HiddenProcess):
            audit(Path(temp), output)
