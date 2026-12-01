import assert from "node:assert/strict";

export async function audit({run,until,click,type,select,key,send}){
  await until(()=>window.themeHost?.core.state.data?.ready);
  if(process.env.INDEXDESK_FILTER_RETURN_ONLY){
    await click('.tabs [data-tab="项目"]');
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-card")?.offsetHeight>0);
    await click('.tabs [data-tab="首页"]');
    await verifyFilteredHistory({run,until,click,type,select,send});
    return;
  }
  async function pressProject(selector,match){
    await until((s,t)=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(s)].some(b=>b.offsetHeight && !b.disabled && (!t || b.textContent.includes(t))),selector,match);
    const [x,y,reachable]=await run((selector,match)=>{
      const r=document.querySelector("#alternate-theme").shadowRoot;
      const button=[...r.querySelectorAll(selector)].find(b=>b.offsetHeight && (!match || b.textContent.includes(match)));
      button.scrollIntoView({block:"nearest"});
      const rect=button.getBoundingClientRect(),x=rect.x+rect.width/2,y=rect.y+rect.height/2;
      return [x,y,button.contains(r.elementFromPoint(x,y))];
    },selector,match);
    assert.ok(reachable,selector);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,x,y,button:"left",clickCount:1});
  }
  async function projectKey(key,code){
    await send("Input.dispatchKeyEvent",{type:key==="Enter"?"keyDown":"rawKeyDown",key,code:key,windowsVirtualKeyCode:code,...(key==="Enter"?{text:"\r"}:{})});
    await send("Input.dispatchKeyEvent",{type:"keyUp",key,code:key,windowsVirtualKeyCode:code});
  }
  async function openMatch(query){
    await type("[data-hsearch]",query);
    await until(q=>window.themeHost.core.state.filters.text===q && [...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-project-matches] button")].some(b=>b.offsetHeight && b.textContent.includes("工坊交付样片") && (q==="工坊交付样片" || b.textContent.includes(q))),query);
    await pressProject("[data-project-matches] button","工坊交付样片");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-dependencies"));
  }
  await openMatch("工坊交付样片");
  const read=()=>run(()=>{
    const root=document.querySelector("#alternate-theme").shadowRoot;
    const group=root.querySelector(".project-dependencies");
    const rows=[...root.querySelectorAll(".project-member")];
    return {open:group.open,support:[...group.querySelectorAll(".project-member-info strong")].map(n=>n.textContent),
      visible:rows.filter(n=>n.querySelector("strong").checkVisibility({contentVisibilityAuto:true}) && n.querySelector("strong").getBoundingClientRect().height>0).map(n=>n.querySelector("strong").textContent),
      image:rows.find(n=>n.querySelector("strong").textContent==="001.png")?.querySelector(".project-evidence").textContent,
      video:rows.find(n=>n.querySelector("strong").textContent==="未命名-017.mp4")?.querySelector(".project-evidence").textContent};
  });
  const first=await read();
  assert.equal(first.open,false);
  assert.deepEqual(first.support,["scene-buffer.bin"]);
  for(const name of ["001.png","未命名-017.mp4","供交付.bin"])assert.ok(first.visible.includes(name),name);
  assert.ok(first.image.includes("预览模型.gltf") && first.video.includes("工坊交付样片.md"));
  await click(".project-dependencies > summary");
  assert.ok((await read()).open);
  async function verifyFolderReturn(name,neighbor,back){
    const opener=await run(name=>{
      const r=document.querySelector("#alternate-theme").shadowRoot;
      const row=[...r.querySelectorAll(".project-member")].find(el=>el.querySelector("strong").textContent===name);
      row.querySelector(".project-evidence").open=true;
      const button=[...row.querySelectorAll("button")].find(b=>b.textContent==="所在文件夹");
      if(!button)return null;
      button.focus();button.scrollIntoView({block:"nearest"});
      const rect=button.getBoundingClientRect();
      return {top:r.querySelector("[data-projects]").scrollTop,path:row.querySelector("strong").title,
        x:rect.x+rect.width/2,y:rect.y+rect.height/2};
    },name);
    assert.ok(opener,"The project member should open its folder inside Bento: "+name);
    if(back==="mouse"){
      for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,x:opener.x,y:opener.y,button:"left",clickCount:1});
    }else{
      await send("Input.dispatchKeyEvent",{type:"keyDown",key:"Enter",code:"Enter",windowsVirtualKeyCode:13,text:"\r"});
      await send("Input.dispatchKeyEvent",{type:"keyUp",key:"Enter",code:"Enter",windowsVirtualKeyCode:13});
    }
    await until(({path,neighbor})=>{
      const r=document.querySelector("#alternate-theme").shadowRoot;
      return r.activeElement?.dataset.item===path && r.activeElement.getAttribute("aria-pressed")==="true" &&
        [...r.querySelectorAll(".disk-result")].some(el=>el.querySelector("b").textContent===neighbor);
    },{path:opener.path,neighbor}).catch(async error=>{
      const state=await run(()=>{
        const r=document.querySelector("#alternate-theme").shadowRoot;
        return {folder:r.querySelector("[data-location-label]").textContent,status:r.querySelector("[data-disk-status]").textContent,
          projectStatus:r.querySelector("#projects-status")?.textContent,focus:r.activeElement?.outerHTML.slice(0,240),
          items:[...r.querySelectorAll(".disk-result")].map(el=>[el.dataset.item,el.getAttribute("aria-pressed")]).slice(0,8)};
      });
      throw new Error(error.message+" "+JSON.stringify(state));
    });
    assert.equal(await run(path=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".disk-result")].filter(el=>el.dataset.item===path).length,opener.path),1);
    if(back==="mouse"){
      const point=await run(()=>{
        const box=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-browser] [data-history-back]").getBoundingClientRect();
        return {x:box.x+box.width/2,y:box.y+box.height/2};
      });
      for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount:1});
    }else for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
    await until(name=>{
      const r=document.querySelector("#alternate-theme").shadowRoot;
      return r.activeElement?.textContent==="所在文件夹" && r.activeElement.closest(".project-member")?.querySelector("strong").textContent===name;
    },name);
    const returned=await run(()=>{
      const r=document.querySelector("#alternate-theme").shadowRoot;
      return {evidence:r.activeElement.closest(".project-member").querySelector(".project-evidence").open,
        group:r.querySelector(".project-dependencies").open,top:r.querySelector("[data-projects]").scrollTop};
    });
    assert.ok(returned.evidence && returned.group && Math.abs(returned.top-opener.top)<4);
  }
  await verifyFolderReturn("001.png","child-only.exe","mouse");
  await verifyFolderReturn("scene-buffer.bin","供交付.bin","keyboard");
  console.log("PASS project folder shows the actual cross-directory asset and its siblings, deduplicates the selected file and restores member action, disclosures and scroll with Back and Escape");
  await key("Escape","Escape");
  await until(()=>{const r=document.querySelector("#alternate-theme").shadowRoot;return r.querySelector("[data-search]").value==="工坊交付样片" &&
    r.activeElement?.matches("[data-project-matches] button") && r.activeElement.textContent.includes("工坊交付样片")});
  await projectKey("Enter",13);
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#projects-all")?.offsetHeight);
  await pressProject("#projects-all");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-card")?.offsetHeight);
  await projectKey("Escape",27);
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.id==="projects-all");
  await pressProject("#projects-back");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.matches("[data-project-matches] button"));
  await click('[data-tab="首页"]');
  await openMatch("scene-buffer.bin");
  await until(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    return r.querySelector(".project-dependencies").open && r.activeElement?.querySelector("strong")?.textContent==="scene-buffer.bin";
  });
  console.log("PASS homepage project search, cross-directory unnamed PNG and MP4 with evidence, folded dependencies, dual-use deliverable stays visible, direct dependency search reveals and focuses the match");
  await click('.tabs [data-tab="首页"]');
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-resume]")?.offsetHeight);
  const recentId=await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-resume]").dataset.resume);
  const resumeSelector=await run(id=>'[data-resume="'+CSS.escape(id)+'"]',recentId);
  // Let a real dashboard response arrive between the two halves of one click.
  await run(()=>{
    const recent=window.projectView.recentVisits;
    const gate=new Promise(resolve=>{window.releaseRecentRefresh=resolve;});
    window.projectView.recentVisits=async()=>{
      const projects=await recent();
      window.receivedRecentProjects=true;
      await gate;
      return projects;
    };
    window.restoreRecentVisits=()=>{window.projectView.recentVisits=recent;};
  });
  await click('.tabs [data-tab="首页"]');
  await until(()=>window.receivedRecentProjects);
  const point=await run(selector=>{
    const root=document.querySelector("#alternate-theme").shadowRoot;
    const button=root.querySelector(selector);
    button.scrollIntoView({block:"nearest"});
    const rect=button.getBoundingClientRect();
    return {x:rect.x+rect.width/2,y:rect.y+rect.height/2};
  },resumeSelector);
  await send("Input.dispatchMouseEvent",{type:"mousePressed",...point,button:"left",clickCount:1});
  await run(async()=>{
    window.restoreRecentVisits();
    window.releaseRecentRefresh();
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
  });
  await send("Input.dispatchMouseEvent",{type:"mouseReleased",...point,button:"left",clickCount:1});
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#projects-all")?.offsetHeight);
  await pressProject("#projects-back");
  await until(id=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.resume===id,recentId);
  console.log("PASS pressing a recent project while a dashboard refresh completes still opens and returns to that project");
  for(const action of ["button","escape"]){
    await pressProject(resumeSelector);
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#projects-all")?.offsetHeight);
    assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-projects] [data-history-back]").offsetHeight),0);
    if(action==="escape")await projectKey("Escape",27);else await pressProject("#projects-back");
    await until(id=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.resume===id,recentId);
  }
  await pressProject(resumeSelector);
  await pressProject("#projects-launch-pin","固定到启动台");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#projects-launch-pin").textContent==="取消固定");
  await pressProject("#projects-back");
  const identity=await run(id=>CSS.escape("project:"+id),recentId);
  const launcher='[data-launch-entry="'+identity+'"] .launch-tile-target';
  await until(s=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s)?.offsetHeight,launcher);
  await pressProject(launcher);
  await pressProject("#projects-back");
  await until(s=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.matches(s),launcher);
  await pressProject("[data-manage-pins]");
  const manager='[data-pin-key="'+identity+'"] [data-pin-focus]';
  await pressProject(manager);
  await projectKey("Escape",27);
  await until(s=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.matches(s),manager);
  await pressProject(manager);
  await pressProject("#projects-launch-pin","取消固定");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#projects-launch-pin").textContent==="固定到启动台");
  await click('.tabs [data-tab="首页"]');
  console.log("PASS direct project returns to home or search in one step with the same focus; all projects is a separate round trip");
  await click('.tabs [data-tab="项目"]');
  await type("#projects-search","往返验收");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".project-card").length===42);
  const fromList=await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    const page=r.querySelector("[data-projects]"),card=r.querySelectorAll(".project-card")[37];
    card.scrollIntoView({block:"center"});card.focus({preventScroll:true});
    const origin={name:card.querySelector("strong").textContent,scroll:page.scrollTop};
    card.click();
    return origin;
  });
  assert.ok(fromList.scroll>100,"Fixture must scroll before opening the project");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-member [data-member-folder]"));
  await click(".project-member [data-member-folder]");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.matches(".disk-result"));
  await key("Escape","Escape");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.matches("[data-member-folder]"));
  await click("#projects-back");
  await until(name=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    return r.activeElement?.matches(".project-card") && r.activeElement.querySelector("strong").textContent===name;
  },fromList.name);
  const returnedList=await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    return {filter:r.querySelector("#projects-search").value,scroll:r.querySelector("[data-projects]").scrollTop};
  });
  assert.equal(returnedList.filter,"往返验收");
  assert.ok(Math.abs(returnedList.scroll-fromList.scroll)<4);
  console.log("PASS filtered 42-project list retains the 38th project, exact keyboard focus and scroll after browsing a member folder");
  await click('.tabs [data-tab="首页"]');
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-place="pinned"]'));
  const places=await run(async()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,api=window.themeHost.core.api();
    return {drives:r.querySelectorAll('[data-place="drive"]').length,expected:(await api.storage_volumes()).length,
      first:r.querySelector("[data-home-shortcuts] button").dataset.place,system:r.querySelector(".top .system-entry")!==null};
  });
  assert.equal(places.drives,places.expected);
  assert.equal(places.first,"pinned");
  assert.equal(places.system,false);
  await click("[data-all-shortcuts]");
  assert.deepEqual(await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-disk-items] .scope-heading")].map(n=>n.textContent)),["常用位置","文件管理","系统设置","系统操作"]);
  await key("Enter","Enter");
  assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement.matches("[data-system-page]")));
  await click("[data-browser] [data-history-back]");
  await click('[data-place="pinned"]');
  const folderCard='.disk-result[data-item$="原片"]';
  await until(sel=>document.querySelector("#alternate-theme").shadowRoot.querySelector(sel),folderCard);
  const listed=()=>run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".disk-result-name b")].map(n=>n.textContent));
  const rootFiles=await listed();
  assert.ok(rootFiles.includes("安装包验收.msi") && !rootFiles.includes("child-only.exe"));
  await click(folderCard);await click('[data-selection] [data-result-action="open"]');
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-location-label]").textContent.endsWith("原片"));
  await until(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".disk-result-name b")].some(n=>n.textContent==="child-only.exe"));
  await click("[data-browser] [data-history-back]");
  await until(sel=>document.querySelector("#alternate-theme").shadowRoot.querySelector(sel),folderCard);
  assert.deepEqual(await listed(),rootFiles);
  assert.ok(await run(sel=>{const r=document.querySelector("#alternate-theme").shadowRoot;
    return r.activeElement?.matches(sel) && r.querySelector(sel).getAttribute("aria-pressed")==="true";
  },folderCard),"Returning from the child folder restores the selected folder and keyboard focus");
  await type("[data-search]","安");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".disk-result").length===1);
  assert.deepEqual(await listed(),["安装包验收.msi"]);
  await key("Escape","Escape");
  await until(sel=>document.querySelector("#alternate-theme").shadowRoot.querySelector(sel),folderCard);
  console.log("PASS pinned and mounted locations, system groups, immediate children from Everything, installers and executables, nested browsing, one-character filter and return");
  await verifyFilteredHistory({run,until,click,type,select,send});
}

