import assert from "node:assert/strict";
import {join} from "node:path";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {accessibilityNode} from "./accessibility.mjs";

export async function audit({run,until,click,type,send}){
  const name="未命名-004.png",path=join(process.env.INDEXDESK_MANUAL_MEDIA,"原片",name);
  const key=async (key,code,vk,modifiers=0)=>{
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key,code,windowsVirtualKeyCode:vk,modifiers});
  };
  async function mouse(selector,button="left",count=1,modifiers=0){
    const point=await run(selector=>{
      const el=document.querySelector("#alternate-theme").shadowRoot.querySelector(selector);
      el.scrollIntoView({block:"nearest"});const b=el.getBoundingClientRect();
      return {x:b.left+b.width*.25,y:b.top+b.height*.35};
    },selector);
    for(let i=1;i<=count;i++)for(const type of ["mousePressed","mouseReleased"])
      await send("Input.dispatchMouseEvent",{...point,type,button,modifiers,clickCount:i});
  }
  await until(()=>window.themeHost?.core.state.data?.ready);
  await run(()=>{
    const api=window.pywebview.api;window.calls=[];
    for(const action of ["open_item","locate","copy_path"])api[action]=async k=>{window.calls.push([action,k]);};
    api.disk_file_action=async (a,p,access)=>{window.calls.push([a,p,access]);};
  });
  const menus=()=>run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".b31-menu button:enabled")].map(b=>b.querySelector("span").textContent));
  for(const scope of ["library","disk","content"]){
    await click('.tabs [data-tab="首页"]');
    if(scope!=="library")await click('.bento-scope [data-scope="'+scope+'"]');
    await type("[data-search]",scope==="content"?"交付验收图像":scope==="disk"?path:name);
    const selector=(scope==="library"?"[data-items]":"[data-disk-items]")+" [data-item]";
    try{await until((sel,name)=>document.querySelector("#alternate-theme").shadowRoot.querySelector(sel)?.title.includes(name),selector,name);}
    catch(error){const state=await run(()=>{const r=document.querySelector("#alternate-theme").shadowRoot;return [r.querySelector("[data-search]").value,r.querySelector(".bento-scope [aria-pressed=true]")?.textContent,r.querySelector("[data-disk-status]").textContent,r.querySelector("[data-disk-items]").innerText.slice(0,200)];});throw Error(scope+" "+JSON.stringify(state),{cause:error});}
    await until(sel=>document.querySelector("#alternate-theme").shadowRoot.querySelector(sel+" .gallery-art")?.naturalWidth>0,selector);
    await run(()=>{window.calls=[];});
    await mouse(selector);
    assert.deepEqual(await run(()=>window.calls),[]);
    await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-selection]").hidden);
    const accessible=await accessibilityNode(send,selector,true);
    assert.equal(accessible.name,name+"，图片");
    assert.equal(accessible.pressed,"true");
    assert.ok(accessible.description.includes(path));
    if(scope==="content")assert.ok(accessible.description.includes("交付验收图像"));
    await key(" ","Space",32);
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".b31-drawer:not([hidden]) h2")?.textContent==="未命名-004.png");
    await key("Escape","Escape",27);
    await click('[data-mode="compact"]');
    await until(async()=> (await window.pywebview.api.preferences()).bento_layout==="compact");
    await click('[data-mode="grid"]');await mouse(selector);
    await mouse(selector,"left",2);await key("Enter","Enter",13);
    await key("Enter","Enter",13,2);await key("c","KeyC",67,2);
    await until(()=>window.calls.length>=4);
    const calls=await run(()=>window.calls);
    assert.deepEqual(calls.map(r=>r[0]),scope==="disk"?["open","open","locate","copy"]:["open_item","open_item","locate","copy_path"]);
    if(scope==="disk"){assert.ok(calls.every(r=>r[1]===path && r[2]?.length===64));}
    else assert.ok(calls.every(r=>r[1].toLowerCase()==="file:"+path.toLowerCase()));
    await mouse(selector,"right");await until(()=>!!document.querySelector("#alternate-theme").shadowRoot.querySelector(".b31-menu"));
    const options=await menus();
    assert.deepEqual(options.filter(label=>label!=="看画面"),["打开","定位","复制路径","回收站","快速预览与详情","重命名文件","固定到启动台","归入项目","查看占用与用途","只读系统菜单"]);
    await key("Escape","Escape",27);
    assert.equal(await run(sel=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.matches(sel),selector),true);
    if(scope!=="content"&&process.env.INDEXDESK_TEST_HWND){
      await mouse(selector,"right",1,8);
      execFileSync(process.env.INDEXDESK_TEST_PYTHON||join(process.env.LOCALAPPDATA,"Programs","IndexDesk Dev",".venv","Scripts","python.exe"),
        ["-I","-B",fileURLToPath(new URL("./shell-menu-dismiss.py",import.meta.url)),process.env.INDEXDESK_TEST_HWND],{windowsHide:true,timeout:10000});
      console.log("PASS Shift+right click opens the controlled native menu for "+scope+" on the private desktop");
    }
    await key("F10","F10",121,8);await until(()=>!!document.querySelector("#alternate-theme").shadowRoot.querySelector(".b31-menu"));
    assert.deepEqual(await menus(),options);
    await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".b31-menu button")].find(b=>b.textContent==="固定到启动台").click());
    await until(async scope=>{const p=await window.pywebview.api.preferences();return scope==="disk"?p.launch_links.some(x=>x.kind==="path"):p.pinned.length>0;},scope);
    await until((sel,label)=>document.querySelector("#alternate-theme").shadowRoot.querySelector(sel+" [data-pin]")?.getAttribute("aria-label")===label,selector,"取消固定 "+name);
    await mouse(selector,"right");await until(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".b31-menu button")].some(b=>b.textContent==="取消固定"));
    await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".b31-menu button")].find(b=>b.textContent==="取消固定").click());
    await until(async()=>{const p=await window.pywebview.api.preferences();return !p.pinned.length && !p.launch_links.length;});
    await mouse(selector,"right");
    await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".b31-menu button")].find(b=>b.textContent==="查看占用与用途").click());
    await until(()=>document.querySelector("[data-cleanup-panel]")?.textContent.includes("未命名-004.png"));
    await key("Escape","Escape",27);await until(()=>!document.querySelector("dialog[open]"));
    if(scope==="content"){
      await mouse(selector,"right");
      await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".b31-menu button")].find(b=>b.textContent==="看画面").click());
      await until(()=>document.querySelector('#shared-dialog img[alt="匹配到文字的画面"]')?.naturalWidth>0);
      await key("Escape","Escape",27);
    }
    console.log("PASS "+scope+" pointer, double click, Enter, Ctrl+Enter, Ctrl+C, mouse and keyboard menus, real pin/unpin and file details");
  }
  await click('.tabs [data-tab="首页"]');await click('.bento-scope [data-scope="disk"]');
  const rawCard="[data-disk-items] .disk-result",loose=process.env.INDEXDESK_RAW_IMAGE;
  await type("[data-search]",loose);
  await until(p=>{const c=document.querySelector("#alternate-theme").shadowRoot.querySelector(".disk-result");
    return c?.dataset.item===p && c.querySelector(".gallery-art")?.naturalWidth>0;},loose);
  await mouse(rawCard);await key("c","KeyC",67,2);
  const access=await run(p=>window.calls.findLast(r=>r[0]==="copy" && r[1]===p)[2],loose);
  assert.ok(await run(async (path,access)=>{
    const api=window.pywebview.api;
    const index=await api.page({text:path},0);
    const denied=await api.previews([{path,access:"invalid"}]);
    const allowed=await api.previews([{path,access}]);
    return !index.count && !denied["disk:"+path] && allowed["disk:"+path]?.cover;
  },loose,access));
  const unknown=join(process.env.INDEXDESK_MANUAL_MEDIA,"其他目录","018.indexdesk-material");
  await run(()=>{window.calls=[];});
  await type("[data-search]",unknown);await key("Enter","Enter",13);
  await until(p=>window.calls.some(r=>r[0]==="locate" && r[1]===p),unknown);
  await mouse(rawCard,"right");
  assert.deepEqual(await menus(),["定位","复制路径","回收站","快速预览与详情","重命名文件","固定到启动台","归入项目","查看占用与用途","只读系统菜单"]);
  await key("Escape","Escape",27);
  await type("[data-search]",path);
  await key("Enter","Enter",13);
  await until(p=>window.calls.some(r=>r[0]==="open" && r[1]===p),path);
  await mouse(rawCard,"right");
  await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".b31-menu button")].find(b=>b.textContent==="固定到启动台").click());
  await until(async()=> (await window.pywebview.api.preferences()).launch_links.length===1);
  await click('.bento-scope [data-scope="library"]');await type("[data-search]",name);
  const indexedCard="[data-items] [data-item]";
  await until(sel=>document.querySelector("#alternate-theme").shadowRoot.querySelector(sel+" [data-pinned]"),indexedCard);
  await mouse(indexedCard,"right");
  await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".b31-menu button")].find(b=>b.textContent==="取消固定").click());
  await until(async()=>{const p=await window.pywebview.api.preferences();return !p.launch_links.length && !p.pinned.length;});
  await run(p=>window.pywebview.api.project_create_and_attach("样片汇总","","file:"+p.toLowerCase()),path);
  await click('.bento-scope [data-scope="content"]');await type("[data-search]","交付验收图像");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".asset-project")?.textContent.includes("样片汇总"));
  await mouse(rawCard);await run(()=>{const b=document.querySelector("#alternate-theme").shadowRoot.querySelector(".asset-project");b.focus();b.click();});
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-member-info strong")?.textContent==="未命名-004.png");
  await key("Escape","Escape",27);
  await until(()=>{const r=document.querySelector("#alternate-theme").shadowRoot;return r.querySelector("[data-search]").value==="交付验收图像" &&
    r.activeElement?.matches(".asset-project") && r.querySelector(".disk-result.on .theme-meta")?.textContent==="未命名-004.png";});
  console.log("PASS unindexed artwork with validated access, early Enter, linked pins across sources and frame-to-project return with original query, focus and selection");

  await click('.tabs [data-tab="首页"]');await click('.tabs [data-tab="应用"]');
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-items] [data-item]").length>=2);
  const keys=await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-items] [data-item]")].slice(0,2).map(n=>[n.dataset.item,n.querySelector(".theme-meta").textContent]));
  await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items] [data-item]").focus());
  await key(" ","Space",32);
  await until(name=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".b31-drawer h2")?.textContent===name,keys[0][1]);
  await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-items] [data-item]")[1].focus());
  await until(name=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".b31-drawer h2")?.textContent===name,keys[1][1]);
  await key("Escape","Escape",27);
  await mouse("[data-items] [data-item]","right");
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".menu-icons button").length),4);
  await click('.b31-menu [data-command="hide"]');
  await until(async k=>(await window.pywebview.api.preferences()).hidden_apps?.includes(k),keys[0][0]);
  await until(k=>![...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-items] [data-item]")].some(n=>n.dataset.item===k),keys[0][0]);
  await click("[data-restore-apps]");await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".restore-line button"));await click(".restore-line button");
  await until(async k=>!(await window.pywebview.api.preferences()).hidden_apps.includes(k),keys[0][0]);
  await click(".b31-prompt>button");
  await click('.tabs [data-tab="项目"]');
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-card"));
  const project=await run(()=>{const n=document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-card");return n.dataset.projectId;});
  await mouse(".project-card","right");await click('.b31-menu [data-command="rename"]');
  await type(".b31-prompt input","便当盒验收项目");await click(".b31-prompt .primary");
  await until(async key=>(await window.pywebview.api.list_projects()).some(p=>p.id===key&&p.title==="便当盒验收项目"),project);
  const projSelector=await run(k=>'.project-card[data-project-id="'+CSS.escape(k)+'"]',project);
  await mouse(projSelector,"right");await click('.b31-menu [data-command="archive"]');await click(".b31-prompt .primary");
  await until(async key=>(await window.pywebview.api.bento_archived_projects()).some(p=>p.id===key),project);
  await click("[data-archived]");await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".restore-line button"));await click(".restore-line button");
  await until(async key=>(await window.pywebview.api.list_projects()).some(p=>p.id===key),project);
  console.log("PASS inspector follows selection, four-action app menu, hide/restore, project metadata rename/archive/restore with isolated real databases");
}
