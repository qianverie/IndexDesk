import {readFile} from "node:fs/promises";
import {join} from "node:path";
import assert from "node:assert/strict";
export async function audit({theme,run,until,send,wait}){
  await theme("timeline");
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  const root=process.env.INDEXDESK_TEST_LAUNCH_ROOT,receipt=join(root,"launch-tools","receipt.txt");
  const read=async()=>(await readFile(receipt,"utf8").catch(()=>"")).trim().split(/\s+/).filter(Boolean);
  async function actionReceipt(action){
    const n=(await read()).length;
    await action();
    for(let i=0;i<16 && (await read()).length===n;i++)await wait(75);
    await wait(170);
    return (await read()).slice(n);
  }
  await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-search]").focus());
  await send("Input.insertText",{text:"选项二"});
  await until(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,c=window.themeHost.core;
    return c.state.filters.text==="选项二" && r.querySelector("[data-river] [data-item] b")?.textContent==="选项二";
  });
  const emit=async (...types)=>{
    for(const type of types)await send("Input.dispatchKeyEvent",{type,key:"Enter",code:"Enter",windowsVirtualKeyCode:13});
  };
  const keyboard=await actionReceipt(()=>emit("rawKeyDown","keyUp"));
  async function clickName(counts){
    const p=await run(()=>{
      const r=document.querySelector("#alternate-theme").shadowRoot,el=r.querySelector("[data-river] [data-item] b");
      el.scrollIntoView({block:"nearest"});const b=el.getBoundingClientRect(),x=b.left+b.width/2,y=b.top+b.height/2;
      if(!el.contains(r.elementFromPoint(x,y)))throw Error("Name covered");
      return {x,y};
    });
    for(const clickCount of counts)for(const type of ["mousePressed","mouseReleased"])
      await send("Input.dispatchMouseEvent",{type,...p,button:"left",clickCount});
  }
  const mouse=await actionReceipt(()=>clickName([1]));
  const double=await actionReceipt(()=>clickName([1,2]));
  async function replace(text){
    await run(()=>{const i=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-search]");i.focus();i.select();});
    await send("Input.insertText",{text});
  }
  await replace("肯定没有这个程序-769");
  const noMatch=await actionReceipt(()=>emit("rawKeyDown","keyUp"));
  await replace("选项二");
  const immediate=await actionReceipt(()=>emit("rawKeyDown","keyUp"));
  assert.deepEqual({keyboard,mouse,double,noMatch,immediate},
    {keyboard:["variant"],mouse:["variant"],double:["variant"],noMatch:[],immediate:["variant"]});
  console.log("PASS Timeline Windows shortcut arguments: Enter, single and double click, immediate Enter, and no stale launch for an unmatched query");
}
