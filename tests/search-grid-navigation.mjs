import assert from "node:assert/strict";

export async function audit({theme,run,until,send,wait}){
  const style=process.env.INDEXDESK_ORDERED_THEME;
  await theme(style);
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  const [field,box,card]={
    atlas:["[data-search]",".map-viewport",".map-result"],terminal:["[data-search]",".files",".r[data-item]"],
    classic:["#search","#body-scroll",".card[data-key]"]
  }[style];
  async function press(key,code,vk,modifiers=0){
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key,code,windowsVirtualKeyCode:vk,modifiers});
  }
  await press("f","KeyF",70,2);await send("Input.insertText",{text:"txt"});
  await until((style,field)=>{
    const c=window.themeHost.core,r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot;
    return r.activeElement.matches(field) && c.state.filters.text==="txt" && c.state.querySignature===JSON.stringify(c.currentFilter()) && c.state.result.count>240;
  },style,field);
  const expected=await run(async()=>{
    const c=window.themeHost.core,f=c.currentFilter(),first=await c.api().page(f,0),items=[...first.items];
    for(let p=1;p*first.pageSize<first.count;p++)items.push(...(await c.api().page(f,p)).items);
    return items.map(i=>i.key);
  });
  const point=await run((style,box)=>{
    const r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot,rect=r.querySelector(box).getBoundingClientRect();
    return {x:rect.x+rect.width/2,y:rect.y+rect.height/2};
  },style,box);
  for(let n=0;n<170;n++){
    const length=await run((style,box,card)=>{
      const r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot;
      return r.querySelector(box).querySelectorAll(card).length;
    },style,box,card);
    if(length===expected.length)break;
    await send("Input.dispatchMouseEvent",{type:"mouseWheel",...point,deltaX:0,deltaY:650});
    await wait(70);
  }
  const actual=await run((style,box,card)=>{
    const r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot;
    return [...r.querySelector(box).querySelectorAll(card)].map(el=>el.dataset.item||el.dataset.key);
  },style,box,card);
  assert.deepEqual(actual,expected,"Every matching file remains in database order");
  const pos=182,scroll=await run((style,box,card,pos)=>{
    const r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot,b=r.querySelector(box),el=b.querySelectorAll(card)[pos];
    el.scrollIntoView({block:"center"});el.focus({preventScroll:true});return b.scrollTop;
  },style,box,card,pos);
  await press("F10","F10",121,8);await until(()=>!document.getElementById("context-menu").hidden);
  await press("Escape","Escape",27);
  await until((style,box,card,pos)=>{
    const r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot;
    return r.activeElement===r.querySelector(box).querySelectorAll(card)[pos];
  },style,box,card,pos);
  assert.equal(await run((style,box)=>{
    const r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot;return r.querySelector(box).scrollTop;
  },style,box),scroll);
  const key=style==="terminal"?"ArrowDown":"ArrowRight";await press(key,key,style==="terminal"?40:39);
  assert.equal(await run(style=>{
    const r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot;
    return r.activeElement.dataset.item||r.activeElement.dataset.key;
  },style),expected[pos+1]);
  console.log("PASS "+style+" "+actual.length+" ordered results, continuous wheel loading, context menu at item 183, Escape, focus, scroll and keyboard move");
}