async function verifyFilteredHistory({run,until,click,type,select,send}){
  async function press(selector,whileDown){
    const point=await until(async sel=>{
      const root=document.querySelector("#alternate-theme").shadowRoot,el=root.querySelector(sel);
      if(!el?.getClientRects().length)return null;
      el.scrollIntoView({block:"nearest"});
      const before=el.getBoundingClientRect();
      await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
      const after=el.getBoundingClientRect(),x=after.x+after.width*.35,y=after.y+after.height*.5;
      if(Math.abs(before.y-after.y)>1 || Math.abs(before.x-after.x)>1 || !el.contains(root.elementFromPoint(x,y)))return null;
      window.filterPressReached=false;
      root.addEventListener("pointerdown",event=>{window.filterPressReached=event.composedPath().includes(el);},{capture:true,once:true});
      return {x,y};
    },selector);
    await send("Input.dispatchMouseEvent",{type:"mousePressed",...point,button:"left",buttons:1,clickCount:1});
    if(whileDown)await whileDown();
    await send("Input.dispatchMouseEvent",{type:"mouseReleased",...point,button:"left",clickCount:1});
    assert.ok(await run(()=>window.filterPressReached),"Pointer missed "+selector);
  }
  async function escape(){
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  }
  const imageTile='[data-tiles] [data-view="图片"]';
  await press('.tabs [data-tab="首页"]');
  await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-home]").hidden);
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-recent-list]").checkVisibility());
  await press(imageTile);
  await until(()=>window.themeHost.core.state.view.category==="图片" &&
    !document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-browser]").hidden &&
    document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-format] option[value=png]"));
  await select("[data-format]","png");
  await until(()=>window.themeHost.core.state.result?.count===196 && window.themeHost.core.state.filters.extension==="png");
  for(const size of [120,180]){
    await run(()=>{const list=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items]");list.scrollTop=list.scrollHeight;});
    await until(size=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-items] [data-item]").length>=size,size);
  }
  const chosen=await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,list=r.querySelector("[data-items]"),cards=list.querySelectorAll("[data-item]");
    cards[121].scrollIntoView({block:"center"});
    return '[data-items] [data-item="'+CSS.escape(cards[121].dataset.item)+'"]';
  });
  await press(chosen);
  const read=()=>run(sel=>{
    const r=document.querySelector("#alternate-theme").shadowRoot,list=r.querySelector("[data-items]"),target=r.querySelector(sel);
    return {category:window.themeHost.core.state.view.category,format:r.querySelector("[data-format]").value,
      query:r.querySelector("[data-search]").value,count:window.themeHost.core.state.result.count,
      offset:target?target.getBoundingClientRect().top-list.getBoundingClientRect().top:null,
      selected:target?.getAttribute("aria-pressed"),strip:!r.querySelector("[data-selection]").hidden,
      focus:r.activeElement?.getAttribute("data-tab") || r.activeElement?.getAttribute("data-view") || r.activeElement?.tagName};
  },chosen);
  const before=await read();
  assert.ok(before.selected==="true" && before.strip && before.offset>=0 && before.format==="png");
  const defects=[];
  async function verifyBack(route){
    await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-browser]").hidden &&
      window.themeHost.core.state.filters.extension==="png" && window.themeHost.core.state.result.count===196);
    const actual=await read();
    if(actual.category!=="图片" || actual.query || actual.offset===null || Math.abs(actual.offset-before.offset)>3 ||
      actual.selected!=="true" || !actual.strip)defects.push({route,before,actual});
    return actual;
  }
  await run(()=>{
    const api=window.pywebview.api,records=api.list_projects,queue=api.project_review_queue;
    const hold=new Promise(done=>window.releaseProjectList=done);
    window.projectRowsRead=window.projectQueueRead=false;
    api.list_projects=async(...args)=>{
      api.list_projects=records;
      const result=await records(...args);window.projectRowsRead=true;await hold;return result;
    };
    api.project_review_queue=async(...args)=>{
      api.project_review_queue=queue;
      const result=await queue(...args);window.projectQueueRead=true;return result;
    };
  });
  await press('.tabs [data-tab="项目"]');
  await until(()=>window.projectRowsRead && window.projectQueueRead &&
    document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-card")?.offsetHeight>0);
  const projectId=await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-card").dataset.projectId);
  await press(".project-card",()=>run(async()=>{
    window.releaseProjectList();await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
  }));
  await until(id=>window.projectView.location().project?.id===id &&
    [...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".project-member")].some(el=>el.offsetHeight>0),projectId);
  await escape();
  await until(()=>!window.projectView.location().project && document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-card")?.offsetHeight>0);
  await escape();
  const afterProject=await verifyBack("文件 → 项目详情 → 项目列表 → 文件");
  if(afterProject.focus!=="项目")defects.push({route:"项目入口焦点",actual:afterProject.focus});
  await type("[data-search]","镜头-003");
  await until(()=>window.themeHost.core.state.result.count===1 && window.themeHost.core.state.filters.text==="镜头-003");
  await type("[data-search]","");
  await verifyBack("文件 → 输入 → 清空");
  await press('.tabs [data-tab="应用"]');
  await until(()=>window.themeHost.core.state.view.kind==="应用" && window.themeHost.core.state.result.count>0);
  await escape();
  await verifyBack("文件 → 应用 → Esc");
  const distant=await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    const el=r.querySelector("[data-items] [data-item]");
    el.focus();el.click();return el.dataset.item;
  });
  // Leave the selected item far above the viewport, then change queries twice.
  for(let pass=0;pass<2;pass++){
    await run(()=>{const list=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items]");list.scrollTop=list.scrollHeight;});
    await until(()=>window.themeHost.streamLast===3);
  }
  await press("[data-selection] [data-dismiss]");
  for(const query of ["镜头-008","镜头-009"]){
    await type("[data-search]",query);
    await until(q=>window.themeHost.core.state.filters.text===q && window.themeHost.core.state.result.count===1,query);
    await escape();
    await until(()=>window.themeHost.core.state.result.count===196);
    await until(k=>window.themeHost.core.state.selected?.key===k,distant);
    assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-selection]").hidden));
  }
  for(let step=0;step<4 && await run(()=>window.themeHost.streamFirst>0);step++){
    const first=await run(()=>{
      const list=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items]");
      list.scrollTop=0;return window.themeHost.streamFirst;
    });
    await until(f=>window.themeHost.streamFirst<f,first);
  }
  assert.ok(await run(k=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    return r.querySelector('[data-items] [data-item="'+CSS.escape(k)+'"]')?.getAttribute("aria-pressed")==="true";
  },distant),"A selected file must still be marked when its batch reappears");
  // Return to a later batch, then keep using the keyboard while earlier rows are prepended.
  await run(()=>{const list=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items]");list.scrollTop=list.scrollHeight;});
  await type("[data-search]","镜头-017");
  await until(()=>window.themeHost.core.state.result.count===1);
  await escape();
  await until(()=>window.themeHost.streamFirst>0 && window.themeHost.core.state.result.count===196);
  const rolling=await run(()=>{
    const list=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-items]"),tile=list.querySelector("[data-item]");
    tile.focus({preventScroll:true});list.scrollTop=0;
    return {key:tile.dataset.item,page:window.themeHost.streamFirst};
  });
  await until(page=>window.themeHost.streamFirst<page,rolling.page);
  assert.ok(await run(k=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.item===k,rolling.key),
    "Loading the previous batch must preserve keyboard focus");
  await escape();
  await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-home]").hidden);
  const homeFocus=await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.view);
  if(homeFocus!=="图片")defects.push({route:"首页图片入口焦点",actual:homeFocus});
  assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-selection]").hidden && !window.themeHost.core.state.selected));
  assert.deepEqual(defects,[],"Filtered browsing must restore the file, selection controls, visual row and originating controls");
  console.log("PASS 196 PNG files: filtered results, distant selections, dismissed actions, keyboard focus on backscroll and home tile focus survive repeated navigation");
}
