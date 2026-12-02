import assert from "node:assert/strict";

export async function audit({run,until,click,send,overview,capture,reopen}){
  const size=(width,height)=>send("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
  const organizer=()=>until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-main:not([hidden]) .org-card")!==null);
  await size(1320,820);
  await organizer();
  await until(async()=>{const job=await window.pywebview.api.job();return job.status==="done" && job.appsReady &&
    !document.querySelector("#alternate-theme").shadowRoot.querySelector(".top [data-action=refresh]").disabled;});
  assert.equal(await run(async()=>(await window.pywebview.api.preferences()).theme),"timeline");
  assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-status").textContent.includes("本机目录")));
  assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-project")?.textContent.includes("春季画册")));
  await capture("02-organizer-home",1320,820);
  await click(".org-card footer button");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-drawer[open] .org-file")!==null);
  await click(".org-file input");
  assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-drawer footer small").innerText.includes("已选 1")));
  await capture("03-organizer-drawer",1320,820);
  await click(".org-drawer header button");
  await overview();
  await until(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,apps=r.querySelector(".apps");
    return !window.themeHost.core.state.data.ready && apps.querySelectorAll("[data-launch-entry]").length>10 &&
      getComputedStyle(apps).opacity==="1" && apps.querySelector(".app-tile i.has-image") &&
      apps.querySelector(".more-tile")?.getBoundingClientRect().bottom<=innerHeight;
  });
  await capture("01-empty-overview",1320,820);
  await size(650,480);
  await capture("04-narrow",650,480);
  await click("[data-organizer-entry]");
  await organizer();
  await size(647,388);
  assert.ok(await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,screen=r.querySelector(".org-screen");
    screen.scrollTop=screen.scrollHeight;
    const p=r.querySelector(".org-project").getBoundingClientRect(),b=screen.getBoundingClientRect();
    return screen.scrollTop>0 && p.top>=b.top && p.bottom<=b.bottom && !document.scrollingElement.scrollTop;
  }));
  await overview();
  await click("[data-organizer-entry]");
  await organizer();
  await overview();
  reopen();
  await organizer();
  assert.ok(!await run(()=>window.themeHost.summoned));
  await overview();
  reopen("--launcher");
  await until(()=>window.themeHost.active==="timeline" && window.themeHost.summoned===true);
  reopen();
  await organizer();
  await overview();
  console.log("PASS ordinary launch and reuse from overview, saved-theme hotkey route, local inbox fallback and modal details");

  // Supply a deterministic dashboard at the API boundary, using production render and event handlers.
  await run(()=>{
    window.fixtureNames=["日程表","工作笔记","配色工具","看图","录音工作室","素材浏览器","字幕编辑器","音频剪辑","图像标注","排版助手","文件比较","像素画板","待办清单","音乐播放器"];
    window.layoutApps=[];
    window.pywebview.api.dashboard=async()=>({apps:window.layoutApps,pins:[],links:[],recentApps:[],recent:[],totals:[],activity:[]});
    window.layoutLaunches=[];
    window.pywebview.api.open_item=async key=>window.layoutLaunches.push(key);
  });
  async function fixture(ready,count){
    await run((ready,count)=>{
      const host=window.themeHost,s=host.core.state;
      window.layoutApps=Array.from({length:count},(_,i)=>{
        const name=window.fixtureNames[i]||("样本应用 "+i);
        return {key:"app:fixture"+i,name,path:"C:\\Fixture\\"+name+".exe",category:"实用工具",kind:"应用",extension:"exe"};
      });
      s.data={...s.data,ready,everythingConnected:ready,appsReady:true,groups:[{kind:"应用",name:"实用工具",count}]};
      host.event("summary");
    },ready,count);
    await until(n=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-launch-entry]").length===n,count);
  }
  for(const [width,height] of [[1280,800],[1322,823],[900,600],[899,600],[647,388],[650,480],[1320,820]]){
    await size(width,height);
    for(const count of [0,14]){
      await fixture(false,count);
      const metrics=await run(()=>{
        const r=document.querySelector("#alternate-theme").shadowRoot,g=r.querySelector("[data-home]");
        const css=getComputedStyle(g);
        const cards=[...g.children].filter(n=>n.getClientRects().length).map(n=>{
          const {x,y,width,height}=n.getBoundingClientRect();
          return {name:getComputedStyle(n).gridArea.split(" / ")[0],x,y,width,height};
        });
        return {areas:css.gridTemplateAreas,cols:css.gridTemplateColumns.split(" ").length,rows:css.gridTemplateRows.split(" ").length,cards};
      });
      const wide=width>=900;
      const order=wide?["search","setup","shortcuts",...(count?["apps"]:[])]:["search","setup",...(count?["apps"]:[]),"shortcuts"];
      assert.equal(metrics.cols,wide?2:1,JSON.stringify({width,count,metrics}));
      assert.equal(metrics.rows,order.length-(wide?1:0));
      const cards=metrics.cards.sort((a,b)=>a.y-b.y||a.x-b.x);
      assert.deepEqual(cards.map(c=>c.name),order);
      if(wide){
        assert.equal(cards[1].y,cards[2].y);
        assert.ok(cards[0].width>=cards[1].width+cards[2].width);
        if(count)assert.equal(cards[3].width,cards[0].width);
      }
      for(const [i,a] of cards.entries())for(const b of cards.slice(i+1)){
        assert.ok(a.x+a.width<=b.x+1 || b.x+b.width<=a.x+1 || a.y+a.height<=b.y+1 || b.y+b.height<=a.y+1,JSON.stringify({width,cards}));
      }
      await click("[data-hero-input] input");
      assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement.matches("[data-search]")));
    }
    if(width<=650){
      await click('.tabs [data-tab="文件"]');
      // Observe genuine clicks and suppress side effects of refresh/settings only for this hit test.
      for(const action of ["refresh","theme","settings"]){
        const selector='.top [data-action="'+action+'"]';
        await run(s=>{const el=document.querySelector("#alternate-theme").shadowRoot.querySelector(s);
          window.hitAction=null;el.addEventListener("click",e=>{window.hitAction=e.isTrusted&&el.dataset.action;e.stopImmediatePropagation();},{capture:true,once:true});},selector);
        await click(selector);
        assert.equal(await run(()=>window.hitAction),action);
      }
      await click("[data-organizer-entry]");await organizer();await overview();
    }
  }
  console.log("PASS 14 empty-overview grids, no implicit tracks or overlaps, trusted search and narrow toolbar clicks");
  await send("Emulation.clearDeviceMetricsOverride");
  await until(()=>typeof window.pywebview.api.audit_zoom==="function");
  const originalDpr=await run(()=>devicePixelRatio);
  let cases=0;
  for(const zoom of [1,1.25,1.5]){
    await run(z=>window.pywebview.api.audit_zoom(z),zoom);
    await until(r=>Math.abs(devicePixelRatio-r)<0.02,originalDpr*zoom);
    for(const ready of [false,true])for(const count of [1,9,10,14]){
      await fixture(ready,count);
      for(const expanded of count>9?[false,true]:[false]){
        const geom=await run(()=>{
          const r=document.querySelector("#alternate-theme").shadowRoot,g=r.querySelector(".ag");
          const tiles=[...g.querySelectorAll(".app-tile:not([hidden])")];
          const more=r.querySelector("[data-expand-apps]");
          const bounds=n=>n.getBoundingClientRect();
          const within=(a,b)=>a.top>=b.top-1&&a.bottom<=b.bottom+1&&a.left>=b.left-1&&a.right<=b.right+1;
          const contentFits=el=>{const text=document.createRange();text.selectNodeContents(el);return [...text.getClientRects()].every(t=>within(t,bounds(el)));};
          const complete=within(bounds(g),bounds(g.closest(".apps"))) && tiles.every(tile=>{
            const target=tile.querySelector("button"),icon=target.querySelector("i"),label=target.querySelector("strong");
            return icon.offsetWidth>0 && icon.offsetHeight>0 && label.offsetHeight>0 &&
              within(bounds(tile),bounds(g)) && within(bounds(icon),bounds(tile)) && within(bounds(label),bounds(tile)) && contentFits(label);
          });
          return {count:tiles.length,overflow:g.scrollHeight-g.clientHeight,style:getComputedStyle(g).overflowY,
            expanded:g.classList.contains("expanded"),complete,moreText:more.innerText,moreFits:more.hidden||contentFits(more)};
        });
        assert.deepEqual([geom.count,geom.expanded],[expanded?count:Math.min(9,count),expanded]);
        assert.ok(geom.complete && geom.moreFits && geom.overflow<=1 && !["auto","scroll"].includes(geom.style),JSON.stringify({ready,count,zoom,geom}));
        for(const i of [0,geom.count-1]){
          const old=await run(()=>window.layoutLaunches.length);
          await click('[data-launch-entry="app:fixture'+i+'"] .launch-tile-target');
          await until((length,key)=>window.layoutLaunches.length===length+1 && window.layoutLaunches.at(-1)===key,old,"app:fixture"+i);
        }
        if(count>9){
          assert.equal(geom.moreText,expanded?"收起启动台":"展开其余 "+(count-9)+" 项");
          if(expanded)assert.ok(await run(()=>{
            const r=document.querySelector("#alternate-theme").shadowRoot,home=r.querySelector("[data-home]");
            home.scrollTop=home.scrollHeight;
            return (home.scrollHeight<=home.clientHeight+1 || home.scrollTop>0) && r.querySelector(".ag").scrollTop===0;
          }));
          await click("[data-expand-apps]");
          await until(value=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".ag").classList.contains("expanded")===value,!expanded);
          assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement.matches("[data-expand-apps]")));
        }
        cases++;
      }
    }
  }
  console.log("PASS "+cases+" launcher states at native WebView2 zoom 100%, 125%, 150%");
}
