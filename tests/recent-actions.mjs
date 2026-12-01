import assert from "node:assert/strict";

export async function audit({run,until,send}) {
  const home="[data-recent-list] .changed-file", list=".changed-days .changed-file";
  const visible=(s,shadow=true)=>until((s,a)=>(a?document.querySelector("#alternate-theme").shadowRoot:document)
    .querySelector(s)?.getClientRects().length,s,shadow);
  async function hit(s,{shadow=true,label="",button="left"}={}) {
    await visible(s,shadow);
    const point=await run((s,a,t)=>{
      const root=a?document.querySelector("#alternate-theme").shadowRoot:document;
      const el=[...root.querySelectorAll(s)].find(b=>b.getClientRects().length && b.textContent.includes(t));
      if(!el)throw Error("Missing action "+t);
      el.scrollIntoView({block:"nearest"});const r=el.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
      if(!el.contains(root.elementFromPoint(x,y)))throw Error("Action covered: "+s);
      return {x,y};
    },s,shadow,label);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...point,button,clickCount:1});
  }
  async function key(key,code,vk,modifiers=0){
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key,code,windowsVirtualKeyCode:vk,modifiers});
  }
  const focusKey=()=>run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.item);
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  await visible(home);
  await run(()=>{
    window.recentCalls=[];
    const api=window.pywebview.api;
    for(const action of ["copy_path","locate","open_item"])api[action]=async id=>{window.recentCalls.push([action,id]);};
  });
  const homeKey=await run(s=>{
    const b=document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(s)[1];b.focus();return b.dataset.item;
  },home);
  assert.equal(await focusKey(),homeKey,"Home recent row must have keyboard focus");
  await key("c","KeyC",67,2);await key("Enter","Enter",13,2);
  assert.deepEqual(await run(()=>window.recentCalls),[["copy_path",homeKey],["locate",homeKey]],"Home keyboard must target the focused recent file");
  const chosen=home+'[data-item="'+homeKey.replaceAll("\\","\\\\")+'"]';
  await key("ArrowDown","ArrowDown",40);
  assert.notEqual(await focusKey(),homeKey);
  await key("ArrowUp","ArrowUp",38);
  assert.equal(await focusKey(),homeKey);
  await hit(chosen);
  assert.deepEqual(await run(()=>window.recentCalls.slice(2)),[["open_item",homeKey]],"One home click should open exactly the chosen file");
  await hit(chosen,{button:"right"});
  await hit(".b31-menu button",{shadow:true,label:"归入项目"});
  await visible("#shared-dialog[open] #assign-file-path",false);
  await run(async()=>{
    const api=window.pywebview.api,old=api.dashboard;
    let done;
    const delivered=new Promise(ok=>{done=ok;});
    api.dashboard=async(...args)=>{const data=await old(...args);done();return data;};
    try{window.themeHost.event("summary");await delivered;await new Promise(ok=>requestAnimationFrame(()=>requestAnimationFrame(ok)));}
    finally{api.dashboard=old;}
  });
  await key("Escape","Escape",27);
  await until(()=>!document.querySelector("#shared-dialog").open);
  assert.equal(await focusKey(),homeKey,"Refresh during details must preserve the exact home row");
  await hit("[data-recent]");await visible(list);
  await hit(list);
  assert.equal(await run(()=>window.recentCalls.filter(([a])=>a==="open_item").length),1,"A day-list click should select the file for actions");
  const one=await focusKey();
  await key("ArrowDown","ArrowDown",40);
  const two=await focusKey();
  assert.ok(two && one!==two);
  await key("c","KeyC",67,2);await key("Enter","Enter",13,2);await key("Enter","Enter",13);
  assert.deepEqual(await run(()=>window.recentCalls.slice(-3)),[["copy_path",two],["locate",two],["open_item",two]],"Day list actions must target the new keyboard selection");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".changed-days .changed-file").length>=55);
  const target=await run(s=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    const b=r.querySelectorAll(s)[50];b.scrollIntoView({block:"center"});b.focus({preventScroll:true});
    return {key:b.dataset.item,scroll:r.querySelector("[data-disk-items]").scrollTop};
  },list);
  assert.ok(target.scroll>0);
  await key("F10","F10",121,8);
  await hit(".b31-menu button",{shadow:true,label:"查看占用与用途"});
  await visible("#shared-dialog[open] .cleanup-fields",false);
  await key("Escape","Escape",27);
  await until(()=>!document.querySelector("#shared-dialog").open);
  assert.equal(await focusKey(),target.key);
  assert.ok(Math.abs(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-disk-items]").scrollTop)-target.scroll)<=3);
  await hit('[data-selection] [data-result-action="project"]');
  await visible("#shared-dialog[open] #assign-file-path",false);
  await key("Escape","Escape",27);
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.resultAction==="project");
  await key("Escape","Escape",27);
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.hasAttribute("data-recent"));
  console.log("PASS home and date files: exact copy, locate and open targets, home refresh during assignment, 51st file detail and scroll, action toolbar and Escape to home");
}
