import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {existsSync,readFileSync} from "node:fs";
import {join} from "node:path";
import {fileURLToPath} from "node:url";

export async function audit({run,until,send,wait}){
  const root=process.env.INDEXDESK_APP_TEST_AREA;
  const py=process.env.INDEXDESK_TEST_PYTHON;
  const fixture=fileURLToPath(new URL("./application-changes-fixture.py",import.meta.url));
  const act=name=>execFileSync(py,["-I","-B",fixture,name],{windowsHide:true});
  const show=()=>execFileSync(py,["-I","-B",process.env.INDEXDESK_TOGGLE_PROBE,"show"],{windowsHide:true});
  const links=["A","B"].map(k=>join(root,"Profiles",k,"QiyunDesk Profile.lnk"));
  const old=join(root,"QiyunDeskStudio","QiyunDeskStudio.exe"),moved=join(root,"v2","QiyunDeskStudio","QiyunDeskStudio.exe");
  const receipt=join(root,"payload","receipt.txt");
  async function press(selector){
    const point=await run(sel=>{
      const shadow=document.querySelector("#alternate-theme").shadowRoot;
      const el=shadow.querySelector(sel);el.scrollIntoView({block:"nearest"});
      const box=el.getBoundingClientRect(),x=box.x+box.width/2,y=box.y+box.height/2;
      if(!el.contains(shadow.elementFromPoint(x,y)))throw Error("Private test target obscured");
      return {x,y};
    },selector);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount:1});
  }
  async function search(){
    await press("[data-search]");
    await send("Input.insertText",{text:"QiyunDesk"});
    await until(()=>window.themeHost.core.state.filters.text==="QiyunDesk");
  }
  async function visiblePaths(expected,timeout=75000){
    let actual=[];
    for(const end=Date.now()+timeout;Date.now()<end;){
      actual=await run(()=>{
        const h=window.themeHost,s=h.core.state,r=document.querySelector("#alternate-theme").shadowRoot;
        if(s.filters.text!=="QiyunDesk" || s.querySignature!==JSON.stringify(h.core.currentFilter()))return null;
        return s.items.filter(i=>i.kind==="应用" && r.querySelector('[data-items] [data-item="'+CSS.escape(i.key)+'"]')).map(i=>i.path).sort();
      });
      if(actual && JSON.stringify(actual)===JSON.stringify([...expected].sort()))return;
      await wait(160);
    }
    assert.deepEqual(actual,[...expected].sort());
  }
  async function launch(path,arg){
    const key=await run(p=>window.themeHost.core.state.items.find(i=>i.path===p)?.key,path);
    assert.ok(key && path.startsWith(root+"\\"));
    const selector=await run(k=>'[data-items] [data-item="'+CSS.escape(k)+'"]',key);
    await press(selector);
    for(let i=0;i<80;i++){
      if(existsSync(receipt) && readFileSync(receipt,"utf8").trim().split(/\r?\n/).includes(arg))return;
      await wait(60);
    }
    throw Error("No launch receipt for "+arg);
  }
  await search();await visiblePaths([],9000);
  await until(()=>window.themeHost.core.state.items.length>=60);
  await run(()=>{const box=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items]");box.scrollTop=box.scrollHeight;});
  await until(()=>window.themeHost.core.state.items.length>=120);
  const selected=await run(()=>window.themeHost.core.state.items[78].key);
  const card=await run(k=>'[data-items] [data-item="'+CSS.escape(k)+'"]',selected);
  await press(card);
  await until(k=>window.themeHost.core.state.selected?.key===k,selected);
  const anchor=()=>run(()=>{
    const root=document.querySelector("#alternate-theme").shadowRoot,box=root.querySelector("[data-items]");
    const top=box.getBoundingClientRect().top;
    const item=Array.from(box.querySelectorAll("[data-item]")).find(i=>i.getBoundingClientRect().bottom>top);
    return {key:item.dataset.item,y:Math.round(item.getBoundingClientRect().top-top),screenY:Math.round(item.getBoundingClientRect().top),boxY:Math.round(top),focus:root.activeElement?.closest("[data-item]")?.dataset.item};
  });
  const before=await anchor();
  act("install");
  await visiblePaths([...links,old]);
  const after=await anchor();
  // Inserting three applications may change which column a file takes in the same row.
  const screenY=await run(key=>{
    const box=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items]");
    return Math.round(box.querySelector('[data-item="'+CSS.escape(key)+'"]').getBoundingClientRect().top);
  },before.key);
  console.log("Scroll anchor",JSON.stringify({before,after,screenY}));
  assert.ok(Math.abs(screenY-before.screenY)<=2,JSON.stringify({before,after,screenY}));
  assert.equal(after.focus,before.focus);assert.equal(await run(()=>window.themeHost.core.state.selected?.key),selected);
  const pinned=await run(path=>{
    const host=window.themeHost,r=document.querySelector("#alternate-theme").shadowRoot;
    const key=host.core.state.items.find(i=>i.path===path).key;
    r.querySelector('[data-items] [data-item="'+CSS.escape(key)+'"] [data-pin]').click();return key;
  },links[0]);
  await until(key=>window.themeHost.core.prefs().pinned.includes(key),pinned);
  await launch(links[0],"--blue");await launch(links[1],"--green");
  console.log("New portable app and two same-name physical shortcuts appeared without refocusing. Both delivered distinct arguments.");
  await run(()=>window.pywebview.api.window_action("minimize"));
  act("update");
  // Observe the persisted catalog without waking the window or calling its update API.
  const db=join(process.env.INDEXDESK_TEST_PROFILE,"library.sqlite3");
  const reader='import sqlite3,sys,pathlib,json; c=sqlite3.connect(pathlib.Path(sys.argv[1]).as_uri()+"?mode=ro",uri=True); print(json.dumps([x[0] for x in c.execute("select path from entries where name=?",(sys.argv[2],))]))';
  let seen=[];
  for(const end=Date.now()+90000;Date.now()<end;){
    seen=JSON.parse(execFileSync(py,["-I","-B","-c",reader,db,"QiyunDeskStudio"],{encoding:"utf8",windowsHide:true}));
    if(seen.length===1 && seen[0]===moved)break;
    await wait(750);
  }
  assert.deepEqual(seen,[moved],"minimized window refreshed the moved portable program");
  show();await until(()=>window.themeHost.summoned && !document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-search]").value);
  await search();await visiblePaths([...links,moved]);
  await launch(links[1],"--green-v2");
  act("offline");show();
  await until(()=>window.themeHost.summoned && !document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-search]").value);
  await search();await visiblePaths([moved]);
  show();await until(()=>window.themeHost.summoned && !document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-search]").value);
  await until(k=>!document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-launch-entry="'+CSS.escape(k)+'"]'),pinned);
  act("online");
  for(const end=Date.now()+75000;Date.now()<end;){
    if(await run(k=>!!document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-launch-entry="'+CSS.escape(k)+'"]'),pinned))break;
    await wait(200);
  }
  await until(k=>!!document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-launch-entry="'+CSS.escape(k)+'"] [data-pinned]'),pinned);
  await search();
  await visiblePaths([...links,moved]);
  act("uninstall");
  await visiblePaths([]);
  console.log("Background move, updated shortcut arguments, missing and restored targets, final removal verified against actual results.");
}
