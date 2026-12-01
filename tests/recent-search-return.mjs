import assert from "node:assert/strict";

export async function audit({run,until,send}) {
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  const key=async (key,code,vk,modifiers=0)=>{
    for(const type of ["rawKeyDown","keyUp"])
      await send("Input.dispatchKeyEvent",{type,key,code,windowsVirtualKeyCode:vk,modifiers});
  };
  async function hit(selector){
    const point=await run(s=>{
      const root=document.querySelector("#alternate-theme").shadowRoot,el=root.querySelector(s);
      el.scrollIntoView({block:"center"});
      const r=el.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2;
      if(!el.contains(root.elementFromPoint(x,y)))throw Error("Covered: "+s);
      return {x,y};
    },selector);
    for(const type of ["mousePressed","mouseReleased"])
      await send("Input.dispatchMouseEvent",{type,button:"left",clickCount:1,...point});
  }
  const dates=await run(()=>{
    const c=window.themeHost.core,today=c.localDay(),older=c.localDay(c.moveDay(new Date(),-2));
    const api=window.pywebview.api,original=api.daily_entries;
    api.daily_entries=async(...args)=>{
      const rows=await original(...args);
      if(args[1]===today && args[2]===0){
        api.daily_entries=original;
        await new Promise(resolve=>{window.releaseDateBatch=resolve;});
      }
      return rows;
    };
    return {today,older};
  });
  await hit("[data-recent]");
  await until(()=>Boolean(window.releaseDateBatch));
  const day='[data-changed-day="'+dates.older+'"]';
  await until(s=>{
    const section=document.querySelector("#alternate-theme").shadowRoot.querySelector(s);
    if(!section)return false;
    if(section.querySelectorAll(".changed-file").length>=120)return true;
    section.querySelector(".changed-marker")?.scrollIntoView({block:"center"});
    return false;
  },day);
  const row=day+" .changed-file:nth-of-type(75)";
  await hit(row);
  const state=()=>run(s=>{
    const root=document.querySelector("#alternate-theme").shadowRoot, el=root.querySelector(s);
    return {id:el.dataset.item,focus:root.activeElement?.dataset.item,selected:el.getAttribute("aria-pressed"),
      next:el.nextElementSibling.dataset.item,offset:el.getBoundingClientRect().top-root.querySelector("[data-disk-items]").getBoundingClientRect().top};
  },row);
  const before=await state();
  assert.equal(before.id,before.focus);
  assert.equal(before.selected,"true");
  async function search(){
    await key("f","KeyF",70,2);
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.hasAttribute("data-search"));
    await send("Input.insertText",{text:"最新交付"});
    await until(()=>{
      const root=document.querySelector("#alternate-theme").shadowRoot,items=root.querySelector("[data-items]");
      return !root.querySelector("[data-browser]").hidden && !items.hidden &&
        [...items.querySelectorAll("[data-item]")].some(el=>el.textContent.includes("最新交付"));
    });
  }
  await search();
  await run(()=>{window.releaseDateBatch();});
  await key("Escape","Escape",27);
  await until(s=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s)?.getClientRects().length,row);
  const back=await state();
  await key("ArrowDown","ArrowDown",40);
  const next=await state();
  assert.deepEqual({selected:back.selected,keptPosition:Math.abs(back.offset-before.offset)<=3,original:back.focus,following:next.focus},
    {selected:"true",keptPosition:true,original:before.id,following:before.next},
    "Esc after a delayed newer date batch must resume at the same older file and viewport, then continue to its neighbor ("+before.offset+" -> "+back.offset+")");
  await key("ArrowUp","ArrowUp",38);
  await search();
  await key("a","KeyA",65,2);
  await key("Backspace","Backspace",8);
  await until(s=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s)?.getClientRects().length,row);
  const cleared=await state();
  assert.equal(cleared.selected,"true");
  assert.ok(Math.abs(cleared.offset-before.offset)<=3);
  assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.hasAttribute("data-search")));
  await key("ArrowDown","ArrowDown",40);
  assert.equal((await state()).focus,before.id,"Clearing a query must return to the previously selected older file");
  await search();
  await hit("[data-browser] [data-history-back]");
  await until(s=>document.querySelector("#alternate-theme").shadowRoot.activeElement===document.querySelector("#alternate-theme").shadowRoot.querySelector(s),row);
  await key("Escape","Escape",27);
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.hasAttribute("data-recent"));
  const emptyDay=await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-week] [data-day]")]
    .find(el=>Number(el.querySelector("b").textContent)===0).dataset.day);
  await hit('[data-day="'+emptyDay+'"]');
  await until(day=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-changed-day="'+day+'"]')?.textContent.includes("当天没有修改的文件"),emptyDay);
  await key("f","KeyF",70,2);
  await key("ArrowDown","ArrowDown",40);
  assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.hasAttribute("data-search")),
    "An empty selected day must not direct the keyboard to another date");
  console.log("PASS earlier date, 75th file: delayed batch, Escape, clear and back button, exact focus, viewport and neighbors; empty day keeps the keyboard in search");
}
