import assert from "node:assert/strict";
import {accessibilityNode} from "./accessibility.mjs";

export async function audit({run,until,send,type,select}){
  const failures=[];
  const check=(condition,label)=>{if(!condition)failures.push(label);};
  const grid="[data-items]",cards=grid+" [data-item]";
  const byKey=k=>cards+'[data-item='+JSON.stringify(k)+']';
  async function hit(selector,shadow=true,button="left",label=""){
    const point=await run((selector,shadow,label)=>{
      const root=shadow?document.querySelector("#alternate-theme").shadowRoot:document;
      const el=[...root.querySelectorAll(selector)].find(n=>n.getClientRects().length && (!label || n.textContent===label));
      if(!el)throw Error("Missing action "+selector+" "+label);
      el.scrollIntoView({block:"nearest"});
      const rect=el.getBoundingClientRect(),x=rect.x+rect.width*.4,y=rect.y+rect.height*.5;
      if(!el.contains(root.elementFromPoint(x,y)))throw Error("Covered action "+selector);
      return {x,y};
    },selector,shadow,label);
    for(const event of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type:event,...point,button,clickCount:1});
  }
  async function press(key,code,vk,modifiers=0){
    await send("Input.dispatchKeyEvent",{type:key==="Enter"?"keyDown":"rawKeyDown",key,code,windowsVirtualKeyCode:vk,modifiers,...(key==="Enter"?{text:"\r"}:{})});
    await send("Input.dispatchKeyEvent",{type:"keyUp",key,code,windowsVirtualKeyCode:vk,modifiers});
  }
  const esc=()=>press("Escape","Escape",27);
  const home=()=>hit('.tabs [data-tab="首页"]');
  const focusState=()=>run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,el=r.activeElement,box=r.querySelector("[data-items]");
    return {key:el?.dataset.item,action:el?.dataset.resultAction,more:el?.textContent==="更多",scroll:box.scrollTop,
            selected:window.themeHost.core.state.selected?.key,search:el?.matches("[data-search]")};
  });
  async function editor(key){
    await hit(byKey(key),true,"right");
    await hit(".b31-menu button",true,"left","调整应用分类");
    await until(()=>document.querySelector("#category-dialog").open);
  }
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  await until(()=>window.themeHost?.core.state.data?.ready);
  await hit('.tabs [data-tab="文件"]');
  await type("[data-search]","*.png");
  await until(()=>{
    const state=window.themeHost.core.state;
    return JSON.parse(state.querySignature).text==="*.png" && !document.querySelector("#results-grid").inert &&
      document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items] [data-item]");
  });
  const file=await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items] [data-item]").dataset.item);
  await hit(byKey(file));
  await hit("[data-project-add]");
  await until(()=>document.querySelector("#shared-dialog[open] [data-new-project]"));
  await hit("[data-new-project]",false);
  await esc();
  await until(()=>document.activeElement?.hasAttribute("data-new-project"));
  await esc();
  await until(()=>!document.querySelector("#shared-dialog").open);
  let state=await focusState();
  check(state.action==="project" && state.selected===file,"file toolbar lost exact opener after two Esc");
  if(state.action==="project"){
    await press("Enter","Enter",13);
    await until(()=>document.querySelector("#shared-dialog[open] [data-new-project]"));
    await esc();
  }
  await hit("[data-selection] button",true,"left","更多");
  await hit(".b31-menu button",true,"left","查看占用与用途");
  await until(()=>document.querySelector("#shared-dialog").open);
  await esc();
  await until(()=>!document.querySelector("#shared-dialog").open);
  state=await focusState();
  check(state.more && state.selected===file,"toolbar menu details lost More opener");
  await hit(byKey(file),true,"right");
  await hit(".b31-menu button",true,"left","查看占用与用途");
  await until(()=>document.querySelector("#shared-dialog").open);
  await esc();
  check((await focusState()).key===file,"file context menu lost invoking card");
  await home();
  await hit('.tabs [data-tab="应用"]');
  await until(()=>{const s=window.themeHost.core.state;return JSON.parse(s.querySignature).kind==="应用" &&
    s.items.length>=60 && s.items.every(i=>i.kind==="应用") && !document.querySelector("#results-grid").inert;});
  await run(()=>{const b=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items]");b.scrollTop=b.scrollHeight;});
  await until(()=>window.themeHost.core.state.items.length>=83);
  const item=await run(()=>window.themeHost.core.state.items[80].key);
  const entry=await run(()=>window.themeHost.core.state.items[80]);
  const appCard=await accessibilityNode(send,byKey(item),true);
  assert.equal(appCard.name,[entry.workTitle||entry.name,"应用",entry.category].join("，"));
  await editor(item);
  const categoryDialog=await accessibilityNode(send,"#category-dialog");
  assert.equal(categoryDialog.name,"调整应用分类");assert.equal(categoryDialog.description,entry.name);
  await esc();
  await until(()=>!document.querySelector("#category-dialog").open);
  const before=await focusState();
  check(before.key===item && before.scroll>0,"category cancellation lost origin");
  await editor(item);
  const category=await run(()=>{const s=document.querySelector("#app-category");return [...s.options].find(o=>o.value!==s.value).value;});
  await select("#app-category",category,false);
  await hit('#category-dialog [value="save"]',false);
  await until(()=>document.querySelector("#notice").textContent.includes("应用分类已保存"));
  state=await focusState();
  check(state.key===item && Math.abs(before.scroll-state.scroll)<=3 && state.selected===item,"saving a visible application lost row, focus or scroll");
  if(state.key===item){
    const visible=await run(k=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-item="'+CSS.escape(k)+'"] .gallery-context')?.textContent,item);
    assert.equal(visible,category);
    await press("ArrowRight","ArrowRight",39);
    assert.notEqual((await focusState()).key,item);
  }
  const toolbarItem=(await focusState()).key;
  await hit('[data-selection] [data-result-action="more"]');
  await hit(".b31-menu button",true,"left","调整应用分类");
  await until(()=>document.querySelector("#category-dialog").open);
  const toolbarGroup=await run(()=>{const s=document.querySelector("#app-category");return [...s.options].find(o=>o.value!==s.value).value;});
  await select("#app-category",toolbarGroup,false);
  await hit('#category-dialog [value="save"]',false);
  await until((k,g)=>window.themeHost.core.state.items.some(i=>i.key===k && i.category===g),toolbarItem,toolbarGroup);
  assert.equal((await focusState()).action,"more");
  await press("Enter","Enter",13);
  await until(()=>!!document.querySelector("#alternate-theme").shadowRoot.querySelector(".b31-menu"));
  await hit(".b31-menu button",true,"left","调整应用分类");
  assert.equal(await run(()=>document.querySelector("#app-category").value),toolbarGroup);
  await esc();
  const group=await run(()=>window.themeHost.core.state.data.groups.filter(g=>g.kind==="应用" && g.count>=3).sort((a,b)=>b.count-a.count)[0].name);
  await select("[data-category]","应用|"+group);
  await until(g=>{const s=window.themeHost.core.state;return JSON.parse(s.querySignature).category===g && s.items.length>=3;},group);
  const [change,next]=await run(()=>window.themeHost.core.state.items.slice(1,3).map(i=>i.key));
  await editor(change);
  const other=await run(g=>[...document.querySelector("#app-category").options].find(o=>o.value!==g).value,group);
  await select("#app-category",other,false);
  await run(()=>{
    const api=window.pywebview.api,original=api.assign.bind(api);
    window.testCategoryCalls=0;
    api.assign=async (...args)=>{
      if(++window.testCategoryCalls===1)throw Error("模拟分类保存失败");
      await new Promise(resolve=>window.testReleaseCategory=resolve);
      api.assign=original;
      return original(...args);
    };
  });
  await hit('#category-dialog [value="save"]',false);
  await until(()=>document.querySelector("#category-status").textContent==="模拟分类保存失败");
  assert.equal(await run(v=>document.activeElement.value==="save" && document.querySelector("#category-dialog").open &&
    document.querySelector("#app-category").value===v,other),true);
  await press("Enter","Enter",13);
  await until(()=>Boolean(window.testReleaseCategory));
  await esc();
  assert.equal(await run(()=>document.querySelector("#category-dialog").open && document.querySelector('#category-dialog [value="save"]').disabled),true);
  await run(()=>window.testReleaseCategory());
  await until(k=>{const s=window.themeHost.core.state;return !s.items.some(i=>i.key===k);},change);
  state=await focusState();
  assert.equal(state.key,next);
  assert.equal(state.selected,next);
  assert.equal(await run(()=>window.testCategoryCalls),2);

  const shortGroup=await run(()=>window.themeHost.core.state.data.groups.find(g=>g.kind==="应用" && g.count>=3 && g.count<60).name);
  await select("[data-category]","应用|"+shortGroup);
  await until(g=>JSON.parse(window.themeHost.core.state.querySignature).category===g,shortGroup);
  const [previous,last]=await run(()=>window.themeHost.core.state.items.slice(-2).map(i=>i.key));
  await editor(last);
  const lastTarget=await run(()=>{const s=document.querySelector("#app-category");return [...s.options].find(o=>o.value!==s.value).value;});
  await select("#app-category",lastTarget,false);
  await hit('#category-dialog [value="save"]',false);
  await until(k=>!window.themeHost.core.state.items.some(i=>i.key===k),last);
  assert.equal((await focusState()).key,previous);
  await select("[data-category]","应用|"+group);
  await until(g=>JSON.parse(window.themeHost.core.state.querySignature).category===g,group);

  const unique=await run(async g=>{
    const c=window.themeHost.core;
    for(const i of c.state.items){
      const found=await window.pywebview.api.page({...c.currentFilter(),category:g,text:i.name},0);
      if(found.count===1 && found.items[0].key===i.key)return i;
    }
    throw Error("No unique app in the isolated category");
  },group);
  await type("[data-search]",unique.name);
  await until(k=>{const s=window.themeHost.core.state;return s.result.count===1 && s.items[0]?.key===k;},unique.key);
  await editor(unique.key);
  await select("#app-category",other,false);
  await hit('#category-dialog [value="save"]',false);
  await until(()=>window.themeHost.core.state.result.count===0);
  state=await focusState();
  assert.equal(state.search,true);
  assert.equal(await run(()=>window.themeHost.core.state.view.category),group);
  await home();
  assert.deepEqual(failures,[]);
  console.log("PASS file toolbar and context origins; 81st app cancel/save, viewport and arrows; filtered and empty lists; failed save, keyboard retry, pending save guard and actual category reassignment");
}
