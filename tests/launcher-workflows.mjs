import assert from "node:assert/strict";
import {readFile,writeFile} from "node:fs/promises";
import {join} from "node:path";

export async function audit({run,until,click,send,wait}){
  const folder=process.env.INDEXDESK_TEST_LAUNCH_ROOT;
  const snapshot=join(folder,"expected-pins.json");
  const homeKeys=()=>run(()=>Array.from(document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-launch-entry]"),n=>n.dataset.launchEntry));
  const managerKeys=()=>run(()=>Array.from(document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-pin-key]"),n=>n.dataset.pinKey));
  async function press(key,vk){
    await send("Input.dispatchKeyEvent",{type:"rawKeyDown",key,code:key,windowsVirtualKeyCode:vk});
    await send("Input.dispatchKeyEvent",{type:"keyUp",key,code:key,windowsVirtualKeyCode:vk});
  }
  if(process.env.INDEXDESK_TEST_WINDOW_MODE==="packed-launcher-empty"){
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".launch-empty"));
    assert.deepEqual(await homeKeys(),[]);
    await click(".launch-empty");
    await until(()=>window.themeHost.core.state.view.kind==="应用" && window.themeHost.core.state.items.length);
    console.log("PASS empty desktop with no pins or history offers a working link to all apps");
    return;
  }
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-apps] [data-launch-entry]"));
  if(process.env.INDEXDESK_TEST_WINDOW_MODE==="packed-launcher-reopen"){
    const order=JSON.parse(await readFile(snapshot,"utf8"));
    assert.deepEqual((await homeKeys()).slice(0,order.length),order);
    await click("[data-manage-pins]");
    const full=await managerKeys();
    assert.deepEqual(full.slice(0,-2),order);
    assert.ok(full.at(-2).endsWith("absent-one.lnk") && full.at(-1).endsWith("absent-two.lnk"));
    assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-pin-focus]:disabled").length),2);
    for(let remaining=full.length;remaining;remaining--){
      await click('[data-pin-key] button[aria-label^="取消固定 "]');
      await until(n=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-pin-key]").length===n,remaining-1);
    }
    assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement.matches("[data-browse-apps]")));
    await press("Escape",27);
    await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-home]").hidden);
    console.log("PASS mixed folder and application order survives a new native process; offline entries stay manageable, independent removal and final add focus");
    return;
  }
  const tiles=await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    return [...r.querySelectorAll("[data-apps] .launch-tile-target")].map(n=>({
      name:n.querySelector("strong").textContent,key:n.dataset.item,detail:n.querySelector("small")?.textContent,
      lines:getComputedStyle(n.querySelector("strong")).webkitLineClamp,
      height:n.querySelector("strong").getBoundingClientRect().height,
      lineHeight:parseFloat(getComputedStyle(n.querySelector("strong")).lineHeight)
    }));
  });
  assert.equal(tiles.length,3,JSON.stringify(tiles));
  assert.deepEqual(tiles.map(t=>t.name).sort(),["素材台 ★","素材台 ★","选项二"].sort());
  assert.deepEqual(tiles.filter(t=>t.name==="素材台 ★").map(t=>t.detail).sort(),["blue.exe","green.exe"]);
  assert.ok(tiles.every(t=>t.lines==="2" && t.height>0 && t.height<=2*t.lineHeight+1));
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".launch-heading:not([hidden])").length),0);
  const headings=()=>run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".launch-heading")].map(n=>n.textContent));
  assert.deepEqual(await headings(),["已固定 0","最近使用 0","桌面快捷方式 3"]);
  await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-search]").focus());
  const targets=[];
  for(let i=0;i<26 && !targets.includes("launcher");i++){
    await press("Tab",9);
    targets.push(await run(()=>{const a=document.querySelector("#alternate-theme").shadowRoot.activeElement;
      return a?.closest(".home-shortcuts")?"places":a?.closest(".t.apps")?"launcher":"other";}));
  }
  assert.ok(targets.includes("places") && targets.indexOf("places")<targets.indexOf("launcher"));
  await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-search]").focus());
  await press("ArrowDown",40);
  for(const [index,tile] of tiles.entries()){
    assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement.dataset.item),tile.key);
    if(index+1<tiles.length)await press("ArrowRight",39);
  }
  for(const tile of tiles){
    await run(k=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-launch-entry="'+CSS.escape(k)+'"] .launch-tile-target').focus(),tile.key);
    await send("Input.dispatchKeyEvent",{type:"keyDown",key:"Enter",code:"Enter",windowsVirtualKeyCode:13,text:"\r"});
    await send("Input.dispatchKeyEvent",{type:"keyUp",key:"Enter",code:"Enter",windowsVirtualKeyCode:13});
    const expected=tile.name==="选项二"?"variant":tile.detail.split(".")[0];
    for(let i=0;i<40;i++){
      const calls=(await readFile(join(folder,"launch-tools","receipt.txt"),"utf8").catch(()=>"")).trim().split(/\s+/);
      if(calls.includes(expected))break;
      if(i===39)assert.fail("No process receipt for "+expected);
      await wait(100);
    }
  }
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".launch-heading")[1]?.textContent==="最近使用 3");
  for(const t of tiles.slice(0,2)){
    await run(k=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-launch-entry="'+CSS.escape(k)+'"] [data-pin]').click(),t.key);
    await until(k=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-launch-entry="'+CSS.escape(k)+'"] [data-pinned]'),t.key);
  }
  await run(async()=>{
    const api=window.pywebview.api,place=(await api.browse_locations()).find(p=>p.id==="desktop");
    await api.pin_link("path",place.path,true,place.access);
    window.themeHost.event("summary");
  });
  await click("[data-manage-pins]");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-pin-key]").length===3);
  const initial=await managerKeys();
  const down='[data-pin-key] button[aria-label^="下移 "]';
  await click(down);
  await until(k=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-pin-key]")[1]?.dataset.pinKey===k,initial[0]);
  const reordered=await managerKeys();
  assert.deepEqual(reordered,[initial[1],initial[0],initial[2]]);
  const drag=await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,rows=[...r.querySelectorAll("[data-pin-key]")];
    return [rows[2],rows[0]].map(n=>{const b=n.getBoundingClientRect();return {x:b.left+b.width-4,y:b.top+b.height/2};});
  });
  await send("Input.dispatchMouseEvent",{type:"mouseMoved",...drag[0]});
  await send("Input.dispatchMouseEvent",{type:"mousePressed",...drag[0],button:"left",buttons:1,clickCount:1});
  for(let i=1;i<=8;i++)await send("Input.dispatchMouseEvent",{type:"mouseMoved",x:drag[0].x+(drag[1].x-drag[0].x)*i/8,y:drag[0].y+(drag[1].y-drag[0].y)*i/8,button:"left",buttons:1});
  await send("Input.dispatchMouseEvent",{type:"mouseReleased",...drag[1],button:"left",clickCount:1});
  await until(k=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-pin-key]")?.dataset.pinKey===k,reordered[2]);
  const final=await managerKeys();
  assert.deepEqual(final,[reordered[2],reordered[0],reordered[1]]);
  await writeFile(snapshot,JSON.stringify(final));
  await click("[data-browser] [data-history-back]");
  assert.deepEqual((await homeKeys()).slice(0,3),final);
  console.log("PASS desktop deduplication, broken and helper exclusions, distinguishable same-name apps, three real keyboard launches with distinct arguments, source counts, manager buttons and drag sorting");
}
