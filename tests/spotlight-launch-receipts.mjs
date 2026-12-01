import {readFile} from "node:fs/promises";
import {join} from "node:path";
import assert from "node:assert/strict";

export async function audit({run,until,send,wait,theme}){
  await theme("spotlight");
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  await until(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".launch-tile")].some(n=>n.textContent==="选项二"));
  const receipt=join(process.env.INDEXDESK_TEST_LAUNCH_ROOT,"launch-tools","receipt.txt");
  const read=async()=>(await readFile(receipt,"utf8").catch(()=>"")).trim().split(/\s+/).filter(Boolean);
  const poll=async count=>{
    for(let i=0;i<40 && (await read()).length<count;i++)await wait(75);
    await wait(240);
    return read();
  };
  async function pointPart(part){
    return run(part=>{
      const r=document.querySelector("#alternate-theme").shadowRoot;
      const tile=[...r.querySelectorAll(".launch-tile")].find(el=>el.textContent==="选项二");
      const el=part==="icon"?tile.querySelector(".tile-icon"):tile.lastElementChild;
      el.scrollIntoView({block:"nearest"});
      const b=el.getBoundingClientRect(),x=b.left+b.width/2,y=b.top+b.height/2;
      if(!el.contains(r.elementFromPoint(x,y)))throw Error("Covered "+part);
      return {x,y};
    },part);
  }
  const click=async(point,count)=>{
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,button:"left",clickCount:count,...point});
  };
  await click(await pointPart("icon"),1);
  assert.deepEqual(await poll(1),["variant"]);
  const label=await pointPart("name");
  await click(label,1);await click(label,2);
  const mouse=await poll(2);
  const input=await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,s=r.querySelector("[data-search]"),b=s.getBoundingClientRect();
    return {x:b.left+12,y:b.top+b.height/2};
  });
  await click(input,1);
  await send("Input.insertText",{text:"选项二"});
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-results] .launch-tile")?.textContent==="选项二");
  for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Enter",code:"Enter",windowsVirtualKeyCode:13});
  const after=await poll(mouse.length+1);
  assert.deepEqual(after.slice(mouse.length),["variant"],"Enter must launch the shortcut search result with its original argument");
  assert.deepEqual(mouse,["variant","variant"],"A double-click on one shortcut name must issue one launch");
  console.log("PASS Spotlight actual process receipts: icon click, name double-click, search and Enter each launch only the requested shortcut with its argument");
}
