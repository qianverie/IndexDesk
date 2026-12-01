import assert from "node:assert/strict";

export async function audit({run,until,send,theme}){
  await theme("spotlight");
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  const keys=async (key,code,vk,modifiers=0)=>{
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key,code,windowsVirtualKeyCode:vk,modifiers});
  };
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.hasAttribute("data-search"));
  await send("Input.insertText",{text:"txt"});
  await until(()=>{
    const c=window.themeHost.core;
    return c.state.filters.text==="txt" && c.state.querySignature===JSON.stringify(c.currentFilter()) && c.state.result?.count>=240;
  });
  const expected=await run(async()=>{
    const c=window.themeHost.core,filter=c.currentFilter(),result=await c.api().page(filter,0),keys=result.items.map(i=>i.key);
    for(let page=1;page*result.pageSize<result.count;page++)keys.push(...(await c.api().page(filter,page)).items.map(i=>i.key));
    if(new Set(keys).size!==result.count || keys.length!==result.count)throw Error("Unexpected duplicate or missing fixture rows");
    return keys;
  });
  assert.ok(expected.length>240);
  const pageSize=await run(()=>window.themeHost.core.state.result.pageSize);
  for(let count=pageSize;count<expected.length+pageSize;count+=pageSize){
    const wanted=Math.min(count,expected.length);
    try {await until(n=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-results] .launch-tile").length>=n,wanted);}
    catch(error){
      console.log("Scroll diagnostic",wanted,await run(()=>{
        const host=window.themeHost,r=document.querySelector("#alternate-theme").shadowRoot,list=r.querySelector("[data-list]");
        return JSON.stringify({loaded:r.querySelectorAll("[data-results] .launch-tile").length,backend:host.core.state.items.length,
          total:host.core.state.result?.count,offset:list.scrollTop,extent:list.scrollHeight,h:list.clientHeight,
          realBox:host.resultScrollBox()===list,first:host.streamFirst,last:host.streamLast});
      }));throw error;
    }
    if(wanted===expected.length)break;
    const p=await run(()=>{
      const r=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-list]").getBoundingClientRect();
      return {x:r.x+r.width/2,y:r.top+r.height/2};
    });
    await send("Input.dispatchMouseEvent",{type:"mouseWheel",...p,deltaX:0,deltaY:32000});
  }
  assert.deepEqual(await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-results] .launch-tile")].map(b=>b.dataset.item)),expected);
  const pos=182;
  const where=await run(pos=>{
    const root=document.querySelector("#alternate-theme").shadowRoot,list=root.querySelector("[data-list]");
    const cell=root.querySelectorAll("[data-results] .tile-cell")[pos],more=cell.querySelector(".tile-more");
    cell.scrollIntoView({block:"center"});
    const b=cell.getBoundingClientRect(),m=more.getBoundingClientRect();
    return {x:m.left+m.width/2,y:m.top+m.height/2,offset:b.top-list.getBoundingClientRect().top};
  },pos);
  await send("Input.dispatchMouseEvent",{type:"mouseMoved",x:where.x,y:where.y});
  for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,x:where.x,y:where.y,button:"left",clickCount:1});
  await until(id=>window.themeHost.core.state.selected?.key===id && document.querySelector("#alternate-theme").shadowRoot.querySelector(".tile-dialog").open,expected[pos]);
  await keys("Escape","Escape",27);
  await until(pos=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    return !r.querySelector(".tile-dialog").open && r.activeElement===r.querySelectorAll("[data-results] .tile-more")[pos];
  },pos);
  await keys("Tab","Tab",9,8);
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.item),expected[pos]);
  await keys("ArrowRight","ArrowRight",39);
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.item),expected[pos+1]);
  const now=await run(pos=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    return r.querySelectorAll("[data-results] .tile-cell")[pos].getBoundingClientRect().top-r.querySelector("[data-list]").getBoundingClientRect().top;
  },pos);
  assert.ok(Math.abs(now-where.offset)<=3);
  console.log("PASS Spotlight continuous search: "+expected.length+" files in exact backend order, real wheel scrolling, 183rd item detail, Escape, exact focus, next file and retained scroll");
}
