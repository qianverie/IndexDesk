import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {join} from "node:path";
export async function audit({theme,run,until,send,wait}){
  const style=process.env.INDEXDESK_ORDERED_THEME || "atlas";
  await theme(style);
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"f",code:"KeyF",windowsVirtualKeyCode:70,modifiers:2});
  await send("Input.insertText",{text:"选项二"});
  await until(()=>{const c=window.themeHost.core;return c.state.filters.text==="选项二" && c.state.querySignature===JSON.stringify(c.currentFilter());});
  await wait(450);
  for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Enter",code:"Enter",windowsVirtualKeyCode:13});
  await wait(700);
  const receipt=join(process.env.INDEXDESK_TEST_LAUNCH_ROOT,"launch-tools","receipt.txt");
  const read=async()=>(await readFile(receipt,"utf8").catch(()=>"")).trim().split(/\s+/).filter(Boolean);
  const enter=await read();
  const geometry=await run(style=>{
    const r=style==="classic"?document:document.querySelector("#alternate-theme").shadowRoot;
    const el=r.querySelector({atlas:".map [data-item]",terminal:".files [data-item]",classic:"#results-grid [data-key]"}[style]),s=window.themeHost.core.state;
    const b=el?.getBoundingClientRect();
    return {indexed:s.items[0]?.name,visible:!!b && el.contains(r.elementFromPoint(b.x+b.width/2,b.y+b.height/2)),x:b?.x+b?.width/2,y:b?.y+b?.height/2};
  },style);
  if(geometry.visible){
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,x:geometry.x,y:geometry.y,button:"left",clickCount:1});
    await wait(700);
  }
  const result={indexed:geometry.indexed,visible:geometry.visible,enter,click:(await read()).slice(enter.length)};
  assert.deepEqual(result,{indexed:"选项二",visible:true,enter:["variant"],click:["variant"]});
  for(const clickCount of [1,2])for(const type of ["mousePressed","mouseReleased"])
    await send("Input.dispatchMouseEvent",{type,x:geometry.x,y:geometry.y,button:"left",clickCount});
  await wait(700);assert.deepEqual(await read(),["variant","variant","variant"]);
  async function replaceAndOpen(text){
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"f",code:"KeyF",windowsVirtualKeyCode:70,modifiers:2});
    await send("Input.insertText",{text});
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Enter",code:"Enter",windowsVirtualKeyCode:13});
    await wait(800);
  }
  await replaceAndOpen("没有这个程序769");assert.equal((await read()).length,3);
  await replaceAndOpen("选项二");assert.deepEqual(await read(),["variant","variant","variant","variant"]);
  console.log("PASS "+style+" opened the correct shortcut once per Enter, single or double click and immediate Enter, with no launch for a missing match");
}
