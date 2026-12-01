import assert from "node:assert/strict";
import {join} from "node:path";

export async function audit({theme,run,until,send}){
  await theme("spotlight");
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  const root=process.env.INDEXDESK_MANUAL_MEDIA,projectName="秋季素材集";
  const photo=join(root,"原片","未命名-004.png"),video=join(root,"其他目录","017.mp4"),loose=join(root,"其他目录","018.indexdesk-material");
  async function press(key,code,vk,modifiers=0){
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key,code,windowsVirtualKeyCode:vk,modifiers});
  }
  async function point(selector,{shadow=true,button="left",label=""}={}){
    const xy=await until((s,shadow,label)=>{
      const r=shadow?document.querySelector("#alternate-theme").shadowRoot:document;
      const el=[...r.querySelectorAll(s)].find(b=>!b.disabled && b.getClientRects().length && (!label||b.textContent===label));
      if(!el)return false;
      el.scrollIntoView({block:"nearest"});const b=el.getBoundingClientRect(),x=b.x+b.width/2,y=b.y+b.height/2;
      if(!el.contains(r.elementFromPoint(x,y)))return false;
      return {x,y};
    },selector,shadow,label);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,button,clickCount:1,...xy});
  }
  async function search(q){
    await point("[data-search]");await press("a","KeyA",65,2);await send("Input.insertText",{text:q});
    await until(text=>{
      const c=window.themeHost.core;
      return c.state.filters.text===text && c.state.querySignature===JSON.stringify(c.currentFilter());
    },q);
  }
  async function picker(path){
    await until(p=>document.querySelector("#shared-dialog").open && document.querySelector("#assign-file-path")?.textContent===p,path);
  }
  async function existing(path){
    await picker(path);
    await point(".project-picker-choice",{shadow:false});
    await until(()=>!document.querySelector("#shared-dialog").open);
  }
  const tile="[data-results] .launch-tile";
  await search("未命名-004.png");
  await point("[data-results] .tile-more");
  await point("[data-assign-file]");
  await picker(photo);
  await point("[data-new-project]",{shadow:false});
  await send("Input.insertText",{text:projectName});
  await point("[data-save-new]",{shadow:false});
  await until(()=>!document.querySelector("#shared-dialog").open);
  assert.ok(await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    return r.querySelector(".tile-dialog").open && r.activeElement?.hasAttribute("data-assign-file");
  }));
  await press("Escape","Escape",27);
  await search("017.mp4");
  await point(tile,{button:"right"});
  await point("#context-menu button",{shadow:false,label:"归入项目"});
  await existing(video);
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.textContent),"017.mp4");
  await search(loose);
  await point("[data-disk-path]",{button:"right"});
  await point("#context-menu button",{shadow:false,label:"归入项目"});
  await existing(loose);
  await until(p=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.diskPath===p,loose);
  await search("未命名-004.png");
  const projectId=await until(async name=>(await window.pywebview.api.list_projects()).find(p=>p.title===name)?.id,projectName);
  const attached=await run(async id=>(await window.pywebview.api.project_details(id)).map(row=>row.path),projectId);
  for(const path of [photo,video,loose])assert.ok(attached.includes(path),"Missing membership "+path);
  await until(name=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".discovery-grid button")]
    .some(b=>b.title.split("\n")[0]===name),projectName);
  await run(name=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".discovery-grid button")]
    .find(b=>b.title.split("\n")[0]===name).click(),projectName);
  await until(name=>document.querySelector("#projects-dialog").open && document.querySelector("#projects-details h3").textContent===name,projectName);
  assert.ok(await run(()=>document.querySelectorAll("#projects-title").length===1 &&
    document.getElementById(document.querySelector("#projects-dialog").getAttribute("aria-labelledby")).textContent==="项目"));
  console.log("PASS Spotlight: create project from image details, assign indexed video and unindexed file from menus, confirm three backend memberships and open the matched project");
}
