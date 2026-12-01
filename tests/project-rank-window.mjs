import assert from "node:assert/strict";
import {readFileSync,existsSync} from "node:fs";
import {join} from "node:path";
import {setTimeout as sleep} from "node:timers/promises";

export async function audit({run,until,type,select,send}){
  const profile=process.env.INDEXDESK_RANK_PROFILE;
  const sample=JSON.parse(readFileSync(join(profile,"ranking-sample.json"),"utf8"));
  const receipt=join(profile,"rank-opened.jsonl");
  const asKey=p=>"file:"+p.toLowerCase();
  const originals=sample.owners.map(asKey),demo=asKey(sample.demo);
  async function checkOpened(number,key){
    for(let i=0;i<80;i++){
      if(existsSync(receipt)){
        const rows=readFileSync(receipt,"utf8").trim().split("\n").filter(Boolean);
        if(rows.length>=number){
          assert.equal(rows.length,number);
          assert.equal(asKey(JSON.parse(rows[number-1]).path),key);
          return;
        }
      }
      await sleep(75);
    }
    throw Error("Missing native open request "+number);
  }
  async function enter(){
    for(const type of ["rawKeyDown","keyUp"])
      await send("Input.dispatchKeyEvent",{type,key:"Enter",code:"Enter",windowsVirtualKeyCode:13});
  }
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  await until(()=>window.themeHost?.core.state.data?.ready);
  await type("[data-search]","take001.png");
  const selector="[data-items] .bento-item[data-item]";
  await until((s,d)=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(s)[2]?.dataset.item===d,selector,demo);
  const cards=await run(s=>Array.from(document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(s),e=>({
    key:e.dataset.item,context:e.querySelector(".gallery-context").textContent})),selector);
  assert.equal(cards.length,3);
  assert.deepEqual(new Set(cards.slice(0,2).map(c=>c.key)),new Set(originals));
  for(const card of cards.slice(0,2))assert.ok(card.context.startsWith("项目 · ") && card.key.includes(card.context.slice(5)));
  assert.ok(!cards[2].context.startsWith("项目 · "));
  await enter();await checkOpened(1,cards[0].key);
  const point=await run(s=>{
    const root=document.querySelector("#alternate-theme").shadowRoot,card=root.querySelectorAll(s)[1];
    const rect=card.getBoundingClientRect(),x=rect.x+rect.width/2,y=rect.y+rect.height/2;
    if(!card.contains(root.elementFromPoint(x,y)))throw Error("Covered file");
    return {x,y};
  },selector);
  for(const clickCount of [1,2])for(const type of ["mousePressed","mouseReleased"])
    await send("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount});
  await checkOpened(2,cards[1].key);
  await select("[data-order]","最近修改");
  await until((s,k)=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s)?.dataset.item===k,selector,demo);
  assert.equal(await run(s=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(s+" .gallery-context")]
    .filter(el=>el.textContent.startsWith("项目 · ")).length,selector),2);
  await run(s=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s).focus(),selector);
  await enter();await checkOpened(3,demo);
  await select("[data-order]","按类型");
  await type("[data-search]",'"'+sample.demo+'"');
  await until((s,k)=>{const cards=document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(s);
    return cards.length===1 && cards[0].dataset.item===k;},selector,demo);
  await enter();await checkOpened(4,demo);
  console.log("PASS 840x600 filename search, two visible owners, Enter and double-click both originals, newest-first and quoted path open the demo");
}
