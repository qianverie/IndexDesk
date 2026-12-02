"""Audit the shipped overview using Desktop RPCs and an isolated, headless Microsoft Edge."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from overview_fixture import make_es, overview_fixture


LAYOUT = """grid => {
  const root=grid.getRootNode(), doc=document.scrollingElement, app=grid.parentElement;
  const visible=el=>el.getClientRects().length>0, rect=el=>el.getBoundingClientRect();
  const assert=(ok,message)=>{if(!ok)throw Error(message)};
  const fits=(a,b)=>a.left>=b.left-.5 && a.right<=b.right+.5 && a.top>=b.top-.5 && a.bottom<=b.bottom+.5;
  const metrics=el=>[el.scrollHeight,el.clientHeight,el.scrollWidth,el.clientWidth];
  for(const el of [doc,app,grid,...grid.querySelectorAll('section,.ag,.home-shortcut-grid,.app-tile')].filter(visible)){
    assert(el.scrollHeight<=el.clientHeight && el.scrollWidth<=el.clientWidth,el.className+' overflow '+metrics(el));
  }
  const cards=[...grid.children].filter(visible);
  assert(cards.length===4,'expected four cards');
  for(const [i,card] of cards.entries()){
    const bounds=rect(card);
    assert(fits(bounds,rect(grid)),card.className+' clipped');
    for(const other of cards.slice(i+1)){
      const b=rect(other);
      assert(bounds.right<=b.left || b.right<=bounds.left || bounds.bottom<=b.top || b.bottom<=bounds.top,'overlapping cards');
    }
    for(const el of card.querySelectorAll('h2,h3,p,input,button,.app-tile,i,strong,small')){
      if(!visible(el))continue;
      assert(fits(rect(el),bounds),card.className+' clips '+el.textContent);
      if(el.matches('button,input')){
        const b=rect(el);
        assert(el.contains(root.elementFromPoint(b.x+b.width/2,b.y+b.height/2)), 'covered '+el.outerHTML.slice(0,140));
      }
    }
  }
  const tiles=[...grid.querySelectorAll('.app-tile')].filter(visible);
  const view={left:0,top:0,right:innerWidth,bottom:innerHeight};
  for(const el of root.querySelectorAll('.top button')){
    if(!visible(el))continue;
    const b=rect(el);
    assert(fits(b,view) && el.contains(root.elementFromPoint(b.x+b.width/2,b.y+b.height/2)),
           'clipped or covered toolbar control '+el.textContent);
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
          tiles:tiles.length,firstRow:first.length,firstRowBottom:rect(first[0]).bottom};
}"""


def audit(base, output):
    allowed = {"preferences","system_pages","set_chrome","summary","refresh","job","page","dashboard",
               "organizer_workspace","organizer_thumbnail","organizer_history","browse_locations","storage_volumes",
               "storage_groups","project_status","list_projects","sync_shortcuts","previews","related",
               "pick_index_tool","configure_index_source","launcher_items","asset_status","scan_projects",
               "recent_project_visits","search_projects","asset_search","disk_search","chronology","daily_entries"}
    with overview_fixture(base) as (api, _), sync_playwright() as pw:
        api._window = Mock(native=None)
        receipts, finished = [], []
        def rpc(name, args):
            assert name in allowed, name
            result = getattr(api, name)(*args)
            if name == "refresh":
                receipts.append(result)
            if name == "job" and result["status"] == "done":
                finished.append(result)
            return result

        browser = pw.chromium.launch(channel="msedge", headless=True, args=["--headless=new","--disable-gpu"])
        print("Microsoft Edge", browser.version, flush=True)
        page = browser.new_page(viewport={"width":1104, "height":661}, device_scale_factor=1)
        errors = []
        page.on("pageerror", lambda error:errors.append(str(error)))
        page.set_default_timeout(10000)
        html = base / "index.html"
        html.write_text(api.page_html(organizer=True), encoding="utf8")
        page.expose_function("bridge", rpc)
        page.add_init_script("window.pywebview={api:new Proxy({}, {get:(_,name)=>(...args)=>bridge(name,args)})}")
        page.goto(html.as_uri())
        page.evaluate("""() => {
            window.redNotices=[];
            const n=document.getElementById('notice');
            new MutationObserver(()=>{if(!n.hidden&&n.classList.contains('error'))redNotices.push(n.textContent)})
                .observe(n,{attributes:true,childList:true,subtree:true});
            window.dispatchEvent(new Event('pywebviewready'));
        }""")

        def done(n):
            page.wait_for_function("""()=>window.themeHost.core.state.data?.appsReady &&
                !window.themeHost.core.state.activeJob && !requestingRefresh""")
            assert len(receipts) == len(finished) == n, (receipts, finished)
            start, end = receipts[-1], finished[-1]
            assert start["status"]=="running" and start["id"]==end["id"]==n
            assert start["message"] and end["message"] and end["appsReady"]

        page.locator(".org-main .stage").wait_for()
        done(1)
        assert receipts[0]["automatic"]
        overview = page.locator('[data-do="overview"]')
        overview.click()
        greeting = page.get_by_text("已发现 134 个应用", exact=True)
        greeting.wait_for()
        grid = page.locator("[data-home]")
        assert api.page({"kind":"文件"}, 0)["count"] == 0
        refresh = page.locator('.top [data-action="refresh"]')
        for n in (2,3):
            refresh.click()
            done(n)
        card = grid.locator(".first-library")
        assert card.locator("p:visible").count() == 1
        primary = card.get_by_role("button", name="打开文件整理台")
        primary.click()
        page.locator(".org-main .stage").wait_for()
        overview.click()
        connect = grid.get_by_role("button", name="连接 Everything")
        connect.click()
        picker = page.locator("#pick-index-tool")
        assert picker.evaluate("el=>el===document.activeElement")
        save = page.get_by_role("button", name="保存设置")
        save.click()
        error = page.locator("#index-source-error")
        error.wait_for()
        assert "es.exe" in error.inner_text() and page.get_by_role("alert").count()==1
        assert page.locator("#notice").is_hidden(), page.evaluate("redNotices")
        page.locator("#settings [data-cancel-settings]").click()
        connect.click()
        page.get_by_role("button", name="读取本机索引").click()
        done(4)
        grid.locator(".app-tile i.has-image").first.wait_for()
        for w,h in [(1104,661),(1120,700),(960,600),(1280,800)]:
            page.set_viewport_size({"width":w,"height":h})
            page.evaluate("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
            result = grid.evaluate(LAYOUT)
            print(json.dumps(result), flush=True)
            if w!=1280:
                path = output / f"overview-{w}x{h}.png"
                png = page.screenshot(path=path)
                assert struct.unpack(">II", png[16:24]) == (w,h)
        grid.locator("[data-launch-all]").click()
        page.wait_for_function("()=>window.themeHost.core.state.view.kind==='应用' && window.themeHost.core.state.result.count===134")
        page.locator("[data-organizer-entry]").click()
        overview.click()
        exe = make_es(base)
        api._window.create_file_dialog.return_value = [str(exe)]
        connect.click()
        picker.click()
        page.get_by_text(str(exe), exact=True).wait_for()
        save.click()
        page.wait_for_function("()=>window.themeHost.core.state.data.everythingConnected")
        done(5)
        assert api.page({"kind":"文件", "text":"快照示例"},0)["count"]==1
        exe.with_name("offline").touch()
        refresh.click()
        page.get_by_text("历史快照", exact=False).first.wait_for()
        done(6)
        assert grid.locator(".home-files").is_visible() and grid.locator(".disk").is_visible()
        grid.locator("[data-search]").fill("快照示例")
        page.locator("[data-items] [data-item]").filter(has_text="快照示例").first.wait_for()
        assert page.evaluate("redNotices")==[] and not errors, errors
        page.locator("[data-organizer-entry]").click()
        overview.click()
        exe.with_name("offline").unlink()
        exe.with_name("export-error").touch()
        connect.click()
        save.click()
        toast = page.locator("#notice.error")
        toast.wait_for()
        failure = api.job()
        assert failure["status"]=="error" and failure["id"]==7
        assert page.evaluate("redNotices")==[failure["message"]]
        assert toast.inner_text()==failure["message"] and error.is_hidden()
        assert failure["message"] not in grid.inner_text()
        assert toast.bounding_box()["y"] >= grid.evaluate("g=>g.getBoundingClientRect().bottom")
        assert api.page({"kind":"文件", "text":"快照示例"},0)["count"]==1
        assert not errors, errors
        print("PASS cold organizer, 134 apps, repeat updates, both actions, inline error, cached search, export recovery, four viewports")
        print("Refresh receipts:", json.dumps(list(zip(receipts, finished)), ensure_ascii=False), flush=True)
        print("Explicit connection failure:", json.dumps(failure, ensure_ascii=False), flush=True)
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

    with tempfile.TemporaryDirectory(prefix="IndexDesk-overview-", dir=Path.home()/"Documents") as temp:
        with patch("subprocess.Popen", HiddenProcess):
            audit(Path(temp), output)
