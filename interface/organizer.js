/* Proposals authorize mutations by ID. All paths in the inspection pane are display values. */
window.mountInboxOrganizer = function(root, c, openProject, openOverview) {
  const host = root.querySelector("[data-organizer]");
  const nav = document.createElement("div");
  nav.className = "desk-nav";
  root.querySelector(".top").prepend(nav);
  const life = new AbortController(), api = () => c.api(), esc = c.safe;
  const sources = {desktop:"桌面", downloads:"下载", custom:"自定义目录"};
  const symbols = {项目:"folder",截图:"grid",图片:"image",文档:"files",压缩包:"folder",安装包:"apps",音视频:"music",其他:"files"};
  const tones = {项目:"mint",截图:"lemon",图片:"sky",文档:"lavender",压缩包:"peach",安装包:"coral",音视频:"mint"};
  let source="desktop", days=0, recycle=false, snap, route="", history=false, busy=false, visible=false, message="";
  const excluded=new Set();
  let observer, completed;
  const size = n => n<1024 ? n+" B" : n<1048576 ? (n/1024).toFixed(1)+" KB" : (n/1048576).toFixed(1)+" MB";
  const btn = (action,label,cls="tiny-btn",extra="") => `<button type="button" class="${cls}" data-do="${action}" ${extra}>${label}</button>`;
  const swatch = g => `<span class="swatch-icon tone-${tones[g.category]||"peach"}">${c.icon(symbols[g.category])}</span>`;
  const current = () => snap?.proposals.find(g=>g.route===route);
  const latest = () => snap?.history.find(b=>b.undoable);
  function navigation(){
    const cfg=snap?.config||{};
    nav.innerHTML=`<b><i>${c.icon("grid")}</i>IndexDesk</b>${Object.entries(sources).map(([k,v])=>btn(k,v,"",`aria-pressed="${source===k}"`)).join("")}
      <select aria-label="整理范围" data-option="days"><option value="0">全部文件</option><option value="7">7天未动</option></select>
      ${btn("archive","归档根目录","","title=\""+esc(cfg.archive)+"\"")}
      <select aria-label="归档层级" data-option="layout"><option value="flat">扁平分类</option><option value="month">分类 + 年月</option></select>
      ${btn("history",history?"返回整理台":"撤销记录","push")}${btn("overview","文件库概览","")}`;
    nav.querySelector("[data-option=days]").value=days;
    nav.querySelector("[data-option=layout]").value=cfg.layout||"flat";
  }
  function groupRow(g){
    return `<div class="cat-row ${g.route===route?"selected":""}"><input type="checkbox" data-group="${g.id}" aria-label="勾选整组 ${esc(g.title)}">
      <button class="cat-row-left" data-do="group" data-id="${g.id}">${swatch(g)}<span class="cat-row-info"><span class="cat-row-name">${esc(g.title)}</span><span class="cat-row-dest">${esc(g.route)}</span></span></button>
      <span class="cat-row-right"><b class="cat-row-count">${g.count} 项</b><small class="cat-row-size">${size(g.bytes)}</small></span></div>`;
  }
  function fileRow(f,gallery){
    const check=`<input type="checkbox" class="${gallery?"gal-check":""}" data-file="${f.id}" aria-label="选择 ${esc(f.name)}" ${excluded.has(f.path)?"":"checked"}>`;
    if(gallery)return `<label class="gal-card"><span class="gal-thumb" data-thumb="${f.id}"><span>暂无预览</span>${check}</span><span class="gal-meta"><span class="gal-name" title="${esc(f.name)}">${esc(f.name)}</span><span class="gal-size">${size(f.size)}</span></span></label>`;
    const ext=f.name.includes(".")?f.name.split(".").pop().slice(0,8).toUpperCase():"文件";
    return `<label class="file-row">${check}<span class="ext-badge">${esc(ext)}</span><span class="file-main"><span class="file-title" title="${esc(f.name)}">${esc(f.name)}</span><span class="file-sub" title="${esc(f.path)}">${esc(f.path)}</span></span><span class="file-size">${size(f.size)}</span></label>`;
  }
  function inspection(g){
    const gallery=["图片","截图"].includes(g.category), bin=g.action==="installer";
    return `<section class="right-panel"><div class="right-head"><div class="right-head-left">${swatch(g)}<div><div class="right-title">${esc(g.title)}</div><div class="right-sub">${g.count} 个文件 · ${size(g.bytes)}</div></div></div>
      <div class="right-head-actions">${g.category==="安装包"?btn("recycle",bin?"切换为归档":"切换为回收站"):""}${btn("all","全选")}${btn("invert","反选")}</div></div>
      <div class="dest-strip"><div><small>目标文件夹</small><div class="dest-code">${bin?"Windows 回收站":esc(g.dest)}</div></div>
      ${bin?"":`<div class="desk-actions">${btn("destination","改目录")}${btn("open","打开文件夹")}</div>`}</div>
      <div class="right-body"><div class="${gallery?"gallery-grid":"file-list"}">${g.items.map(f=>fileRow(f,gallery)).join("")}</div></div>
      <footer class="right-foot"><b>零覆盖 · 重名自动改名</b><span>保护系统与工程黑名单目录</span><span>事务留痕 · 可撤销</span></footer></section>`;
  }
  function sync(){
    let count=0, bytes=0;
    for(const g of snap.proposals){
      const chosen=g.items.filter(f=>!excluded.has(f.path));
      count+=chosen.length; bytes+=chosen.reduce((n,f)=>n+f.size,0);
      const box=host.querySelector('[data-group="'+g.id+'"]');
      if(box){box.checked=chosen.length===g.count;box.indeterminate=chosen.length>0&&!box.checked;}
    }
    host.querySelector("[data-count]").textContent=count;
    host.querySelector(".sum-size").textContent=size(bytes);
    host.querySelector('[data-do="apply"]').disabled=!count;
  }
  function records(){
    return `<div class="full-pane"><section class="history-card"><h2>撤销记录</h2>${snap.history.map(b=>`<article class="hist-row"><div><b>${esc(b.title)}</b><div>${new Date(b.created*1000).toLocaleString()} · ${b.count} 项 · 已完成 ${b.done} · 已撤销 ${b.undone}</div>${b.issues.map(i=>`<small>${esc(i.path)} · ${esc(i.detail)}</small>`).join("<br>")}</div>${btn("undo","整批撤销","btn-undo",`data-id="${b.id}" ${b.undoable?"":"disabled"}`)}</article>`).join("")||"<p>暂无整理记录</p>"}</section></div>`;
  }
  function empty(){
    const batch=latest();
    return `<div class="full-pane"><section class="zen-card"><div class="zen-badge">${snap.notices.length?"…":"✓"}</div><h2>${completed?"整理完成":snap.notices.length?"整理目录暂不可用":sources[source]+"已清爽"}</h2>
      <p>${completed?"已处理 "+completed.done+" 个文件，事务已保存在本机。":batch?"上次整理已处理 "+batch.done+" 项，事务已保存在本机。":"当前范围没有待整理文件。"}</p><div class="zen-actions">
      ${btn("last","一键撤销刚才整理","btn-undo",batch?"":"disabled")}${btn("openRoot","打开归档文件夹","btn-undo")}</div>
      <div class="desk-actions">${btn("refresh",snap.proposedFiles?"继续检查剩余 "+snap.proposedFiles+" 项":"重新扫描")}${btn("projects","项目关键词")}</div></section></div>`;
  }
  function paint(){
    observer?.disconnect();
    navigation();
    if(!snap){host.innerHTML='<p class="notice">'+esc(message||"正在读取本地目录…")+"</p>";return;}
    const g=current()||snap.proposals[0];
    if(g)route=g.route;
    const notes=[message,...snap.notices].filter(Boolean);
    host.innerHTML=(notes.length?`<div class="notice" role="status">${esc(notes.join(" · "))}</div>`:"")+
      (history?records():completed||!g?empty():`<div class="stage"><aside class="left-col"><section class="summary-card"><div class="sum-top"><div class="sum-big"><b data-count></b><span>个文件已选</span></div><span class="sum-size"></span></div>
      ${btn("apply","一键整理选中","btn-primary")}</section><section class="cat-stack-card"><div class="stack-label"><span>分类与项目 · ${snap.proposals.length}</span><div class="desk-actions">${btn("projects","项目关键词")}${btn("refresh","扫描")}</div></div>
      ${snap.proposals.map(groupRow).join("")}</section></aside>${inspection(g)}</div>`);
    if(!g||history||completed)return;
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
  async function scan(){
    snap=await api().organizer_workspace(source,days,recycle);
    paint();
  }
  async function save(values){
    await api().organizer_config({...snap.config,...values});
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
    if(!["last","openRoot","history","overview"].includes(action))completed=null;
    if(action==="overview"){openOverview();return;}
    if(action==="history"){history=!history;paint();return;}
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
      if(action==="custom"){await api().organizer_config({...cfg,customInbox:path});source="custom";history=false;recycle=false;await scan();}
      else await save(action==="archive"?{archive:path}:{destinations:{...cfg.destinations,[g.defaultDest]:path}});
      return;
    }
    if(action in sources){source=action;history=false;recycle=false;}
    if(action==="days")days=Number(el.value);
    if(action==="layout"){await save({layout:el.value});return;}
    if(action==="recycle")recycle=!recycle;
    if(action==="all"||action==="invert"){
      for(const f of g.items){if(action==="all"||excluded.has(f.path))excluded.delete(f.path);else excluded.add(f.path);}
      paint();return;
    }
    if(action==="apply"){
      const groups=snap.proposals.map(v=>[v.id,v.items.filter(f=>!excluded.has(f.path)).map(f=>f.id)]).filter(([,ids])=>ids.length);
      const result=await api().organizer_execute(Object.fromEntries(groups));
      if(result.issues.length){history=true;message="部分文件需要复核";}
      else completed=result;
    }
    if(action==="last"||action==="undo"){
      const batch=action==="last"?latest():snap.history.find(b=>b.id===el.dataset.id);
      if(!batch)return;
      const result=await api().organizer_undo(batch.id);
      completed=null;
      if(result.issues.length){history=true;message="请查看撤销记录";}
    }
    await scan();
  }
  async function run(fn){
    if(busy)return;
    busy=true;host.inert=nav.inert=true;message="";
    try{await fn();}catch(e){message=String(e?.message||e);paint();}
    finally{busy=false;host.inert=nav.inert=false;}
  }
  function clicks(e){
    const el=e.target.closest("[data-do]");
    if(el)run(()=>act(el.dataset.do,el));
  }
  nav.onclick=host.onclick=clicks;
  nav.onchange=e=>run(()=>act(e.target.dataset.option,e.target));
  host.onchange=e=>{
    const box=e.target;
    if(box.dataset.group){
      const g=snap.proposals.find(v=>v.id===box.dataset.group);
      for(const f of g.items){if(box.checked)excluded.delete(f.path);else excluded.add(f.path);}
      paint();
    }else if(box.dataset.file){
      const f=current().items.find(v=>v.id===box.dataset.file);
      if(box.checked)excluded.delete(f.path);else excluded.add(f.path);
      sync();
    }
  };
  document.addEventListener("keydown",e=>{
    if(visible&&e.ctrlKey&&e.key.toLowerCase()==="z"&&!host.querySelector("dialog[open]")&&latest()){
      e.preventDefault();run(()=>act("last"));
    }
  },{signal:life.signal});
  return {busy:()=>busy,show(on){
    if(visible===on)return;
    visible=on;host.hidden=!on;
    if(on){paint();run(scan);}
  },dispose(){life.abort();observer?.disconnect();nav.remove();}};
};
