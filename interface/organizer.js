/* The bridge accepts proposal IDs. Paths displayed here never authorize file actions. */
window.mountInboxOrganizer = function(root, c, openProject, openOverview) {
  const host = root.querySelector("[data-organizer]");
  const panel = document.createElement("dialog");
  panel.className = "org-drawer";
  host.append(panel);
  const life = new AbortController();
  const api = () => c.api();
  let snapshot, active = false, busy = false, deep = false, pendingScan = false;
  let returnFocus, panelVersion = 0, notice = "", thumbs;
  const sizes = n => {
    if (n < 1024) return n+" B";
    const u = ["KiB","MiB","GiB","TiB"];
    let i = 0, value = n/1024;
    while (value >= 1024 && i<u.length-1) {value/=1024; i++;}
    return value.toLocaleString("zh-CN",{maximumFractionDigits:1})+" "+u[i];
  };
  const labels = {asset:"工程素材",link:"项目归属",installer:"旧安装包",duplicate:"相同副本",version:"相似版本",archive:"按月归档"};
  const verbs = {asset:"归位所选素材",link:"确认关联",installer:"移入回收站",duplicate:"移入回收站",version:"归档所选版本",archive:"归档所选文件"};
  function node(tag, cls, text) {
    const el = document.createElement(tag);
    if(cls) el.className=cls;
    if(text!==undefined) el.textContent=text;
    return el;
  }
  function button(label, fn, cls="btn") {
    const el=node("button",cls,label); el.type="button";
    el.onclick=()=>Promise.resolve().then(fn).catch(report);
    return el;
  }
  function report(e) {
    const msg=String(e?.message||e);
    notice=msg;
    (panel.open ? panel.querySelector(".org-message") : host.querySelector(".org-status")).textContent=msg;
  }
  function close() {
    if(busy)return;
    panel.close();
  }
  panel.addEventListener("cancel",e=>{if(busy)e.preventDefault();});
  panel.addEventListener("close",()=>{
    panelVersion++;
    if(returnFocus?.isConnected) returnFocus.focus();
    else if(active) host.querySelector("[data-org-scan]")?.focus();
  });
  function drawer(title) {
    if(!panel.open) returnFocus=root.getRootNode().activeElement;
    const head=node("header"),body=node("div","org-body"),foot=node("footer");
    const heading=node("h2","",title);heading.id="org-drawer-heading";
    const x=button("关闭",close);
    head.append(heading,x);
    const msg=node("div","org-message");msg.setAttribute("role","status");
    panel.replaceChildren(head,body,msg,foot);panel.setAttribute("aria-labelledby",heading.id);
    if(!panel.open)panel.showModal();
    return {body,foot,ticket:++panelVersion};
  }
  function destination(g) {
    if(g.action==="duplicate")return "保留 "+g.dest;
    if(g.action==="installer")return "确认后移入 Windows 回收站。可从整理记录撤销本批。";
    if(g.action==="link")return "关联到 "+g.dest+" · 文件留在原处";
    return "移至 "+g.dest;
  }
  function showBatch(batch) {
    if(!active)return;
    const {body,foot}=drawer(batch.title);
    body.append(node("p","",batch.done+" 项已处理 · "+batch.undone+" 项已撤销"));
    if(batch.archivedBytes)body.append(node("p","","已归档 "+sizes(batch.archivedBytes)));
    if(batch.placedBytes)body.append(node("p","","已归位 "+sizes(batch.placedBytes)));
    if(batch.recycledBytes)body.append(node("p","","移入回收站 "+sizes(batch.recycledBytes)+"，仍占用磁盘空间。"));
    for(const issue of batch.issues){
      const box=node("article","org-line");
      box.append(node("b","",issue.path),node("span","",issue.detail));
      if(issue.target)box.append(node("small","","归档位置："+issue.target));
      body.append(box);
    }
    if(batch.undoable)foot.append(button("撤销本批",()=>undo(batch),"btn y"));
    foot.append(button("完成",close));
  }
  async function operate(fn) {
    if(busy)return;
    busy=true;host.setAttribute("aria-busy","true");
    for(const b of panel.querySelectorAll("button,input"))b.disabled=true;
    panel.querySelector(".org-message").textContent="正在处理，请稍候…";
    try {
      const batch=await fn();
      notice=batch.title+" · "+(batch.issues.length?"有 "+batch.issues.length+" 项需要查看":"处理完成");
      snapshot=null;
      busy=false;
      await scan(false);
      if(active)showBatch(batch);
    } finally {
      busy=false;host.removeAttribute("aria-busy");
      for(const b of panel.querySelectorAll("button,input"))b.disabled=false;
    }
  }
  async function undo(batch) {
    if(!batch||busy)return;
    const {body,foot}=drawer("撤销「"+batch.title+"」");
    body.append(node("p","","将尽量恢复原位置。遇到被编辑的文件或同名新文件会跳过，并列出原因。"));
    foot.append(button("返回",close),button("确认撤销",()=>operate(()=>api().organizer_undo(batch.id)),"btn y"));
  }
  function history() {
    const {body}=drawer("整理记录");
    if(!snapshot?.history.length)body.append(node("p","","还没有执行过整理。"));
    for(const batch of snapshot?.history||[]){
      const row=node("article","org-line");
      row.append(node("b","",batch.title),node("small","",new Date(batch.created*1000).toLocaleString()+" · "+batch.count+" 项"),
                 button(batch.issues.length?"查看待复核项":"查看记录",()=>showBatch(batch)));
      body.append(row);
    }
  }
  async function review(group) {
    const {body,foot,ticket}=drawer(group.title);
    body.append(node("p","org-destination",destination(group)));
    const items=await api().organizer_detail(group.id);
    if(!panel.open||ticket!==panelVersion)return;
    const selected=new Set();
    const all=node("input");all.type="checkbox";all.setAttribute("aria-label","选择全部文件");
    const selectLabel=node("label","org-check");selectLabel.append(all,node("b","","选择全部"));
    const status=node("small");
    const confirm=button(verbs[group.action],()=>operate(()=>api().organizer_apply(group.id,[...selected])),"btn y");
    const holders=[];
    function sync(){
      all.checked=selected.size===items.length;all.indeterminate=selected.size>0&&!all.checked;
      confirm.disabled=!selected.size;
      status.textContent="已选 "+selected.size+" / "+items.length+" 项";
    }
    for(const item of items){
      const row=node("label","org-file"),check=node("input");check.type="checkbox";
      check.onchange=()=>{if(check.checked)selected.add(item.id);else selected.delete(item.id);sync();};
      const details=node("span");details.append(node("b","",item.name),node("small","",item.path),node("small","",item.reason));
      row.append(check,details,node("small","",sizes(item.size)));holders.push([check,item.id]);body.append(row);
    }
    all.onchange=()=>{selected.clear();for(const [check,id] of holders){check.checked=all.checked;if(all.checked)selected.add(id);}sync();};
    body.insertBefore(selectLabel,body.children[1]||null);foot.append(status,confirm);sync();
  }
  async function rules() {
    const cfg=await api().organizer_config();
    const {body,foot}=drawer("整理规则");
    const draft=structuredClone(cfg);
    const form=node("div","org-form");body.append(form);
    function textField(label,value,multi=false) {
      const lab=node("label");lab.append(node("b","",label));
      const input=node(multi?"textarea":"input");input.value=value;lab.append(input);form.append(lab);return input;
    }
    const inboxes=textField("收件箱（每行一个目录，只扫描第一层）",cfg.inboxes.join("\n"),true);
    form.append(button("添加收件箱…",async()=>{const p=await api().organizer_choose_folder();if(p)inboxes.value=[...new Set([...inboxes.value.split("\n").filter(Boolean),p])].join("\n");}));
    const archive=textField("归档根目录",cfg.archive);
    form.append(button("选择归档位置…",async()=>{const p=await api().organizer_choose_folder();if(p)archive.value=p;}));
    const days=textField("文件至少保留多少天再建议归档",cfg.days);days.type="number";days.min="0";days.max="3650";
    const installerDays=textField("安装包至少保留多少天再建议回收",cfg.installerDays);installerDays.type="number";installerDays.min="0";installerDays.max="3650";
    const installers=textField("安装包后缀（空格分隔）",cfg.installerExtensions.join(" "));
    const assetDirectory=textField("工程素材子目录名",cfg.assetDirectory);
    const skip=textField("保留原位的目录或文件（每行一项）",cfg.exclude.join("\n"),true);
    const ext=textField("跳过的后缀（空格分隔）",cfg.excludeExtensions.join(" "));
    const map=textField("自定义分类目录（每行一项，如 图片=照片）",
      Object.entries(cfg.mapping).map(([k,v])=>k+"="+v).join("\n"),true);
    const lines=s=>s.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
    foot.append(button("取消",close),button("保存规则",async()=>{
      draft.inboxes=lines(inboxes.value);draft.archive=archive.value.trim();draft.days=Number(days.value);
      draft.installerDays=Number(installerDays.value);draft.installerExtensions=installers.value.split(/[\s,，]+/).filter(Boolean);
      draft.assetDirectory=assetDirectory.value.trim();
      draft.exclude=lines(skip.value);draft.excludeExtensions=ext.value.split(/[\s,，]+/).filter(Boolean);
      draft.mapping={};
      for(const line of lines(map.value)){const at=line.indexOf("=");if(at<=0)throw Error("分类映射格式应为 图片=照片");draft.mapping[line.slice(0,at).trim()]=line.slice(at+1).trim();}
      await api().organizer_config(draft);close();notice="整理规则已保存";await scan();
    },"btn y"));
  }
  function gallery(group) {
    const card=node("article","org-card"),heading=node("h3","",group.title);
    const top=node("header");top.append(node("small","org-tag",labels[group.action]),node("small","",group.count+" 项 · "+sizes(group.bytes)));
    const pictures=node("div","org-previews");
    for(const p of group.preview){
      const tile=node("span","org-preview");tile.title=p.name;
      const art=node("i","",p.name.includes(".")?p.name.split(".").at(-1).slice(0,6).toUpperCase():"文件");
      tile.append(art,node("small","",p.name));
      tile.dataset.group=group.id;tile.dataset.itemId=p.id;pictures.append(tile);thumbs.observe(tile);
    }
    const path=node("div","org-path");path.append(node("small","",group.source),node("strong","",destination(group)));
    const actions=node("footer");actions.append(button("查看并选择",()=>review(group),"btn y"),
      button("暂不处理",async()=>{await api().organizer_dismiss(group.id);notice="已暂缓，可从整理规则旁恢复";await scan();},"btn"));
    card.append(top,heading,pictures,path,actions);
    return card;
  }
  const screen=node("div","org-screen");
  screen.innerHTML='<header class="org-heading"><div><small>收件箱</small><h1>文件整理台</h1><p class="org-status" role="status"></p></div><div class="org-tools"></div></header><div class="org-actions"></div><section class="org-proposals" aria-label="待确认提案"></section><section class="org-projects"><h2>近 14 天活跃项目</h2><div></div></section>';
  host.prepend(screen);
  const tools=screen.querySelector(".org-tools"),actions=screen.querySelector(".org-actions");
  const refresh=button("扫描收件箱",()=>scan(),"btn y");refresh.dataset.orgScan="";
  tools.append(refresh,button("核对重复文件",()=>{deep=true;return scan();}),button("整理规则",rules));
  const undoButton=button("撤销上次整理",()=>undo(snapshot?.history.find(b=>b.undoable)));
  const resume=button("恢复暂缓提案",async()=>{await api().organizer_dismiss(null);await scan();});
  actions.append(undoButton,button("整理记录",history),resume,button("文件库概览",openOverview));
  function paint(){
    if(!snapshot||!active)return;
    const s=snapshot;
    const uniqueFiles = s.proposedFiles;
    const waiting = s.config.installerDays === s.config.days
      ? s.waiting+" 个仍在 "+s.config.days+" 天等待期"
      : s.waiting+" 个仍在等待期（安装包 "+s.config.installerDays+" 天，归档 "+s.config.days+" 天）";
    screen.querySelector(".org-status").textContent=[notice,s.proposals.length+" 组提案 · "+uniqueFiles+" 个文件",
      s.duplicateBytes?"经校验的副本 "+sizes(s.duplicateBytes)+"（进入回收站后仍占空间）":"",
      s.protected?s.protected+" 个受保护，保留原位":"",s.waiting?waiting:"",
      s.sources.join(" / "),...s.notices].filter(Boolean).join("　·　");
    undoButton.disabled=!s.history.some(b=>b.undoable);resume.hidden=!s.skipped;
    thumbs?.disconnect();
    thumbs=new IntersectionObserver(entries=>{
      for(const e of entries)if(e.isIntersecting){
        const tile=e.target;thumbs.unobserve(tile);
        api().organizer_thumbnail(tile.dataset.group,tile.dataset.itemId).then(pic=>{
          if(!pic?.src||!tile.isConnected)return;
          const image=new Image();image.alt="";image.src=pic.src;tile.firstElementChild.replaceChildren(image);
        }).catch(()=>{});
      }
    },{root:screen});
    const list=screen.querySelector(".org-proposals");list.replaceChildren(...s.proposals.map(gallery));
    if(!s.proposals.length)list.append(node("p","org-empty","当前没有待确认提案。可调整收件箱和等待天数，或核对内容相同的副本。"));
    const projects=screen.querySelector(".org-projects>div");
    projects.replaceChildren(...s.projects.map(p=>{const b=button(p.title,()=>openProject(p),"org-project");b.title=p.anchor;return b;}));
    if(!s.projects.length)projects.append(node("p","","最近两周暂无已识别的活跃工程。"));
  }
  async function scan(explicit=true){
    if(pendingScan)await pendingScan;
    if(explicit)notice="";
    refresh.disabled=true;screen.querySelector(".org-status").textContent=deep?"正在读取候选副本并核对完整内容…":"正在读取收件箱和项目关联…";
    pendingScan=(async()=>{try{snapshot=await api().organizer_scan(deep);paint();}
      catch(e){if(active)report(e);}finally{refresh.disabled=false;pendingScan=false;}})();
    return pendingScan;
  }
  document.addEventListener("keydown",ev=>{
    if(!active||panel.open||busy||ev.repeat||ev.isComposing||ev.shiftKey||ev.altKey||!ev.ctrlKey||ev.key.toLowerCase()!=="z")return;
    if(ev.composedPath().some(el=>el.matches?.("input,textarea,[contenteditable=true]")))return;
    const batch=snapshot?.history.find(b=>b.undoable);
    if(batch){ev.preventDefault();ev.stopImmediatePropagation();undo(batch).catch(report);}
  },{capture:true,signal:life.signal});
  return {
    busy:()=>busy,
    show(visible){
      if(active===visible)return;
      active=visible;host.hidden=!visible;
      if(visible){if(snapshot)paint();else scan(false);}
      else if(panel.open&&!busy)panel.close();
    },
    dispose(){active=false;life.abort();thumbs?.disconnect();if(panel.open)panel.close();}
  };
};
