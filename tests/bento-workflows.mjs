import assert from "node:assert/strict";

export async function audit({run, until, click, type, select, key,send}) {
  const surface = "#alternate-theme";
  const ready = () => until(() => {
    const core=window.themeHost.core;
    return core.state.querySignature===JSON.stringify(core.currentFilter()) && !resultsGrid.inert;
  });
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-home]:not([hidden])"));
  assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-action=export]").hidden));
  await run(()=>{
    const root=document.querySelector("#alternate-theme").shadowRoot;
    window.homeSearch=root.querySelector("[data-search]");
    window.homeSearch.focus();
  });
  await send("Input.imeSetComposition",{text:"微信",selectionStart:2,selectionEnd:2});
  await send("Input.insertText",{text:"微信"});
  await until(()=>window.themeHost.core.state.filters.text==="微信");
  assert.ok(await run(()=>{
    const root=document.querySelector("#alternate-theme").shadowRoot;
    return window.homeSearch===root.activeElement && window.homeSearch===root.querySelector("[data-search]");
  }),"输入中文后，搜索框和焦点须保留");
  await key("Escape","Escape");
  await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-home]").hidden);
  assert.deepEqual(await run(()=>Array.from(document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".tabs [data-tab]"),b=>b.textContent)),["首页","文件","应用","项目"]);
  for(const [width,height] of [[840,600],[1336,860],[1920,1080]]){
    await send("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
    const metrics=await run(()=>{const r=document.querySelector("#alternate-theme").shadowRoot, search=r.querySelector("[data-hero-input]"),field=r.querySelector("[data-search]");
      return [search.scrollWidth-search.clientWidth,field.clientWidth,r.querySelector(".tabs").getBoundingClientRect().right<=innerWidth,r.querySelector("[data-home]").clientHeight];});
    assert.ok(metrics[0]<=1 && metrics[1]>=120 && metrics[2] && metrics[3]>=200,JSON.stringify({width,metrics}));
  }
  await send("Emulation.clearDeviceMetricsOverride");
  await click('.tabs [data-tab="应用"]');
  await ready();
  await run(()=>{const r=document.querySelector("#alternate-theme").shadowRoot, list=r.querySelector("[data-items]");list.scrollTop=list.scrollHeight;});
  await until(()=>window.themeHost.core.state.items.length>60);
  const anchor=await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,list=r.querySelector("[data-items]"),item=list.querySelectorAll("[data-item]")[68];
    item.scrollIntoView({block:"center"});return [item.dataset.item,item.getBoundingClientRect().top-list.getBoundingClientRect().top,list.scrollTop];
  });
  await click('.tabs [data-tab="项目"]');
  await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-projects]").hidden);
  await click("[data-projects] [data-history-back]");
  await ready();
  assert.ok(await run(([key,offset,scroll])=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,list=r.querySelector("[data-items]");
    const card=[...list.querySelectorAll("[data-item]")].find(n=>n.dataset.item===key);
    if(!card || Math.abs(card.getBoundingClientRect().top-list.getBoundingClientRect().top-offset)>=3 || Math.abs(list.scrollTop-scroll)>=3)throw Error(JSON.stringify({key,offset,scroll,now:list.scrollTop,y:card?.getBoundingClientRect().top-list.getBoundingClientRect().top,first:[...list.children].find(n=>n.dataset.item)?.dataset.item}));
    return true;
  },anchor),"进入项目再返回后，之前看到的应用必须留在原位");
  await click('[data-tab="首页"]');
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-apps] [data-launch-entry]").length>=12);
  const homeOrder=()=>run(()=>Array.from(document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-apps] .launch-tile-target"),b=>b.title));
  const originalOrder=await homeOrder();
  for(const idx of [5,7,9]){
    const selector=await run(i=>{
      const key=document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-apps] [data-launch-entry]")[i-1].dataset.launchEntry;
      return '[data-launch-entry="'+CSS.escape(key)+'"] [data-pin]';
    },idx);
    const before=await run(s=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s).hasAttribute("data-pinned"),selector);
    await run(s=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s).focus(),selector);
    await click(selector);
    await until((s,old)=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s).hasAttribute("data-pinned")!==old,selector,before);
    assert.deepEqual(await homeOrder(),originalOrder);
    assert.ok(await run(s=>document.querySelector("#alternate-theme").shadowRoot.activeElement.matches(s),selector));
  }
  await click("[data-timeline]");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".changed-days .changed-file"));
  assert.equal(await run(()=>window.themeHost.active),"bento");
  assert.equal(await run(async()=>(await window.pywebview.api.preferences()).theme),"bento");
  await click("[data-browser] [data-history-back]");
  await click('[data-tab="首页"]');
  await click('[data-suggest="week"]');
  await ready();
  assert.equal(await run(()=>window.themeHost.core.currentFilter().category),"图片");
  assert.equal(await run(()=>window.themeHost.core.currentFilter().range),"week");
  await click('[data-filter-chips] button[aria-label*="本周"]');
  await ready();
  assert.equal(await run(()=>window.themeHost.core.currentFilter().range),"");
  await select("[data-order]","从大到小");
  await click('[data-tab="首页"]');
  await click('[data-suggest="video"]');
  await ready();
  assert.deepEqual(await run(()=>[window.themeHost.core.currentFilter().category,window.themeHost.core.currentFilter().order]),["视频","最近修改"]);
  await click('[data-tab="首页"]');
  await type("[data-hsearch]","*.png");
  await until(()=>window.themeHost.core.state.filters.text==="*.png");
  await ready();
  assert.ok(await run(()=>window.themeHost.core.state.result.count>0 && window.themeHost.core.state.items.every(i=>i.extension==="png")));
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-order]").value),"按类型");
  await run(()=>{
    const api=window.pywebview.api;
    window.testOpened=[];
    api.open_item=async key=>window.testOpened.push(key);
  });
  const primary=()=>run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-search-primary]")?.dataset.item);
  const expected=await primary();
  assert.ok(expected);
  await key("Enter","Enter");
  await until(k=>window.testOpened[0]===k,expected);
  await run(()=>{
    const api=window.pywebview.api;
    window.testScanCount=0;
    const scan=api.cleanup_scan;
    api.cleanup_scan=(...args)=>{window.testScanCount++;return scan(...args);};
    const card=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items] [data-item]");
    card.focus();
  });
  await key("F10","F10",{shiftKey:true});
  await until(()=>!!document.querySelector("#alternate-theme").shadowRoot.querySelector(".b31-menu"));
  await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".b31-menu button")].find(b=>b.textContent==="查看占用与用途").click());
  await until(()=>[...document.querySelectorAll("[data-cleanup-panel] button")].some(b=>b.textContent==="关闭"));
  await run(()=>[...document.querySelectorAll("[data-cleanup-panel] button")].find(b=>b.textContent==="关闭").click());
  await until(()=>!document.querySelector("dialog[open]"));
  assert.equal(await run(()=>window.testScanCount),0);
  await until(s=>document.querySelector(s).shadowRoot.activeElement?.dataset.item,surface);
  assert.equal(await run(s=>document.querySelector(s).shadowRoot.activeElement.dataset.item,surface),
    await run(()=>window.themeHost.core.state.items[0].key));
  const docs=await run(async()=>{
    const api=window.themeHost.core.api();
    const records=await Promise.all([{kind:"文件"},{kind:"应用"}].map(filter=>api.page(filter,0)));
    return [...new Set(records.flatMap(r=>r.items).map(i=>i.path).filter(p=>/^[a-z]:/i.test(p)))];
  });
  assert.ok(docs.length>=20);
  for(const [i,path] of docs.slice(0,20).entries()){
    const query=i%2===0?path:'"'+path+'"';
    await type("[data-bsearch]",query);
    await until(q=>window.themeHost.core.state.filters.text===q,query);
    await ready();
    await until(p=>window.themeHost.core.state.items.some(i=>i.path===p),path);
    assert.equal(await primary(),await run(p=>window.themeHost.core.state.items.find(i=>i.path===p).key,path));
    const expected=await primary();
    await key("Enter","Enter");
    await until((i,k)=>window.testOpened[i+1]===k,i,expected);
  }
  console.log("PASS 20 indexed paths including quoted addresses open the indicated entry; pinning the 5th, 7th and 9th tiles preserves order and keyboard focus.");
  await run(()=>{window.pywebview.api.open_system_page=async id=>window.testOpened.push("system:"+id);});
  for(const query of ["蓝牙","声音","显示设置","lanya","yinliang","xianshi"]){
    await type("[data-bsearch]",query);
    await until(q=>window.themeHost.core.state.filters.text===q,query);
    await ready();
    const target=await run(()=>{
      const r=document.querySelector("#alternate-theme").shadowRoot, p=r.querySelector("[data-search-primary]");
      if(p?.dataset.item)return p.dataset.item;
      if(!p?.hasAttribute("data-system-exact"))return null;
      const core=window.themeHost.core;
      return "system:"+core.systemMatches(core.state.filters.text)[0].page.id;
    });
    assert.ok(target,"查询必须有可执行的高亮结果 "+query);
    const index=await run(()=>window.testOpened.length);
    await key("Enter","Enter");
    await until((i,k)=>window.testOpened[i]===k,index,target);
  }
  const absent="IndexDesk不存在此项目60492";
  await type("[data-bsearch]",absent);
  await until(q=>window.themeHost.core.state.filters.text===q,absent);
  await ready();
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-search-primary]")?.dataset.scope==="disk");
  assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-action=export]").disabled));
  await key("Enter","Enter");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector('button[data-scope="disk"][aria-pressed="true"]'));
  await click('[data-tab="首页"]');
  await click("[data-open-storage]");
  await until(()=>document.querySelector('[data-storage-type="文档"]'));
  await click('[data-storage-type="文档"]',false);
  for(const n of [60,120,126]){
    await until(n=>document.querySelectorAll(".storage-file").length===n,n);
    if(n<126)await run(()=>{const list=document.querySelector(".storage-ranking");list.scrollTop=list.scrollHeight;});
  }
  const before=await run(()=>{
    const list=document.querySelector(".storage-ranking");
    list.scrollTop=list.scrollHeight;
    const target=list.querySelectorAll(".storage-file")[123];
    target.focus({preventScroll:true});
    window.testRankingList=list;
    return list.scrollTop;
  });
  await run(()=>document.querySelectorAll(".storage-file")[123].click());
  await until(()=>[...document.querySelectorAll("[data-cleanup-panel] button")].some(b=>b.textContent==="返回"));
  await run(()=>[...document.querySelectorAll("[data-cleanup-panel] button")].find(b=>b.textContent==="返回").click());
  assert.ok(await run(y=>window.testRankingList===document.querySelector(".storage-ranking") && Math.abs(y-window.testRankingList.scrollTop)<3 && document.activeElement===document.querySelectorAll(".storage-file")[123],before));
  const escapeStorage=async()=>{
    for(const type of ["rawKeyDown","keyUp"])
      await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  };
  await run(()=>document.activeElement.click());
  await until(()=>document.querySelector("[data-cleanup-panel] .cleanup-fields"));
  await escapeStorage();
  await until(()=>document.activeElement===document.querySelectorAll(".storage-file")[123]);
  await escapeStorage();
  await until(()=>document.querySelector("#shared-dialog").open && document.activeElement?.dataset.storageType==="文档");
  await escapeStorage();
  await until(()=>!document.querySelector("dialog[open]"));
  await run(()=>{
    const api=window.themeHost.core.api();
    // Count scan requests in the real UI without inspecting the user's caches.
    api.cleanup_scan=async()=>{window.testScanCount++;return {rows:[],held:[],kept:[],sources:[],coverage:{}};};
  });
  for(const count of [1,1]){
    await click("[data-show-insights]");
    await until(()=>document.querySelector(".clean-scan-info summary")?.textContent.includes("扫描于"));
    assert.equal(await run(()=>window.testScanCount),count);
    await click("[data-clean-page] [data-history-back]");
    await until(()=>!document.querySelector("[slot=bento-cleanup]"));
  }
  await click("[data-show-insights]");
  await until(()=>document.querySelector(".clean-scan-info summary"));
  await run(()=>[...document.querySelectorAll(".clean-rail button")].find(b=>b.textContent.includes("重新扫描")).click());
  await until(()=>window.testScanCount===2 && document.querySelector(".clean-scan-info summary"));
  await click("[data-clean-page] [data-history-back]");
  await until(()=>!document.querySelector("[slot=bento-cleanup]"));
  console.log("PASS cleanup overview reuses the dated result across opens; explicit rescan makes exactly one new scan request.");
  await run(()=>{
    const api=window.pywebview.api;
    window.refreshCalls=0;
    api.refresh=()=>{window.refreshCalls++;return new Promise(resolve=>{window.acceptTestRefresh=()=>resolve({id:1,message:"正在更新测试索引"});});};
    api.job=async()=>({status:"error",automatic:true,message:"已结束测试"});
  });
  await click('.top [data-action="refresh"]');
  await key("KeyR","r",{altKey:true});
  await click('.top [data-action="refresh"]');
  await run(()=>window.acceptTestRefresh());
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector('.top [data-action="refresh"]').disabled);
  await key("KeyR","r",{altKey:true});
  assert.equal(await run(()=>window.refreshCalls),1);
  await until(()=>!window.themeHost.core.state.activeJob);
  await click('[data-action="settings"]');
  await run(()=>{const e=document.querySelector("#auto-refresh");e.checked=!e.checked;window.themeHost.summonLauncher();});
  assert.ok(await run(()=>document.querySelector("#settings").open));
  await run(()=>{const e=document.querySelector("#auto-refresh");e.checked=!e.checked;window.themeHost.summonLauncher();});
  await until(()=>!document.querySelector("dialog[open]"));
  for(const theme of ["classic","atlas","terminal","timeline","spotlight","bento"]){
    await run(async key=>{const h=window.themeHost;await h.core.remember({theme:key});h.switchTo(key,false);h.summonLauncher();},theme);
    await until(key=>{
      const r=document.querySelector("#alternate-theme").shadowRoot, focus=r.activeElement || document.activeElement;
      return window.themeHost.active===key && (focus?.matches("input[data-search],#search"));
    },theme);
  }
  console.log("PASS third batch of storage ranking retains scroll, focus and loaded rows; unsaved settings survive shortcut; six launcher search fields receive focus.");
  console.log("PASS installed-window paths: file-only export, timeline keeps theme, removable date, explicit recent order, typed extension, context details closes without scanning, original keyboard focus.");
}
