import assert from "node:assert/strict";
import {join} from "node:path";

export async function audit({theme,run,until,send}){
  const style=process.env.INDEXDESK_ORDERED_THEME || "timeline";
  await theme(style);
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  async function click(selector,button="left",label=""){
    const point=await until((sel,text)=>{
      const scopes=[document.querySelector("#alternate-theme").shadowRoot,document];
      for(const scope of scopes){
        const el=[...scope.querySelectorAll(sel)].find(n=>n.getClientRects().length && (!text||n.textContent===text));
        if(!el)continue;
        el.scrollIntoView({block:"nearest"});
        const b=el.getBoundingClientRect(),x=b.x+b.width/2,y=b.y+b.height/2;
        if(el.contains(scope.elementFromPoint(x,y)))return {x,y};
      }
      return false;
    },selector,label);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...point,button,clickCount:1});
  }
  const [field,tile,title]={
    timeline:["[data-search]",".river [data-item]","b"],atlas:["[data-search]",".map [data-item]",".h"],
    terminal:["[data-search]",".files [data-item]",".n"],classic:["#search","#results-grid [data-key]",".card-title"]
  }[style];
  if(style==="terminal")await click("[data-mode=search]");
  async function search(name){
    await click(field);
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"a",code:"KeyA",windowsVirtualKeyCode:65,modifiers:2});
    await send("Input.insertText",{text:name});
    await until((text,style,sel)=>{
      const r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot;
      return r.querySelector(sel)?.textContent===text;
    },name,style,tile+" "+title);
  }
  const root=process.env.INDEXDESK_MANUAL_MEDIA,name="河流素材";
  const photo=join(root,"原片","未命名-004.png"),video=join(root,"其他目录","017.mp4");
  await search("未命名-004.png");
  if(style==="classic"){
    await click(tile,"right");await click("#context-menu button","left","归入项目");
  }else{await click(tile);await click("[data-assign-file]");}
  assert.equal(await run(()=>document.querySelector("#assign-file-path").textContent),photo);
  await click("[data-new-project]");await send("Input.insertText",{text:name});await click("[data-save-new]");
  await until((style,tile)=>{
    const r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot;
    return !document.querySelector("#shared-dialog").open && r.activeElement?.matches(style==="classic"?tile:"[data-assign-file]");
  },style,tile);
  await search("017.mp4");await click(tile,"right");
  await click("#context-menu button","left","归入项目");
  assert.equal(await run(()=>document.querySelector("#assign-file-path").textContent),video);
  await click(".project-picker-choice");
  await until((style,title)=>{
    const r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot;
    return !document.querySelector("#shared-dialog").open && r.activeElement?.querySelector(title)?.textContent==="017.mp4";
  },style,title);
  const members=await run(async name=>{
    const api=window.pywebview.api,p=(await api.list_projects()).find(i=>i.title===name);
    return (await api.project_details(p.id)).map(i=>i.path);
  },name);
  assert.deepEqual(members.sort(),[photo,video].sort());
  if(style==="timeline" || style==="atlas"){
    await click("[data-owners]");
    await until(()=>document.querySelector("#projects-dialog").open &&
      document.querySelector("#projects-dialog").textContent.includes("河流素材"));
  }
  console.log("PASS "+style+" assigned both original media, verified memberships and restored focus to each opener");
}
