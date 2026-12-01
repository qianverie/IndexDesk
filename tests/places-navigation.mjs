import assert from "node:assert/strict";

export async function audit({run,until,send}){
  const failures=[];
  function check(ok,description){
    if(!ok)failures.push(description);
  }
  async function point(selector){
    const coords=await until(async s=>{
      const r=document.querySelector("#alternate-theme").shadowRoot;
      const el=r.querySelector(s);
      el.scrollIntoView({block:"center",inline:"nearest",behavior:"instant"});
      await new Promise(resolve=>requestAnimationFrame(resolve));
      const b=el.getBoundingClientRect(),x=b.x+b.width/2,y=b.y+b.height/2;
      if(!el.contains(r.elementFromPoint(x,y)))return null;
      return {x,y};
    },selector).catch(async error=>{
      const geometry=await run(s=>{
        const r=document.querySelector("#alternate-theme").shadowRoot,el=r.querySelector(s),b=el.getBoundingClientRect();
        const hit=r.elementFromPoint(b.x+b.width/2,b.y+b.height/2);
        const parents=[];
        for(let p=el;p;p=p.parentElement){
          const rect=p.getBoundingClientRect(),style=getComputedStyle(p);
          parents.push([p.className,Math.round(rect.x),Math.round(rect.y),Math.round(rect.width),Math.round(rect.height),
            style.overflowY,style.gridTemplateRows,p.scrollHeight,p.scrollTop]);
        }
        return {parents,hit:hit?.outerHTML.slice(0,140)};
      },selector);
      throw Error("Cannot click "+selector+" "+JSON.stringify(geometry),{cause:error});
    });
    for(const type of ["mousePressed","mouseReleased"])
      await send("Input.dispatchMouseEvent",{type,...coords,button:"left",clickCount:1});
  }
  async function press(key,code){
    for(const type of ["keyDown","keyUp"])
      await send("Input.dispatchKeyEvent",{type,key,code:key,windowsVirtualKeyCode:code});
  }
  async function focus(){
    return run(()=>{
      const el=document.querySelector("#alternate-theme").shadowRoot.activeElement;
      return el?.matches(".scope-drives button")?el.firstChild.textContent.trim():el?.textContent?.trim() || el?.getAttribute("placeholder") || "";
    });
  }
  async function label(expected){
    await until(text=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-location-label]").textContent.endsWith(text),expected);
  }
  await until(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    return r.querySelectorAll('[data-place="pinned"]').length===24 && r.querySelector(".launch-tile-target");
  });
  const topPlaces=()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll('[data-place="pinned"]:not([hidden])')].map(b=>b.textContent.slice(0,2));
  if(process.env.INDEXDESK_PLACES_REOPEN){
    assert.deepEqual(await run(topPlaces),["01","02","04"]);
    console.log("PASS fresh process restores the manually ordered home folders");
    return;
  }
  for(const [width,height] of [[1275,793],[840,600]]){
    await send("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
    await run(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    const metrics=await run(()=>{
      const r=document.querySelector("#alternate-theme").shadowRoot,home=r.querySelector("[data-home]");
      const buttons=[...r.querySelectorAll("[data-place]:not([hidden])")];
      const launcher=r.querySelector(".launch-tile-target").getBoundingClientRect();
      return {visible:buttons.length,top:launcher.top,bottom:launcher.bottom,
        overflow:home.scrollWidth-home.clientWidth,names:buttons.slice(0,3).map(b=>b.textContent.slice(0,2)),
        trayWidth:r.querySelector("[data-home-shortcuts]").clientWidth,firstWidth:buttons[0].getBoundingClientRect().width,hasTitle:buttons[0].title.endsWith(buttons[0].textContent)};
    });
    console.log("Home",width,JSON.stringify(metrics));
    check(metrics.visible===3 && metrics.names.join(",")==="01,02,03","Default places at "+width+": "+metrics.visible);
    check(metrics.firstWidth<=metrics.trayWidth+1 && metrics.hasTitle,"Long folder name at "+width+": "+metrics.firstWidth);
    check(metrics.overflow<=1 && metrics.top>0 && metrics.bottom<=height,"Launcher below fold or horizontal overflow at "+width);
  }
  await point("[data-all-shortcuts]");
  await label("系统入口");
  await point('[data-system-page="computer"]');
  await label("全盘");
  const drives=await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".scope-drives button")].map(n=>n.firstChild.textContent.trim()));
  assert.ok(drives.length);
  await press("ArrowDown",40);
  check(await focus()===drives[0],"Down from search reaches first drive");
  if(drives.length>1){
    await press("ArrowRight",39);
    check(await focus()===drives[1],"Right moves to next drive");
  }
  for(const [i,name] of drives.entries()){
    await point(".scope-drives button:nth-child("+(i+1)+")");
    await label(name);
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-disk-items] .disk-result,[data-disk-items] .scope-notice"));
    if(i%2===0)await press("Escape",27);
    else await point("[data-browser] [data-history-back]");
    await label("全盘");
    check(await focus()===name,"Return to drive "+name);
  }
  await press("Escape",27);
  await label("系统入口");
  check(await focus()==="此电脑","Return to 此电脑");
  for(const id of ["downloads","desktop","documents"]){
    const selector='[data-system-page="'+id+'"]';
    const name=await run(s=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s).textContent,selector);
    await point(selector);
    await label(name);
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-disk-items] .disk-result,[data-disk-items] .scope-notice"));
    await point("[data-browser] [data-history-back]");
    await label("系统入口");
    check(await focus()===name,"Return to "+name);
  }
  await press("Escape",27);
  await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-home]").hidden);
  check((await focus()).includes("系统入口"),"Return to home opener");
  console.log("Navigation observations",JSON.stringify(failures));
  await point("[data-expand-places]");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-place="drive"]:not([hidden])'));
  const clearance=()=>{const r=document.querySelector("#alternate-theme").shadowRoot;
    return r.querySelector(".apps").getBoundingClientRect().top-r.querySelector(".home-shortcuts").getBoundingClientRect().bottom;};
  check(await run(clearance)>=0,"Expanded places overlap launch targets");
  check(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll('[data-place="pinned"]:not([hidden])').length===24),"All pins reachable");
  await point('[data-place="pinned"]:nth-child(24)');
  await label("24-项目交付与协作素材");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-disk-items]").textContent.includes("核对文件.txt")).catch(async error=>{
    const state=await run(()=>{
      const r=document.querySelector("#alternate-theme").shadowRoot;
      return [r.querySelector("[data-disk-status]").textContent,r.querySelector("[data-disk-items]").textContent.slice(0,190)];
    });
    throw Error("File missing from folder: "+JSON.stringify(state),{cause:error});
  });
  await press("Escape",27);
  await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-home]").hidden);
  check((await focus()).startsWith("24-"),"Expanded pin focus on return");
  await point("[data-expand-places]");
  await point("[data-expand-apps]");
  const appGap=await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    return r.querySelector(".week").getBoundingClientRect().top-r.querySelector(".apps").getBoundingClientRect().bottom;
  });
  check(appGap>=0,"Expanded launcher overlaps library overview");
  await point("[data-expand-apps]");
  await point("[data-manage-pins]");
  const up='[data-pin-key] button[aria-label^="上移 04-"]';
  await point(up);
  await until(()=>{
    const rows=[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".pin-manager-row [data-pin-focus] strong")].map(n=>n.textContent.slice(0,2));
    return rows.indexOf("04")+1===rows.indexOf("03");
  });
  await press("Escape",27);
  await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-home]").hidden);
  await until(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll('[data-place="pinned"]:not([hidden])')].map(b=>b.textContent.slice(0,2)).join(",")==="01,02,04");
  assert.deepEqual(failures,[]);
  console.log("PASS 24 folders, two sizes, verified folder contents, expansion, "+drives.length+" distinct disk origins, and three system folder origins");
}
