/* Proposals authorize mutations by ID. All paths in the inspection pane are display values. */
window.mountInboxOrganizer = function(root, c, openProject, openOverview) {
  const host = root.querySelector("[data-organizer]");
  const nav = document.createElement("div");
  nav.className = "desk-nav";
  host.before(nav);
  const life = new AbortController(), api = () => c.api(), esc = c.safe;
  const friendlyPath=c.friendlyPath||String;
  const sources = {desktop:"桌面", downloads:"下载", documents:"文档", pictures:"图片", custom:"自定义目录"};
  const symbols = {项目:"folder",截图:"grid",图片:"image",文档:"files",压缩包:"folder",安装包:"apps",音视频:"music",其他:"files"};
  const tones = {项目:"mint",截图:"lemon",图片:"sky",文档:"lavender",压缩包:"peach",安装包:"coral",音视频:"mint"};
  let source="desktop", grouping="project", projectScope=null, days=0, snap, route="", history=false, busy=false, visible=false, message="";
  let batches=[];
  const excluded=new Set(), recycleGroups=new Set();
  let observer, completed, navigationLocked=false, targetsReady=false;
  const size = n => n<1024 ? n+" B" : n<1048576 ? (n/1024).toFixed(1)+" KB" : (n/1048576).toFixed(1)+" MB";
  const btn = (action,label,cls="tiny-btn",extra="") => `<button type="button" class="${cls}" data-do="${action}" ${extra}>${label}</button>`;
  const swatch = g => `<span class="swatch-icon tone-${tones[g.category]||"peach"}">${c.icon(symbols[g.category])}</span>`;
  const current = () => snap?.proposals.find(g=>g.route===route);
  const pageBatch = () => batches.find(b=>b.undoable && (completed ? b.id===completed.id : !projectScope));
  function undoBatch(action, id){
    const blocker='dialog[open], [role="menu"]:not([hidden]), :popover-open, details[open] > .drop';
    if(!visible || !host.checkVisibility() || [document,root].some(scope=>
      [...scope.querySelectorAll(blocker)].some(el=>el.checkVisibility())))return null;
    return action==="last" ? pageBatch() : history && batches.find(b=>b.id===id && b.undoable);
  }
  const eligible = (g,f) => !recycleGroups.has(g.id)||f.canRecycle;
  const chosen = g => g.items.filter(f=>eligible(g,f)&&!excluded.has(f.path));
  const targetPath = (f,g) => recycleGroups.has(g.id)?"Windows 回收站":f.target||"留在原位";
  function navigation(){
    const cfg=snap?.config||{};
    nav.innerHTML=`<b>整理预览</b>${Object.entries(sources).map(([k,v])=>btn(k,v,"",`aria-pressed="${source===k}"`)).join("")}
      <select aria-label="分组方式" data-option="grouping"><option value="project">按项目分组</option><option value="type">按类型分组</option></select>
      <select aria-label="整理范围" data-option="days"><option value="0">全部文件</option><option value="7">7天未动</option></select>
      ${btn("archive","归档根目录","","title=\""+esc(cfg.archive||"")+"\"")}
      <select aria-label="归档层级" data-option="layout"><option value="flat">扁平分类</option><option value="month">分类 + 年月</option></select>
      ${btn("history",history?"返回整理台":"撤销记录","push")}${btn("overview","文件库概览","")}`;
    nav.querySelector("[data-option=grouping]").value=grouping;
    nav.querySelector("[data-option=days]").value=days;
    nav.querySelector("[data-option=layout]").value=cfg.layout||"flat";
  }
  function groupRow(g){
    return `<div class="cat-row ${g.route===route?"selected":""}"><input type="checkbox" data-group="${g.id}" aria-label="勾选整组 ${esc(g.category==="项目"?g.title:g.route)}">
      <button class="cat-row-left" data-do="group" data-id="${g.id}">${swatch(g)}<span class="cat-row-info"><span class="cat-row-name">${esc(g.title)}</span><span class="cat-row-dest">${esc(g.route)}${recycleGroups.has(g.id)?" · 回收站":""}</span></span></button>
      <span class="cat-row-right"><b class="cat-row-count"></b><small class="cat-row-size"></small></span></div>`;
  }
  function fileRow(f,gallery,g){
    const available=eligible(g,f);
    const check=`<input type="checkbox" class="${gallery?"gal-check":""}" data-file="${f.id}" aria-label="选择 ${esc(f.name)}" ${available?(excluded.has(f.path)?"":"checked"):"disabled"}>`;
    const target=targetPath(f,g);
    const line=(key,path)=>`<span data-${key}-path="${f.id}" title="${esc(path)}">${esc(friendlyPath(path))}</span>`;
    const paths=`<span class="proposal-paths">${line("source",f.path)}<b aria-label="移至">→</b>${line("target",target)}</span>`;
    if(gallery)return `<label class="gal-card"><span class="gal-thumb" data-thumb="${f.id}"><span>暂无预览</span>${check}</span><span class="gal-meta"><span class="gal-name" title="${esc(f.name)}">${esc(f.name)}</span>${paths}<span class="gal-size">${size(f.size)}</span></span></label>`;
    const ext=f.name.includes(".")?f.name.split(".").pop().slice(0,8).toUpperCase():"文件";
    return `<label class="file-row">${check}<span class="ext-badge">${esc(ext)}</span><span class="file-main"><span class="file-title" title="${esc(f.name)}">${esc(f.name)}</span>${paths}${available?"":'<span class="file-sub">等待期内 · 保留原位</span>'}</span><span class="file-size">${size(f.size)}</span></label>`;
  }
  function inspection(g){
    const gallery=["图片","截图"].includes(g.category), bin=recycleGroups.has(g.id);
    return `<section class="right-panel"><div class="right-head"><div class="right-head-left">${swatch(g)}<div><div class="right-title">${esc(g.title)}</div><div class="right-sub">${g.count} 个文件 · ${size(g.bytes)}</div></div></div>
      <div class="right-head-actions">${g.category==="安装包"?btn("recycle",bin?"切换为归档":"切换为回收站"):""}${btn("all","全选")}${btn("invert","反选")}</div></div>
      <div class="dest-strip"><div><small>目标文件夹</small><div class="dest-code">${bin?"Windows 回收站":esc(g.dest)}</div></div>
      ${bin?"":`<div class="desk-actions">${btn("destination","改目录")}${btn("open","打开文件夹")}</div>`}</div>
      <div class="right-body"><div class="${gallery?"gallery-grid":"file-list"}">${g.items.map(f=>fileRow(f,gallery,g)).join("")}</div></div>
      <footer class="right-foot">${g.category==="安装包"?`<b>默认归档</b><span>本组切换并确认后回收 · 等待 ${snap.config.installerDays} 天</span>`:"<b>零覆盖 · 重名自动改名</b><span>保护系统与工程黑名单目录</span>"}<span>事务留痕 · 可撤销</span></footer></section>`;
  }
  function sync(){
    let count=0, bytes=0, recycling=0;
    for(const g of snap.proposals){
      const selected=chosen(g), available=g.items.filter(f=>eligible(g,f)).length;
      const groupBytes=selected.reduce((n,f)=>n+f.size,0);
      count+=selected.length; bytes+=groupBytes;
      if(recycleGroups.has(g.id))recycling+=selected.length;
      const box=host.querySelector('[data-group="'+g.id+'"]');
      box.disabled=!available;box.checked=available>0&&selected.length===available;box.indeterminate=selected.length>0&&!box.checked;
      box.parentElement.querySelector(".cat-row-count").textContent=selected.length+" 项";
      box.parentElement.querySelector(".cat-row-size").textContent=size(groupBytes);
    }
    host.querySelector("[data-count]").textContent=count;
    host.querySelector(".sum-size").textContent=size(bytes);
    const apply=host.querySelector('[data-do="apply"]');
    apply.disabled=!count || !targetsReady;
    apply.textContent=recycling?`整理选中 · 含回收 ${recycling} 项`:"一键整理选中";
  }
  function categoryButtons(batch){
    return (batch?.destinations||[]).map(path=>btn("openCategory","打开 "+esc(friendlyPath(path)),"tiny-btn",
      `data-path="${esc(path)}" data-batch="${esc(batch.id)}" title="${esc(path)}"`)).join("");
  }
  function records(){
    return `<div class="full-pane"><section class="history-card"><h2>撤销记录</h2>${batches.map(b=>`<article class="hist-row"><div><b>${esc(b.title)}</b><div>${new Date(b.created*1000).toLocaleString()} · ${b.count} 项 · 已完成 ${b.done} · 已撤销 ${b.undone}</div>${b.issues.map(i=>`<small>${esc(i.path)} · ${esc(i.detail)}</small>`).join("<br>")}${categoryButtons(b)}</div>${btn("undo","整批撤销","btn-undo",`data-id="${b.id}" ${undoBatch("undo",b.id)?"":"disabled"}`)}</article>`).join("")||"<p>暂无整理记录</p>"}</section></div>`;
  }
  function empty(){
    const batch=undoBatch("last");
    return `<div class="full-pane"><section class="zen-card"><div class="zen-badge">${snap.notices.length?"…":"✓"}</div><h2>${completed?"整理完成":snap.notices.length?"整理目录暂不可用":projectScope?"此目录没有该项目的待整理文件":sources[source]+"已清爽"}</h2>
      <p>${completed?"已处理 "+completed.done+" 个文件，事务已保存在本机。":batch?"上次整理已处理 "+batch.done+" 项，事务已保存在本机。":"当前范围没有待整理文件。"}</p><div class="zen-actions">
      ${btn("last","一键撤销刚才整理","btn-undo",batch?"":"disabled")}${btn("openRoot","打开归档文件夹","btn-undo")}${categoryButtons(completed||batch)}</div>
      <div class="desk-actions">${btn("refresh",snap.proposedFiles?"继续检查剩余 "+snap.proposedFiles+" 项":"重新扫描")}${btn("projects","项目关键词")}</div></section></div>`;
  }
  function paint(){
    observer?.disconnect();
    navigation();
    if(history){host.innerHTML=(message?'<p class="notice">'+esc(message)+'</p>':"")+records();return;}
    if(!snap){host.innerHTML='<p class="notice">'+esc(message||"正在读取本地目录…")+"</p>";return;}
    const g=current()||snap.proposals[0];
    if(g)route=g.route;
    const notes=[message,...snap.notices].filter(Boolean);
    host.innerHTML=(projectScope?`<div class="notice">项目 · ${esc(projectScope.title)} ${btn("clearProject","显示所有项目")}</div>`:"")+(notes.length?`<div class="notice" role="status">${esc(notes.join(" · "))}</div>`:"")+
      (completed||!g?empty():`<div class="stage"><aside class="left-col"><section class="summary-card"><div class="sum-top"><div class="sum-big"><b data-count></b><span>个文件已选</span></div><span class="sum-size"></span></div>
      ${btn("apply","一键整理选中","btn-primary")}</section><section class="cat-stack-card"><div class="stack-label"><span>分类与项目 · ${snap.proposals.length}</span><div class="desk-actions">${btn("projects","项目关键词")}${btn("refresh","扫描")}</div></div>
      ${snap.proposals.map(groupRow).join("")}</section></aside>${inspection(g)}</div>`);
    if(!g||completed)return;
    sync();
    observer=new IntersectionObserver(entries=>{
      for(const e of entries)if(e.isIntersecting){
        const tile=e.target;observer.unobserve(tile);
        api().organizer_thumbnail(g.id,tile.dataset.thumb).then(pic=>{
          if(tile.isConnected&&pic?.src){const img=new Image();img.alt="";img.src=pic.src;tile.prepend(img);tile.querySelector("span").hidden=true;}
        }).catch(()=>{});
      }
    },{root:host.querySelector(".right-body")});
    host.querySelectorAll("[data-thumb]").forEach(el=>observer.observe(el));
  }
  function targetSelection(){
    const selection={};
    for(const group of snap.proposals){
      if(!recycleGroups.has(group.id))selection[group.id]=chosen(group).map(f=>f.id);
    }
    return selection;
  }
  async function updateTargets(selection=targetSelection()){
    targetsReady=false;
    const targets=await api().organizer_targets(selection);
    for(const group of snap.proposals){
      for(const file of group.items)file.target=targets[file.id]||"";
    }
    targetsReady=true;
  }
  async function selectionChanged(){
    await updateTargets();
    paint();
  }
  let pendingFileSelection=false;
  async function syncFileTargets(){
    do{
      pendingFileSelection=false;
      const selection=targetSelection();
      try{
        await updateTargets(selection);
      }catch(error){
        if(!pendingFileSelection && JSON.stringify(selection)===JSON.stringify(targetSelection()))throw error;
        pendingFileSelection=true;
      }
    }while(pendingFileSelection);
    const group=current();
    const paths=new Map(group.items.map(f=>[f.id,targetPath(f,group)]));
    for(const label of host.querySelectorAll("[data-target-path]")){
      const path=paths.get(label.dataset.targetPath);
      if(label.title!==path){
        label.title=path;
        label.textContent=friendlyPath(path);
      }
    }
    sync();
  }
  async function scan(){
    recycleGroups.clear();
    snap=null;
    const requestedGrouping=grouping;
    const result=await api().organizer_workspace(source,days,requestedGrouping);
    if(visible && requestedGrouping!==grouping)return scan();
    snap=result;
    if(projectScope){
      snap.proposals=snap.proposals.filter(g=>g.category==="项目" && (g.items.some(f=>f.project_id===projectScope.id)));
      snap.proposedFiles=snap.proposals.reduce((n,g)=>n+g.count,0);
    }
    targetsReady=true;
    if((projectScope || excluded.size) && snap.proposals.length)await updateTargets();
    batches=snap.history;
    paint();
  }
  async function save(values){
    await api().organizer_config({...snap?.config||await api().organizer_config(),...values});
    await scan();
  }
  function editProjects(){
    const dialog=document.createElement("dialog");
    dialog.innerHTML='<h2>项目关键词</h2><label>每行一个项目，格式为「项目名：关键词，关键词」<textarea rows="7"></textarea></label><div class="desk-actions">'+btn("saveProjects","保存","btn-undo")+btn("cancel","取消")+'</div>';
    host.append(dialog);
    dialog.querySelector("textarea").value=Object.entries(snap.config.projectKeywords).map(([k,v])=>k+"："+v.join("，")).join("\n");
    dialog.onclose=()=>dialog.remove();
    dialog.showModal();
  }
  async function act(action, el){
    const g=current(), cfg=snap?.config;
    if(action==="openCategory"){await api().organizer_open_destination(el.dataset.path,el.dataset.batch);return;}
    if(!["last","openRoot","history","overview"].includes(action))completed=null;
    if(action==="clearProject")projectScope=null;
    if(action==="grouping"){grouping=el.value;projectScope=null;route="";}
    if(action==="overview"){openOverview();return;}
    if(action==="history"){
      history=!history;
      if(history){batches=await api().organizer_history();paint();}
      else await scan();
      return;
    }
    if(action==="group"){route=snap.proposals.find(v=>v.id===el.dataset.id).route;paint();return;}
    if(action==="projects"){editProjects();return;}
    if(action==="cancel"){el.closest("dialog").close();return;}
    if(action==="saveProjects"){
      const projectKeywords=Object.create(null);
      for(const line of host.querySelector("textarea").value.split(/\r?\n/).filter(v=>v.trim())){
        const [name,...rest]=line.split(/[：:]/);
        projectKeywords[name.trim()]=rest.join(" ").split(/[,，]/).map(v=>v.trim()).filter(Boolean);
      }
      await save({projectKeywords});return;
    }
    if(action==="open"||action==="openRoot"){await api().organizer_open_destination(action==="open"?g.id:null);return;}
    if(action==="archive"||action==="destination"||action==="custom"){
      const path=await api().organizer_choose_folder();
      if(!path)return;
      if(action==="custom"){await api().organizer_config({...cfg||await api().organizer_config(),customInbox:path});source="custom";history=false;await scan();}
      else await save(action==="archive"?{archive:path}:{destinations:{...cfg.destinations,[g.defaultDest]:path}});
      return;
    }
    if(action in sources){source=action;history=false;}
    if(action==="days")days=Number(el.value);
    if(action==="layout"){await save({layout:el.value});return;}
    if(action==="recycle"){
      if(recycleGroups.has(g.id))recycleGroups.delete(g.id);else recycleGroups.add(g.id);
      await selectionChanged();return;
    }
    if(action==="all"||action==="invert"){
      for(const f of g.items.filter(f=>eligible(g,f))){if(action==="all"||excluded.has(f.path))excluded.delete(f.path);else excluded.add(f.path);}
      await selectionChanged();return;
    }
    if(action==="apply"||action==="confirmRecycle"){
      if(!targetsReady)return;
      const selection={}, recycling=[];
      for(const group of snap.proposals){
        const ids=chosen(group).map(f=>f.id);
        if(!ids.length)continue;
        selection[group.id]=ids;
        if(recycleGroups.has(group.id))recycling.push(group);
      }
      if(action==="apply"&&recycling.length){
        const dialog=document.createElement("dialog");
        const total=recycling.reduce((sum,g)=>sum+selection[g.id].length,0);
        dialog.innerHTML=`<h2>移入 Windows 回收站</h2><p>以下 ${recycling.length} 组共 ${total} 项将回收。其余选中文件将归档。</p>
          <ul>${recycling.map(g=>`<li>${esc(g.route)} · ${selection[g.id].length} 项</li>`).join("")}</ul>
          <div class="desk-actions">${btn("cancel","取消")}${btn("confirmRecycle","确认回收并整理","btn-undo")}</div>`;
        dialog.onclose=()=>dialog.remove();
        host.append(dialog);dialog.showModal();return;
      }
      if(action==="confirmRecycle")el.closest("dialog").close();
      const result=await api().organizer_execute(selection,recycling.map(g=>g.id));
      if(result.issues.length){history=true;message="部分文件需要复核";}
      else completed=result;
    }
    if(action==="last"||action==="undo"){
      const batch=undoBatch(action,el?.dataset.id);
      if(!batch)return;
      const result=await api().organizer_undo(batch.id);
      completed=null;
      if(result.issues.length){history=true;message="请查看撤销记录";}
    }
    if(history){batches=await api().organizer_history();paint();}
    else await scan();
  }
  async function run(fn, lockNavigation=true, keepFocus=false){
    if(busy)return;
    busy=true;navigationLocked=lockNavigation;host.inert=!keepFocus;nav.inert=true;message="";
    try{await fn();}catch(e){
      message=String(e?.message||e);
      if(!keepFocus)paint();
      else{
        let notice=host.querySelector("[data-selection-error]");
        if(!notice){
          notice=document.createElement("div");notice.className="notice";
          notice.dataset.selectionError="";notice.setAttribute("role","status");host.prepend(notice);
        }
        notice.textContent=message;
      }
    }
    finally{busy=false;navigationLocked=false;host.inert=nav.inert=false;}
  }
  function clicks(e){
    if(busy && e.target.closest("[data-group]")){e.preventDefault();return;}
    const el=e.target.closest("[data-do]");
    if(el)run(()=>act(el.dataset.do,el));
  }
  nav.onclick=host.onclick=clicks;
  // The settings page is slotted into Bento. Other dialogs and menus can live
  // in either DOM, and opening or closing them need not repaint the desk.
  function syncUndoButtons(){
    for(const button of host.querySelectorAll('[data-do="last"],[data-do="undo"]')){
      button.disabled=!undoBatch(button.dataset.do,button.dataset.id);
    }
  }
  const surfaces=new MutationObserver(syncUndoButtons);
  for(const scope of [document.body, root]){
    surfaces.observe(scope,{subtree:true,childList:true,attributes:true,
      attributeFilter:["open","hidden","data-settings-page"]});
    scope.addEventListener("toggle",syncUndoButtons,{capture:true,signal:life.signal});
  }
  nav.onchange=e=>run(()=>act(e.target.dataset.option,e.target));
  host.onchange=e=>{
    const box=e.target;
    if(box.dataset.group){
      const g=snap.proposals.find(v=>v.id===box.dataset.group);
      for(const f of g.items.filter(f=>eligible(g,f))){if(box.checked)excluded.delete(f.path);else excluded.add(f.path);}
      run(selectionChanged);
    }else if(box.dataset.file){
      const f=current().items.find(v=>v.id===box.dataset.file);
      if(box.checked)excluded.delete(f.path);else excluded.add(f.path);
      host.querySelector("[data-selection-error]")?.remove();
      targetsReady=false;
      sync();
      pendingFileSelection=true;
      run(syncFileTargets,true,true);
    }
  };
  document.addEventListener("keydown",e=>{
    if(!busy && !e.defaultPrevented && e.ctrlKey && !e.shiftKey && !e.altKey && e.key.toLowerCase()==="z" && undoBatch("last")){
      e.preventDefault();run(()=>act("last"));
    }
  },{signal:life.signal});
  return {busy:()=>navigationLocked,forProject(project){
    projectScope=project;grouping="project";history=false;completed=null;excluded.clear();days=0;
  },show(on){
    if(visible===on)return;
    if(!on){projectScope=null;completed=null;}
    visible=on;host.hidden=!on;
    if(on){paint();run(scan,false);}
  },dispose(){life.abort();surfaces.disconnect();observer?.disconnect();nav.remove();}};
};
