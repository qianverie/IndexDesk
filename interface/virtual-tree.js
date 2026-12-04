/* The virtual workspace only reads published inventory and edits IndexDesk metadata. */
const virtualCategories = ["文档表格","图片视觉","音视频","业务文件夹","代码脚本","压缩与安装包","其他"];
function virtualAnchorPath(path) {
  return path.replaceAll("/", "\\").replace(/^[a-z]:/, drive => drive.toUpperCase());
}
async function virtualCall(method, ...args) {
  const result = await api()["virtual_" + method](...args);
  if (!result?.ok) throw Object.assign(Error(result?.error?.message || "全盘索引暂不可用"), {code:result?.error?.code});
  return result.data;
}

window.mountVirtualTree = function(root, c) {
  const host = root.querySelector("[data-organizer]"), $ = s => host.querySelector(s);
  const esc = c.safe, number = n => n.toLocaleString("zh-CN");
  const modes = {projects:"按项目",types:"按类型",locations:"按位置",residue:"临时残留"};
  const kinds = {manual:"手动",engineering:"工程",topic:"主题"};
  const icons = ["document","image","video","folder","code","archive","files"];
  const projectLimit = 30, pageSize = 50;
  const opt = (v,t) => `<option value="${esc(v)}">${esc(t)}</option>`;
  const button = (act,label,attrs="") => `<button type="button" data-v="${act}" ${attrs}>${esc(label)}</button>`;
  let mode="projects", project=null, projectSearch="", projects=[], picked={}, expanded=new Set();
  let filters={}, offset=0, days=7, page=null, statusTimer, searchTimer, treeTimer;
  let visible=false, selection="pending", noProjectMatch=false, editing=false, refreshing=false;
  let epoch=0, treeTicket=0, pageTicket=0, summaryTicket=0, dialogTicket=0, intent=0;
  let jump=null, pendingAction=null;
  host.innerHTML=`<header class="vt-heading"><div><small>全盘只读索引 · 原文件零移动</small><h1>全盘虚拟分类与项目树</h1></div>
    <div class="vt-refresh"><span data-job role="status"></span>${button("refresh","刷新全盘索引")}</div></header>
    <div class="vt-progress" hidden role="progressbar" aria-label="全盘索引刷新中"><i></i></div>
    <div class="vt-stats" aria-label="快照统计"></div>
    <div class="vt-columns"><aside class="vt-panel vt-nav"><nav aria-label="虚拟树视角">${Object.entries(modes).map(([v,t])=>button("mode",t,`data-mode-key="${v}"`)).join("")}</nav>
      <div class="vt-tools"></div><div class="vt-tree" tabindex="0" aria-label="分类树"></div></aside>
    <section class="vt-panel vt-detail"><header class="vt-detail-head"><div><small data-context></small><h2 data-title></h2></div><b data-total></b></header>
      <div class="vt-filters"><input type="search" maxlength="256" data-filter="keyword" aria-label="条目关键词" placeholder="搜索名称或路径">
      <select data-filter="category" aria-label="筛选大类">${opt("","全部大类")}${virtualCategories.map(v=>opt(v,v)).join("")}</select>
      <select data-filter="drive" aria-label="筛选盘符"></select>
      <select data-filter="visibility" aria-label="筛选可见性">${opt("visible","常规")}${opt("hidden","仅隐藏")}${opt("all","全部状态")}</select></div>
      <div class="vt-chips" aria-label="项目子类别"></div><div class="vt-list" tabindex="0" aria-label="索引条目"></div>
      <footer><span data-v-range></span><div>${button("prev","上一页")}${button("next","下一页")}</div></footer></section></div>
    <dialog class="vt-dialog" aria-labelledby="vt-dialog-title"><form><header><h2 id="vt-dialog-title"></h2>${button("close","关闭")}</header><div class="vt-form"></div><output class="vt-error" aria-live="polite"></output></form></dialog>`;
  const dialog=$("dialog");
  // Size a whole number of rows to each pane so the footer never bisects an action.
  const sizes=new ResizeObserver(entries=>{
    for(const {target} of entries){
      const tree=target.matches(".vt-tree"), gap=tree?3:0;
      const height=target.clientHeight;
      if(!height)continue;
      const rows=Math.max(1,Math.floor((height+gap)/((tree?36:54)+gap)));
      target.style.setProperty("--vt-row-height",((height+gap)/rows-gap)+"px");
    }
  });
  sizes.observe($(".vt-list"));sizes.observe($(".vt-tree"));
  const message=(t,error=false)=>c.notify(t,error);
  async function guarded(work) {
    const life=epoch;
    try{await work();}catch(e){if(visible && life===epoch)message(e.message,true);}
  }
  function heading() {
    $("[data-context]").textContent=modes[mode];
    $("[data-title]").textContent=({projects:project?.title || "全部索引条目",
      types:picked.subtype || picked.category || "全部类型",locations:[picked.drive,picked.location].filter(Boolean).join(" · ") || "全部位置",
      residue:"临时下载与缓存"})[mode];
    $("[data-title]").title=$("[data-title]").textContent;
  }
  function tools() {
    for(const b of host.querySelectorAll("[data-mode-key]"))b.setAttribute("aria-pressed",String(b.dataset.modeKey===mode));
    $(".vt-tools").innerHTML=mode==="projects"?`<div class="vt-search"><input type="search" data-project-search aria-label="搜索项目" placeholder="搜索项目" maxlength="256" value="${esc(projectSearch)}">${button("create","新建")}</div>`:
      mode==="residue"?`<label>超过 <input type="number" required min="1" max="3650" data-days value="${days}"> 天</label>`:"";
    heading();
  }
  function treeRow(act,label,total,attrs="",meta="") {
    return `<button type="button" class="vt-node" data-v="${act}" ${attrs}><span>${esc(label)}</span>${meta?`<small>${esc(meta)}</small>`:""}<b>${number(total)}</b></button>`;
  }
  function projectTree(total) {
    $(".vt-tree").innerHTML=button("all","全部索引条目",`aria-pressed="${!project}"`)+projects.map(p=>
      treeRow("project",p.title,p.total,`data-id="${esc(p.id)}" aria-pressed="${p.id===project?.id}" title="${esc(p.title)}"`,
        (p.pinned?"置顶 · ":"")+kinds[p.kind])).join("")+
      (projects.length<total?button("more","加载更多项目"):"");
  }
  function facetTree(data) {
    const isType=mode==="types", field=isType?"category":"drive", child=isType?"subtype":"location";
    const groups=isType?virtualCategories.map(v=>data.find(g=>g.category===v)||{category:v,total:0,types:[]}):data;
    $(".vt-tree").innerHTML=button("all",isType?"全部类型":"全部位置",`aria-pressed="${!picked[field]}"`)+groups.map(g=>{
      const key=g[field], open=expanded.has(key);
      return `<div class="vt-branch">${button("expand",open?"▾":"▸",`data-key="${esc(key)}" aria-label="${open?"折叠":"展开"}${esc(key)}" aria-expanded="${open}"`)}
        ${treeRow("facet",key,g.total,`data-key="${esc(key)}" aria-pressed="${picked[field]===key&&!picked[child]}"`)}</div>`+
      (open?g[isType?"types":"locations"].map(s=>treeRow("facet",s[child],s.total,
        `data-key="${esc(key)}" data-child="${esc(s[child])}" aria-pressed="${picked[field]===key&&picked[child]===s[child]}"`)).join(""):"");
    }).join("");
  }
  async function loadTree(more=false) {
    const ticket=++treeTicket;
    if(mode==="residue"){
      $(".vt-tree").textContent="仅列出超过指定天数的 .crdownload 和 .tmp 文件。可定位所在文件夹或复制原路径。";
      return;
    }
    const start=more?projects.length:0;
    let data;
    try{
      data=mode==="projects"?await virtualCall("projects",{keyword:projectSearch},start,projectLimit):
        await virtualCall(mode,{visibility:filters.visibility||"visible"});
    }catch(e){
      if(ticket===treeTicket && visible){
        $(".vt-tree").textContent=e.message;
        if(mode==="projects" && selection==="pending"){
          resetPage();
          $("[data-v-range]").textContent=e.message;
        }
      }
      return;
    }
    if(ticket!==treeTicket || !visible)return;
    if(mode==="projects"){
      projects=more?projects.concat(data.items):data.items;
      const choseInitialProject=selection==="pending";
      if(choseInitialProject){
        project=projects[0]||null;selection="automatic";
        noProjectMatch=!project && Boolean(projectSearch);
      }
      projectTree(data.total);
      return choseInitialProject;
    }else facetTree(data);
  }
  function entry(row,i) {
    const residual=mode==="residue", path=esc(row.path);
    const tags=[row.category,row.subtype,row.pinned?"置顶":"",row.manualAssignment?"手动归属":"",row.hidden?"已隐藏":""].filter(Boolean);
    return `<article class="vt-entry" data-row="${i}"><i class="vt-icon" data-color="${virtualCategories.indexOf(row.category)}">${c.icon(row.kind==="folder"?"folder":icons[virtualCategories.indexOf(row.category)]||"files")}</i>
      <div class="vt-record"><div class="vt-name"><strong title="${esc(row.name)}">${esc(row.name)}</strong><small title="${esc(tags.join(" · "))}">${esc(tags.join(" · "))}</small></div>
      <div class="vt-origin"><b>${esc(row.drive)} · ${esc(row.location)}</b><span data-original title="${path}">${path}</span></div></div>
      <div class="vt-actions">${residual?"":button(row.kind==="folder"?"open_directory":"open_file","打开")}${button("locate","定位")}${button("copy_path","复制路径")}${residual?"":button("options","管理")}</div></article>`;
  }
  function clearPage() {
    heading(); page=null;
    $(".vt-list").replaceChildren();$(".vt-chips").replaceChildren();
    $("[data-total]").textContent="";$("[data-v-range]").textContent="正在读取…";
    $('[data-v="prev"]').disabled=$('[data-v="next"]').disabled=true;
  }
  function resetPage(){
    ++pageTicket;offset=0;clearPage();
  }
  async function loadPage() {
    if(mode==="projects" && selection==="pending")return;
    offset=Math.max(0,offset);
    const ticket=++pageTicket, view=mode, id=project?.id, start=offset, f={...filters,...picked};
    const current=()=>visible && ticket===pageTicket && view===mode && id===project?.id && start===offset;
    clearPage();
    if(view==="projects" && noProjectMatch){
      $("[data-title]").textContent="没有匹配的项目";
      $("[data-v-range]").textContent="共 0 项";
      $(".vt-list").textContent="请调整左侧项目搜索词";
      return;
    }
    let data;
    try{
      data=view==="projects"&&id?await virtualCall("project",id,f,start,pageSize):
        view==="residue"?await virtualCall("residue",days,f,start,pageSize):await virtualCall("items",f,start,pageSize);
    }catch(e){
      if(!current())return;
      if(view==="projects" && id && e.code==="not_found"){
        reset("projects");
        return reload();
      }
      $("[data-v-range]").textContent=e.message;
      return;
    }
    if(!current() || data.project?.id!==id || data.offset!==start)return;
    page=data;
    if(data.project){
      project=data.project;heading();
      $(".vt-chips").innerHTML=button("pinProject",project.pinned?"取消置顶":"置顶项目")+button("rename","重命名")+button("delete","删除分组")+
        (filters.subtype?button("subtype","清除子类筛选"):"")+data.groups.flatMap(g=>g.types.map(s=>
          button("subtype",s.subtype+" "+number(s.total),`data-value="${esc(s.subtype)}" aria-pressed="${filters.subtype===s.subtype}"`))).join("");
    }
    $(".vt-list").innerHTML=data.items.map(entry).join("")||'<p class="vt-empty">没有符合条件的条目</p>';
    $(".vt-list").scrollTop=0;
    $("[data-total]").textContent=number(data.total)+" 项";
    $("[data-v-range]").textContent=data.total?`${number(offset+1)}–${number(offset+data.items.length)} / ${number(data.total)} 项`:"共 0 项";
    $('[data-v="prev"]').disabled=offset===0;
    $('[data-v="next"]').disabled=offset+pageSize>=data.total;
  }
  let refreshHint="", jobLabel="", running=false, statusTicket=0;
  function jobMessage(){$("[data-job]").textContent=jobLabel||refreshHint;}
  async function summary() {
    const ticket=++summaryTicket, data=await virtualCall("summary");
    if(ticket!==summaryTicket||!visible)return;
    const snap=data.snapshot, drives=Object.keys(snap.drives);
    const count=k=>number(Object.values(snap.drives).reduce((s,d)=>s+(d[k]||0),0));
    $(".vt-stats").innerHTML=[["已索引盘符",drives.join(" ")||"暂无"],["文件",count("files")],["业务文件夹",count("folders")],
      ["项目",number(data.projectCount)],["刷新时间",snap.lastRefresh?new Date(snap.lastRefresh).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false}):"尚未刷新"]]
      .map(([label,value])=>`<span title="${esc(value)}">${label}<b>${esc(value)}</b></span>`).join("");
    const select=$('[data-filter="drive"]');
    select.innerHTML=opt("","全部盘符")+drives.map(v=>opt(v,v)).join("");
    select.value=picked.drive||filters.drive||"";
    refreshHint=!snap.needsRefresh?"":snap.lastRefresh?"刷新后应用索引规则":"首次刷新即可浏览全盘";
    jobMessage();
  }
  async function poll(life, start=false) {
    clearTimeout(statusTimer);
    const ticket=++statusTicket;
    let job;
    try{job=await virtualCall(start?"refresh":"status");}
    catch(e){
      if(life===epoch && ticket===statusTicket){
        running=false;$("[data-v=refresh]").disabled=false;$(".vt-progress").hidden=true;
        jobLabel=e.message;jobMessage();
      }
      return;
    }
    if(life!==epoch||ticket!==statusTicket||!visible)return;
    const previous=running;
    running=["scanning","grouping"].includes(job.state);
    $("[data-v=refresh]").disabled=running;
    $(".vt-progress").hidden=!running;
    if(running){
      jobLabel=job.state==="grouping"?"正在归类":`正在索引 ${job.drive||""} · ${number(job.counts?.files||0)} 个文件`;
      statusTimer=setTimeout(()=>guarded(()=>poll(life)),650);
    }else{
      jobLabel=["failed","interrupted"].includes(job.state)?(job.error||"刷新中断，可重试"):"";
      if(previous||start){resetPage();await Promise.all([summary(),reload()]);}
    }
    if(life===epoch)jobMessage();
  }
  function syncFilters() {
    for(const el of host.querySelectorAll("[data-filter]")){
      const k=el.dataset.filter;el.value=picked[k] || filters[k] || (k==="visibility"?"visible":"");
      el.disabled=Boolean(picked[k]);
    }
  }
  async function reload(){
    const before=pageTicket, tree=treeTicket+1;
    const choseInitialProject=await loadTree();
    if(!visible || tree!==treeTicket)return;
    if(choseInitialProject || before===pageTicket)await loadPage();
  }
  function reset(next){
    ++intent;++pageTicket;++treeTicket;clearTimeout(searchTimer);clearTimeout(treeTimer);
    mode=next;project=null;selection="explicit";noProjectMatch=false;projectSearch="";picked={};filters={};offset=0;expanded.clear();
    $(".vt-tree").replaceChildren();clearPage();
    syncFilters();tools();
  }
  function selectPage(){++intent;offset=0;syncFilters();return loadPage();}
  async function enter(){
    const life=epoch, target=jump;jump=null;
    if(target){
      reset(target.category?"types":"projects");
      if(target.category){picked={category:target.category};expanded.add(target.category);}
      else if(target.id){project={id:target.id,title:target.title};projectSearch=target.title.slice(0,256);}
      else {
        const ticket=intent, legacy=target.legacy;
        let missingAnchorProject=false;
        if(legacy.anchor){
          const path=virtualAnchorPath(legacy.anchor);
          let start=0;
          while(life===epoch && ticket===intent){
            const result=await virtualCall("items",{keyword:path.slice(-256),category:"业务文件夹",visibility:"all"},start,50);
            if(life!==epoch||ticket!==intent)return;
            const exact=result.items.find(i=>virtualAnchorPath(i.path)===path);
            if(exact?.projectId){
              try{
                const detail=await virtualCall("project",exact.projectId,null,0,1);
                if(life!==epoch||ticket!==intent)return;
                project=detail.project;
              }catch(e){
                if(life!==epoch||ticket!==intent)return;
                if(e.code!=="not_found"){
                  project={id:exact.projectId,title:legacy.title};
                  syncFilters();tools();clearPage();
                  $("[data-v-range]").textContent=e.message;
                  message(e.message,true);
                  await Promise.all([summary(),loadTree(),poll(life)]);
                  return;
                }
                missingAnchorProject=true;
              }
              break;
            }
            start+=50;if(start>=result.total)break;
          }
        }
        if(life!==epoch||ticket!==intent)return;
        projectSearch=missingAnchorProject?"":(project?.title||legacy.title).slice(0,256);
        if(!project && !missingAnchorProject){
          const matches=await virtualCall("projects",{keyword:projectSearch},0,projectLimit);
          if(life!==epoch||ticket!==intent)return;
          const exact=matches.items.filter(p=>p.title===legacy.title);
          if(matches.total<=projectLimit && exact.length===1)project=exact[0];
          else message("请在项目树中选择对应的虚拟分组");
        }
      }
    }
    if(!visible||epoch!==life)return;
    syncFilters();tools();
    await Promise.all([summary(),reload(),poll(life)]);
  }
  function closeDialog(){++dialogTicket;pendingAction=null;if(dialog.open)dialog.close();}
  async function edit(action,id=null,path=null,value=null) {
    if(editing)return;
    const life=epoch, context=intent;
    editing=true;dialog.querySelector("form").inert=true;
    try{
      const result=await virtualCall("edit",action,id,path,value);
      if(life!==epoch)return;
      closeDialog();
      if(context===intent && action==="create"){
        reset("projects");project={id:result.projectId,title:value};tools();
      }
      if(action==="delete"&&project?.id===id)project=null;
      resetPage();await Promise.all([summary(),reload()]);
      if(life===epoch)message("已更新虚拟分组与条目");
    }catch(e){if(life===epoch){if(dialog.open)$(".vt-error").textContent=e.message;else message(e.message,true);}}
    finally{editing=false;dialog.querySelector("form").inert=false;}
  }
  function form(title,html,action) {
    ++dialogTicket;pendingAction=action;
    $("#vt-dialog-title").textContent=title;$(".vt-form").innerHTML=html;$(".vt-error").textContent="";
    dialog.showModal();(dialog.querySelector("input")||dialog.querySelector("button")).focus();
  }
  let choices=[];
  async function destinations(more=false) {
    const token=++dialogTicket, start=more?choices.length:0;
    const sel=$("[data-dest]"), prior=sel.value;
    $("[data-v=assign]").disabled=true;$("[data-v=destMore]").disabled=true;sel.disabled=true;
    let data;
    try{data=await virtualCall("projects",{keyword:$("[data-dest-query]").value},start,projectLimit);}
    catch(e){if(token===dialogTicket && dialog.open)$(".vt-error").textContent=e.message;return;}
    if(token!==dialogTicket || !dialog.open)return;
    choices=more?choices.concat(data.items):data.items;
    $(".vt-error").textContent="";sel.disabled=false;$("[data-v=destMore]").disabled=false;
    sel.innerHTML=choices.map(p=>opt(p.id,p.title)).join("");
    if(choices.some(p=>p.id===prior))sel.value=prior;
    $("[data-v=assign]").disabled=!sel.value;$("[data-v=destMore]").hidden=choices.length>=data.total;
  }
  async function click(b) {
    const {v,key,child}=b.dataset;
    const row=page?.items[b.closest("[data-row]")?.dataset.row];
    if(v==="mode"){reset(b.dataset.modeKey);if(mode==="projects")selection="pending";return reload();}
    if(v==="expand"){expanded.has(key)?expanded.delete(key):expanded.add(key);return loadTree();}
    if(v==="more")return loadTree(true);
    if(["project","facet","all"].includes(v)){
      selection="explicit";noProjectMatch=false;filters={};picked={};project=projects.find(p=>v==="project"&&p.id===b.dataset.id)||null;
      if(v==="facet"){const type=mode==="types";picked[type?"category":"drive"]=key;expanded.add(key);if(child)picked[type?"subtype":"location"]=child;}
      offset=0;++intent;syncFilters();
      if(mode==="projects"){for(const e of $(".vt-tree").querySelectorAll("[aria-pressed]"))e.setAttribute("aria-pressed",String(e===b));}
      else guarded(loadTree);
      return loadPage();
    }
    if(v==="subtype"){filters.subtype=filters.subtype===b.dataset.value?"":b.dataset.value||"";return selectPage();}
    if(v==="next"||v==="prev"){
      if(!page || b.disabled)return;
      const ticket=++intent;offset=Math.max(0,offset+(v==="next"?pageSize:-pageSize));
      await loadPage();
      if(visible && ticket===intent && document.activeElement===document.body){
        (b.disabled?$(".vt-detail footer button:enabled"):b)?.focus({preventScroll:true});
      }
      return;
    }
    if(v==="refresh"){
      if(refreshing||running)return;
      refreshing=true;b.disabled=true;
      try{await poll(epoch,true);}finally{refreshing=false;b.disabled=running;}
      return;
    }
    if(v==="pinProject")return edit("pin_project",project.id,null,!project.pinned);
    if(v==="close"){closeDialog();return;}
    if(["create","rename","delete"].includes(v)){
      const id=v==="create"?null:project.id;
      form({create:"新建虚拟项目",rename:"重命名项目",delete:"删除虚拟分组"}[v],
        (v==="delete"?"<p>仅删除软件内虚拟分组，不动硬盘原文件</p>":`<label>项目名称<input data-name maxlength="120" required value="${esc(v==="rename"?project.title:"")}"></label>`)+
        `<button class="vt-primary" type="submit">${v==="delete"?"确认删除":"保存名称"}</button>`,
        ()=>edit(v,id,null,v==="delete"?null:$("[data-name]").value));
      return;
    }
    if(v==="options"&&row){
      form("管理条目",`<strong class="vt-current">${esc(row.name)}</strong><label>归入项目<input data-dest-query type="search" maxlength="256" placeholder="搜索目标项目"></label><div class="vt-dest"><select data-dest aria-label="目标项目"></select>${button("assign","归入","disabled")}</div>
        ${button("destMore","更多项目","hidden")}<div class="vt-decisions">${button("remove","移出项目")}${button("automatic","恢复自动归属")}${button("pin_path",row.pinned?"取消置顶":"置顶条目")}${button("hide",row.hidden?"取消隐藏":"隐藏条目")}</div>`,null);
      dialog.dataset.path=row.path;dialog.dataset.pinned=String(row.pinned);dialog.dataset.hidden=String(row.hidden);
      return destinations();
    }
    if(v==="destMore")return destinations(true);
    if(["assign","remove","automatic","pin_path","hide"].includes(v)){
      return edit(v,v==="assign"?$("[data-dest]").value:null,dialog.dataset.path,
        v==="hide"?dialog.dataset.hidden!=="true":v==="pin_path"?dialog.dataset.pinned!=="true":null);
    }
    if(row){
      const token=intent, life=epoch;
      let result;
      try{result=await virtualCall("action",v,row.path);}
      catch(e){if(life===epoch && token===intent)message(e.message,true);return;}
      if(visible&&life===epoch&&token===intent&&result.path===row.path)message({open_file:"已打开文件",open_directory:"已打开目录",locate:"已定位条目",copy_path:"已复制路径"}[v]);
    }
  }
  host.addEventListener("click",e=>{const b=e.target.closest("[data-v]");if(b)guarded(()=>click(b));});
  dialog.querySelector("form").onsubmit=e=>{e.preventDefault();if(pendingAction)guarded(pendingAction);};
  dialog.oncancel=e=>{if(editing)e.preventDefault();};
  dialog.onclose=()=>{if(!dialog.open){++dialogTicket;pendingAction=null;}};
  host.oninput=e=>{
    const el=e.target;
    if(el.matches("[data-dest-query]")){guarded(()=>destinations());return;}
    if(el.matches("[data-project-search]")){
      ++intent;++treeTicket;
      if(selection!=="explicit"){
        selection="pending";project=null;noProjectMatch=false;
        $(".vt-tree").replaceChildren();resetPage();
      }
      projectSearch=el.value;clearTimeout(treeTimer);
      treeTimer=setTimeout(()=>guarded(page?loadTree:reload),120);
    }else if(el.dataset.filter==="keyword"){
      ++pageTicket;++intent;filters.keyword=el.value;clearTimeout(searchTimer);
      searchTimer=setTimeout(()=>guarded(selectPage),120);
    }
  };
  host.onchange=e=>{
    const el=e.target;
    if(el.matches("[data-days]")&&el.reportValidity()){days=Number(el.value);guarded(selectPage);}
    if(el.matches("select[data-filter]")){
      filters[el.dataset.filter]=el.value;delete filters.subtype;
      if(el.dataset.filter==="visibility"&&["types","locations"].includes(mode))guarded(loadTree);
      guarded(selectPage);
    }
  };
  const onRules=()=>{if(visible)guarded(summary);};
  window.addEventListener("virtual-rules-saved",onRules);
  return {forProject(legacy){jump={legacy};},target(value){jump=value;},busy:()=>editing,
    show(on){
      if(on===visible)return;
      visible=on;host.hidden=!on;++epoch;++treeTicket;++pageTicket;++summaryTicket;++intent;
      clearTimeout(statusTimer);clearTimeout(treeTimer);clearTimeout(searchTimer);running=false;
      if(on){offset=0;clearPage();guarded(enter);}else closeDialog();
    },
    dispose(){sizes.disconnect();this.show(false);window.removeEventListener("virtual-rules-saved",onRules);}
  };
};
