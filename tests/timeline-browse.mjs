import assert from "node:assert/strict";

export async function audit({theme,run,until,send,wait}){
  await theme("timeline");
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  async function key(key,code,vk,modifiers=0){
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key,code,windowsVirtualKeyCode:vk,modifiers});
  }
  await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-search]").focus());
  await send("Input.insertText",{text:"txt"});
  await until(()=>{
    const c=window.themeHost.core,r=document.querySelector("#alternate-theme").shadowRoot;
    return c.state.result.count>240 && c.state.querySignature===JSON.stringify(c.currentFilter()) && !!r.querySelector(".river [data-item]");
  });
  const expected=await run(async()=>{
    const c=window.themeHost.core,f=c.currentFilter(),{days}=await c.api().chronology(f),keys=[];
    for(const day of days)for(let i=0;i<day.count;i+=60){
      keys.push(...(await c.api().daily_entries(f,day.day,i,60,false)).map(item=>item.key));
    }
    return keys;
  });
  assert.ok(expected.length>240);
  const point=await run(()=>{
    const rect=document.querySelector("#alternate-theme").shadowRoot.querySelector(".river").getBoundingClientRect();
    return {x:rect.left+rect.width/3,y:rect.top+rect.height/2};
  });
  for(let i=0;i<160;i++){
    const loaded=await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".river [data-item]").length);
    if(loaded===expected.length)break;
    await send("Input.dispatchMouseEvent",{type:"mouseWheel",...point,deltaX:0,deltaY:450});
    await wait(65);
  }
  const actual=await run(()=>Array.from(document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".river [data-item]"),n=>n.dataset.item));
  assert.deepEqual(actual,expected,"All matching rows appear exactly once, grouped in database date order");
  const pos=182,scroll=await run(index=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,el=r.querySelectorAll(".river [data-item]")[index];
    el.scrollIntoView({block:"center"});el.focus({preventScroll:true});return r.querySelector(".river").scrollTop;
  },pos);
  await key("F10","F10",121,8);
  await until(()=>!document.querySelector("#context-menu").hidden);
  await key("Escape","Escape",27);
  await until(index=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    return r.activeElement===r.querySelectorAll(".river [data-item]")[index];
  },pos);
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".river").scrollTop),scroll);
  await key("ArrowRight","ArrowRight",39);
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement.dataset.item),expected[pos+1]);
  const days=await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,dates=r.querySelectorAll("[data-day-jump]");
    const tabStops=[...dates].filter(n=>n.tabIndex===0);
    tabStops[0].focus();return {stops:tabStops.length,count:dates.length,oldest:dates[0].dataset.dayJump};
  });
  assert.ok(days.count>1);assert.equal(days.stops,1);
  await key("Home","Home",36);
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement.dataset.dayJump),days.oldest);
  await send("Input.dispatchKeyEvent",{type:"keyDown",key:"Enter",code:"Enter",windowsVirtualKeyCode:13,text:"\r"});
  await send("Input.dispatchKeyEvent",{type:"keyUp",key:"Enter",code:"Enter",windowsVirtualKeyCode:13});
  await until(day=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,el=r.querySelector('.day[data-day="'+day+'"]'),river=r.querySelector(".river");
    const top=river.getBoundingClientRect().top;
    return r.activeElement.dataset.dayJump===day && el.getBoundingClientRect().bottom>=top && el.getBoundingClientRect().top<top+river.clientHeight;
  },days.oldest).catch(async error=>{
    console.log("Calendar selection",await run(day=>{
      const r=document.querySelector("#alternate-theme").shadowRoot,el=r.querySelector('.day[data-day="'+day+'"]'),river=r.querySelector(".river");
      return {day,active:r.activeElement?.outerHTML.slice(0,200),top:el?.getBoundingClientRect().top,
        bottom:el?.getBoundingClientRect().bottom,viewport:river.getBoundingClientRect().toJSON(),scroll:river.scrollTop};
    },days.oldest));throw error;
  });
  console.log("PASS Timeline: "+actual.length+" dated results in backend order, wheel loading, keyboard menu return at row 183, next item, and calendar keyboard navigation at 840x600");
}
