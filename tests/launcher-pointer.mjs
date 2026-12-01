import assert from "node:assert/strict";

export async function audit({run,until,send,type}) {
  const tiles="[data-apps] .app-tile:not([hidden]) .launch-tile-target[data-item]";
  await until(s=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s),tiles);
  const {key,name}=await run(s=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    const choices=[...r.querySelectorAll(s)];
    const tile=choices.find(b=>b.querySelector("strong").textContent==="ChatGPT")||choices[0];
    return {key:tile.dataset.item,name:tile.querySelector("strong").textContent};
  },tiles);
  await run(()=>{window.pointerLaunches=[];window.pywebview.api.open_item=async key=>window.pointerLaunches.push(key);});
  const attr=JSON.stringify(key);
  const app=tiles+"[data-item="+attr+"]";
  async function click(s,count=1) {
    const point=await run(s=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      const el=root.querySelector(s);
      if(!el)throw Error("Missing "+s);
      el.scrollIntoView({block:"nearest"});
      const r=el.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
      const target=root.elementFromPoint(x,y);
      if(!el.contains(target))throw Error("Covered "+s+" by "+target?.outerHTML.slice(0,120));
      return {x,y};
    },s);
    for(let i=1;i<=count;i++)for(const type of ["mousePressed","mouseReleased"])
      await send("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount:i});
  }
  await click(app+" i");await click(app+" strong",2);
  assert.deepEqual(await run(()=>window.pointerLaunches),[key,key],"The icon and name should each launch the registered target once");
  await type("[data-search]",name);
  const result='[data-items] .bento-item[data-item='+attr+']';
  await until(s=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s)?.offsetHeight>0,result);
  const star=result+" [data-pin]";
  const pinned=()=>run(async key=>(await window.pywebview.api.preferences()).pinned.includes(key),key);
  const original=await pinned();
  await run(s=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s).focus(),star);
  await click(star);
  await until(async (key,original)=>(await window.pywebview.api.preferences()).pinned.includes(key)!==original,key,original);
  assert.deepEqual(await run(()=>window.pointerLaunches),[key,key],"Star must only change pin state");
  await until(s=>!document.querySelector("#alternate-theme").shadowRoot.querySelector(s)?.hasAttribute("aria-busy"),star);
  await click(star);
  await until(async (key,original)=>(await window.pywebview.api.preferences()).pinned.includes(key)===original,key,original);
  assert.deepEqual(await run(()=>window.pointerLaunches),[key,key]);
  console.log("PASS desktop launcher icon, title, double click and separate pin action for "+name+"; dispatch matched the indexed key");
}
