/* Shared dialog for all themes. Keep candidate IDs on the preview that produced them. */
const cleanupScanSession = {
  latest:null, pending:null,
  invalidate(){this.latest=null;this.pending=null;},
  async read(api,force){
    if(!force && this.latest)return this.latest;
    if(this.pending)return this.pending;
    this.latest=null;
    const pending=api.cleanup_scan().then(state=>{
      const snapshot={state,completed:new Date()};
      if(this.pending===pending)this.latest=snapshot;
      return snapshot;
    });
    this.pending=pending;
    try{return await pending;}
    finally{if(this.pending===pending)this.pending=null;}
  }
};
let cleanupPanelCount=0;
window.openStorageCleanup = function(c, initialFile, back, pageHost) {
  if(!initialFile && !pageHost && window.themeHost?.openCleanupPage(back))return;
  const el = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const button = (label, fn) => {
    const b = el("button", label, "button quiet");
    b.type = "button";
    b.onclick = () => Promise.resolve().then(fn).catch(c.report);
    return b;
  };
  if(!pageHost)c.dialog("空间清理", '<section data-cleanup-panel></section>');
  const host = pageHost || document.querySelector("#shared-content [data-cleanup-panel]");
  const panelId="cleanup-"+(++cleanupPanelCount);
  let released=false;
  const current = () => !released && (pageHost || (host.isConnected && dialog.open));
  const api = c.api(), fmt = c.sizeText;
  const kinds = {cache:"可清理",review:"待判断",protect:"受保护"};
  const scopes={system:"系统",software:"软件"};
  const statusNames={all:"全部状态",cache:"可清理",review:"待判断",protect:"受保护"};
  const totalBytes=files=>files.reduce((sum,r)=>sum+(r.allocated??0),0);
  const keyOf=row=>JSON.stringify([row.scope,row.owner]);
  const canMove=row=>row.kind==="cache" && typeof row.id==="string" && row.id.length>0 &&
    Number.isFinite(row.allocated) && row.allocated>=0 && sourceMap.has(keyOf(row));
  function sourceName(row){
    return row.owner==="DirectX 着色器缓存" ? "游戏和 3D 应用的图形缓存" : row.owner || row.name;
  }
  function impact(row){
    if(row.group)return row.impact||row.reason;
    if(row.owner==="DirectX 着色器缓存") return "显卡用它加快画面加载。移走后会重新生成，下次启动游戏可能短暂卡顿。";
    if(row.owner?.endsWith(" 网页缓存")) return "浏览器留存的网页资源。移走后需要重新下载，首次打开网页可能慢一些。";
    return row.impact || row.reason || "";
  }
  function fields(entries){
    const dl=el("dl",undefined,"cleanup-fields");
    for(const [label,value] of entries) dl.append(el("dt",label),el("dd",value));
    return dl;
  }
  const date = t => t ? new Date(t*1000).toLocaleString() : "未知";
  const cacheSelection=new Set(),heldSelection=new Set();
  let rows=[], held=[], kept=[], tab="cache", selected=cacheSelection, loading=false, scanned=false, message="", filter="";
  let report=[],sourceMap=new Map(),coverage={},scope="all",status="all";
  let view=0, busy=false;
  let order="size", copyJob=null;
  let overview=null,scanTime=null,needsRescan=false;
  const auditView={open:false,section:"system",query:"",onlyProblems:false};
  host.preserveOnSummon=()=>busy || Boolean(copyJob) || cacheSelection.size>0 || heldSelection.size>0;
  function stopCopies(){
    if(copyJob) api.cleanup_stop_copies(copyJob).catch(c.report);
  }
  const dialog=document.querySelector("#shared-dialog");
  function release(){
    released=true;
    dialog.removeEventListener("cancel",cancel);
    dialog.removeEventListener("close",closed);
    stopCopies();
  }
  function closed(){if(!host.isConnected || !dialog.open)release();}
  function returnToCaller(){
    release();
    back();
  }
  function stepBack(){
    if(busy)return true;
    if(needsRescan){load();return true;}
    if(overview && !host.classList.contains("clean-overview")){
      stopCopies();resumeOverview();return true;
    }
    return false;
  }
  function cancel(event){
    if(!current()){release();return;}
    if(stepBack())event.preventDefault();
    else if(back){event.preventDefault();returnToCaller();}
  }
  if(!pageHost){
    dialog.addEventListener("cancel",cancel);
    dialog.addEventListener("close",closed);
  }
  async function load(force=true) {
    if (loading || busy) return;
    loading=true;
    const previous=++view;
    statePage("正在扫描","正在核对缓存来源、文件占用和项目关联。",null,true);
    scanned=false;overview=null;cacheSelection.clear();heldSelection.clear();
    try {
      const snapshot=await cleanupScanSession.read(api,force);
      if (!current() || previous!==view) return;
      const {state,completed}=snapshot;
      scanTime=completed;
      rows=state.rows; held=state.held; kept=state.kept;
      report=(state.sources||[]).filter(s=>Object.hasOwn(scopes,s.scope) && s.owner);
      sourceMap=new Map(report.map(s=>[keyOf(s),s]));
      coverage=state.coverage||{};scanned=true;needsRescan=false;
      render();
    } catch(error) {
      if (current()) statePage("扫描未完成",String(error),button("重试",load));
    } finally { loading=false; }
  }
  const list = () => el("div",undefined,"cleanup-list");
  const tabIcons={cache:"drive",review:"search",protect:"folder",held:"archive",kept:"files"};
  const titles={...kinds,cache:"扫描结果",held:"隔离区",kept:"始终保留"};
  const tabRows=key=>key==="held"?held:key==="kept"?kept:rows.filter(r=>r.kind===key);
  function icon(name){
    const i=el("span",undefined,"clean-icon");i.innerHTML=c.icon(name);i.setAttribute("aria-hidden","true");return i;
  }
  function sectionHeading(title,description){
    const header=el("header",undefined,"clean-heading");
    header.append(el("h3",title));if(description)header.append(el("p",description));return header;
  }
  function coverageReport(audit){
    const box=el("details",undefined,"clean-coverage");
    box.dataset.coverageReport="";box.open=auditView.open;
    box.append(el("summary","扫描覆盖 · "+audit.sources.length+" 个清理来源 · "+audit.apps.length+" 条软件记录"));
    const body=el("div",undefined,"clean-coverage-body");
    const controls=el("div",undefined,"storage-choices"),search=el("input"),results=el("div");
    const tally=el("p");tally.setAttribute("role","status");
    const warning=new Set(["denied","failed","skipped"]);
    const labels={eligible:"有可清文件",excluded:"仅有待判断或受保护项",empty:"已检查，无匹配文件",
      missing:"规则位置未找到",denied:"有位置无权访问",failed:"有位置读取失败",skipped:"有位置跳过",checked:"已检查"};
    const sources=new Map(audit.sources.map(s=>[s.owner,s]));
    const headings={system:"系统来源",software:"软件来源",apps:"软件对照"};
    const help=el("p");
    function sourceDetails(s){
      const row=el("details",undefined,"clean-audit-row");
      row.dataset.coverageStatus=s.status;
      const head=el("summary");
      head.append(el("strong",s.owner),el("span",labels[s.status]),el("b",s.eligibleFiles?"可清 "+fmt(s.eligibleBytes):""));
      row.append(head);
      row.ontoggle=()=>{
        if(!row.open || row.children.length>1)return;
        row.append(el("p","可清 "+s.eligibleFiles.toLocaleString()+" 个文件 · 待判断 "+s.reviewEntries+" 项 · 受保护 "+s.protectedEntries+" 项"));
        for(const place of s.locations){
          const entry=el("div",undefined,"clean-audit-place");
          entry.append(el("strong",place.path),el("small",place.method+" · "+labels[place.status]));
          for(const error of place.problems)entry.append(el("p",error));
          if(place.patterns.length){
            const rules=el("details");rules.append(el("summary","查看识别规则"));
            for(const pattern of place.patterns)rules.append(el("code",pattern));
            entry.append(rules);
          }
          row.append(entry);
        }
      };
      return row;
    }
    function appDetails(item){
      const row=el("details",undefined,"clean-audit-row");
      row.dataset.coverageApp=item.name;
      const head=el("summary");
      head.append(el("strong",item.name),el("span",item.owners.length?"已匹配 "+item.owners.length+" 个来源":"未匹配清理规则"));
      row.append(head);
      row.ontoggle=()=>{
        if(!row.open || row.children.length>1)return;
        row.append(el("p","名称来源 · "+item.origins.join("、")));
        if(item.package)row.append(el("p","Windows 软件包 · "+item.package));
        if(!item.owners.length)row.append(el("p","当前规则未匹配这条软件记录，专属缓存占用未知。"));
        for(const owner of item.owners){const s=sources.get(owner);if(s)row.append(sourceDetails(s));}
      };
      return row;
    }
    const filter=button("",()=>{auditView.onlyProblems=!auditView.onlyProblems;draw();});
    for(const [key,label] of Object.entries(headings)){
      const nav=button(label,()=>{auditView.section=key;auditView.query="";search.value="";auditView.onlyProblems=false;draw();});
      nav.dataset.coverageSection=key;controls.append(nav);
    }
    search.type="search";search.value=auditView.query;search.setAttribute("aria-label","筛选扫描覆盖");
    search.oninput=()=>{auditView.query=search.value;draw();};
    function draw(){
      const mode=auditView.section,byApp=mode==="apps",needle=auditView.query.trim().toLowerCase();
      for(const nav of controls.querySelectorAll("[data-coverage-section]"))nav.setAttribute("aria-pressed",String(nav.dataset.coverageSection===mode));
      filter.textContent=byApp?"仅未匹配":"仅显示读取异常或跳过";
      filter.setAttribute("aria-pressed",String(auditView.onlyProblems));
      help.textContent=byApp?"对照 Windows 安装记录、开始菜单的软件包和应用索引。软件包按身份匹配，普通安装记录按名称匹配。":"展开来源可查看实际核对的位置、识别规则和读取结果。";
      search.placeholder=byApp?"查软件名称":"查来源或目录";
      const matches=byApp?audit.apps.filter(a=>(!auditView.onlyProblems || !a.owners.length) && a.name.toLowerCase().includes(needle)):
        audit.sources.filter(s=>s.scope===mode && (!auditView.onlyProblems || warning.has(s.status)) &&
          (!needle || s.owner.toLowerCase().includes(needle) || s.locations.some(p=>p.path.toLowerCase().includes(needle))));
      tally.textContent=matches.length?"共 "+matches.length+(byApp?" 条软件记录":" 个来源"):"没有符合条件的记录";
      results.replaceChildren(...matches.map(byApp?appDetails:sourceDetails));
    }
    box.ontoggle=()=>{
      auditView.open=box.open;
      if(!box.open || body.isConnected)return;
      body.append(controls,help,search,filter,tally,results);
      for(const issue of audit.issues)body.prepend(el("p",issue));
      box.append(body);draw();
    };
    return box;
  }
  function rail(){
    const side=el("aside",undefined,"clean-rail"),nav=el("nav",undefined,"clean-nav");
    nav.setAttribute("aria-label","清理分类");
    for(const [key,title] of Object.entries(titles)){
      const entries=key==="cache"?rows.filter(r=>sourceMap.has(keyOf(r))):tabRows(key);
      const files=entries.reduce((n,r)=>n+(r.group?(r.members??0):1),0);
      const unknown=entries.filter(r=>r.group && r.members==null).length;
      const count=key==="held"?entries.filter(r=>!r.unavailable).length+" 项已隔离 · "+entries.filter(r=>r.unknownCount).length+" 项待查"+(entries.some(r=>r.search)?" · 含搜索恢复记录":""):key==="kept"?entries.length+" 条记录":files.toLocaleString()+" 个文件"+(unknown?" · "+unknown+" 个目录未计数":"");
      const b=button("",()=>{stopCopies();tab=key;selected=key==="held"?heldSelection:cacheSelection;filter="";render();});
      b.setAttribute("aria-label",title+" · "+count);
      b.append(icon(tabIcons[key]),el("span",title),el("small",count));
      b.setAttribute("aria-pressed",String(tab===key));nav.append(b);
    }
    const extras=el("div",undefined,"clean-extras");
    for(const [name,label,fn] of [["refresh","重新扫描",load],["settings","Windows 存储设置",()=>api.open_system_page("storage")],...(back?[["drive","返回磁盘排行",returnToCaller]]:[])]){
      const b=button(label,fn);b.prepend(icon(name));extras.append(b);
    }
    side.append(nav,extras);return side;
  }
  function page(body,footer,category=false){
    const hadFocus=host.contains(document.activeElement);
    if(category)overview=null;
    else if(host.classList.contains("clean-overview")){
      const scroller=host.querySelector(".clean-stage");
      overview={nodes:[...host.children],scroll:scroller.scrollTop,focus:document.activeElement};
    }
    const stage=el("div",undefined,"clean-stage");
    stage.append(...body);
    host.classList.toggle("clean-overview",category);
    host.replaceChildren(...(category?[rail()]:[]),stage);
    if(footer)host.append(footer);
    if(hadFocus && host.isConnected){
      const title=stage.querySelector("h3");
      if(title){title.tabIndex=-1;title.focus({preventScroll:true});}
    }
  }
  function resumeOverview(){
    if(!scanned)return load();
    if(!overview)return render();
    ++view;
    host.classList.add("clean-overview");host.replaceChildren(...overview.nodes);
    host.querySelector(".clean-stage").scrollTop=overview.scroll;
    if(host.contains(overview.focus))overview.focus.focus({preventScroll:true});
    overview=null;
  }
  function commandBar(...buttons){
    const bar=el("div",undefined,"clean-commands");bar.append(...buttons);return bar;
  }
  function statePage(title,note,action,loading=false){
    const box=el("div",undefined,"clean-state");
    box.append(icon(loading?"refresh":"drive"),sectionHeading(title,note));
    if(loading)box.setAttribute("aria-busy","true");
    else box.setAttribute("role","status");
    page([box],action?commandBar(action):null);
  }
  function emptyState(){
    if(filter)return sectionHeading("没有找到匹配的文件","可换一个文件名、应用名或路径搜索。");
    const messages={cache:["没有可整理的缓存","下次扫描时会重新检查缓存与文件占用。"],review:["没有待判断的文件","扫描未发现需要人工复核的项目。"],
      protect:["没有列出的保护项","当前扫描中没有需要显示的保护记录。"],held:["隔离区是空的","移入隔离区的文件会出现在这里，可以恢复到原位置。"],kept:["还没有标记保留的文件","打开文件详情，选择「始终保留」即可添加。"]};
    return sectionHeading(...messages[tab]);
  }
  function render() {
    ++view;
    const controls=el("div",undefined,"storage-choices");
    const search=el("input"); search.type="search";search.placeholder="搜索应用、文件名、路径或原因"; search.value=filter;
    search.setAttribute("aria-label",search.placeholder);
    const content=list(), actions=commandBar();
    if(pageHost && tab==="cache")content.classList.add("clean-bricks");
    const source=tab==="cache"?rows.filter(r=>sourceMap.has(keyOf(r)) && (scope==="all"||r.scope===scope)):tabRows(tab);
    const selectable=r=>tab==="cache"?canMove(r):tab==="held" && !!r.id && !r.unavailable && !r.search;
    if(tab==="review") {
      for(const [key,label] of [["size","占用最大"],["last","最早主动打开"],["opens","主动打开最少"]]){
        const sort=button(label,()=>{order=key;render();});
        sort.setAttribute("aria-pressed",String(key===order));controls.append(sort);
      }
      source.sort((a,b)=>order==="size"?b.size-a.size:
        (a.last==null)-(b.last==null) || (a[order]||0)-(b[order]||0) || b.size-a.size);
    }
    let visible=[],options=[];
    const selectionCount=el("strong");
    selectionCount.id=panelId+"-selected";
    selectionCount.setAttribute("role","status");
    selectionCount.setAttribute("aria-atomic","true");
    const all=button("选择全部结果",()=>{for(const r of options)selected.add(r.id);draw();});
    const none=button("取消选择",()=>{selected.clear();draw();all.focus();});
    const verbs=tab==="cache"?[["move","隔离"],["clean","移入回收站"]]:[["restore","恢复"],["export","导出"],["recycle","移入回收站"]];
    const commands=verbs.map(([action,label])=>{
      const b=button(label,()=>confirmAction(action));
      b.setAttribute("aria-describedby",selectionCount.id);
      if(action==="move")b.classList.add("primary");
      if(action==="clean" || action==="recycle")b.classList.add("clean-danger");
      return {action,label,b};
    });
    if(["cache","held"].includes(tab))actions.append(selectionCount,all,none,...commands.map(cmd=>cmd.b));
    function updateActions(){
      if(!["cache","held"].includes(tab))return;
      all.disabled=!options.length;none.hidden=!selected.size;
      const bytes=fmt(totalBytes((tab==="held"?held:rows).filter(r=>selected.has(r.id))));
      const text="已选 "+selected.size+" 项 · "+bytes;
      if(selectionCount.textContent!==text)selectionCount.textContent=text;
      for(const {action,label,b} of commands){
        b.textContent=(action==="clean" || action==="recycle"?"所选项移入回收站":label+"所选")+" ("+selected.size+")";
        b.disabled=!selected.size||action==="restore"&&source.some(r=>r.purging&&selected.has(r.id));
      }
    }
    function fileLine(row,onChange){
        const line=el("div",undefined,"cleanup-line");
        if(selectable(row)){
          const select=el("input");select.type="checkbox";select.checked=selected.has(row.id);
          select.setAttribute("aria-label","选择 "+row.name);
          select.onchange=()=>{if(select.checked)selected.add(row.id);else selected.delete(row.id);onChange?.();updateActions();};
          line.append(select);
        }
        const b=button("",()=>tab==="held"?showHeld(row):details(row));
        const amount=tab==="cache" ? row.kind==="protect"?"不计入占用":row.allocated==null?"占用未知":fmt(row.allocated)
          : row.allocated!=null||row.size!=null?fmt(row.allocated??row.size):"";
        b.classList.add("cleanup-file");
        const name=row.group?sourceName(row)+" · "+(row.members!=null?row.members.toLocaleString()+" 个文件":"整组缓存"):tab==="cache"?row.name:sourceName(row);
        b.append(el("strong",name),el("span",amount));
        if(tab==="cache")b.firstElementChild.prepend(el("span",statusNames[row.kind]||"状态未知","clean-file-status"));
        if(row.reason)b.append(el("small",row.reason));
        if(tab==="held" && row.search)b.append(el("small","搜索恢复记录 · "+searchStatus(row)));
        else if(tab==="held" && (row.purging||row.unavailable))b.append(el("small",row.unavailable?"无法确认隔离位置，记录已保留。":"旧清理中断，可复核剩余缓存。"));
        b.append(el("small",row.path,"cleanup-path"));
        line.append(b);
        if(tab==="kept") line.append(button("取消保留",async()=>{await api.cleanup_keep(row.path,row.access,false);cleanupScanSession.invalidate();await load();}));
        return line;
    }
    function fileList(parent,files,changed){
      let pos=0;
      const next=button("显示更多文件",append);
      function append(){
        next.remove();
        for(const row of files.slice(pos,pos+80))parent.append(fileLine(row,changed));
        pos+=80;
        if(pos<files.length)parent.append(next);
      }
      append();
    }
    function groupCard(stats,files){
      const card=el("section",undefined,"cleanup-group");
      card.dataset.source=stats.owner;card.dataset.scope=stats.scope;
      const eligible=files.filter(selectable);
      const groupSelect=el("input");groupSelect.type="checkbox";
      groupSelect.disabled=!eligible.length;
      groupSelect.setAttribute("aria-label","选择"+sourceName(stats)+"当前结果中的 "+eligible.length+" 个可清项");
      const head=el("div",undefined,"cleanup-group-head");
      const glyph=icon(stats.scope==="system"?"drive":"apps");glyph.classList.add("clean-source-icon");
      head.append(groupSelect,glyph,el("h3",sourceName(stats)),el("strong","来源可清 "+fmt(stats.eligibleBytes),"cleanup-size"));
      const metrics=el("div",undefined,"clean-source-metrics");
      metrics.append(el("span",scopes[stats.scope]+" · 可清 "+stats.eligibleCount.toLocaleString()+" 项"));
      const unknown=stats.unknownReviewCount?" · "+stats.unknownReviewCount+" 项占用未知":"";
      metrics.append(el("span","待判断 "+stats.reviewCount.toLocaleString()+" 项 · 已测 "+fmt(stats.reviewBytes)+unknown),
        el("span","受保护 "+stats.protectedCount.toLocaleString()+" 项 · 已排除"));
      const detail=el("details"),summary=el("summary","查看 "+files.length.toLocaleString()+" 个"+(filter||status!=="all"?"匹配":"")+"项目");
      const items=list();detail.append(summary,items);
      function sync(){
        const count=eligible.reduce((n,r)=>n+Number(selected.has(r.id)),0);
        card.classList.toggle("is-selected",count>0);
        groupSelect.checked=count>0&&count===eligible.length;groupSelect.indeterminate=count>0&&count<eligible.length;
      }
      groupSelect.onchange=()=>{
        for(const r of eligible){if(groupSelect.checked)selected.add(r.id);else selected.delete(r.id);}
        items.querySelectorAll('input[type=checkbox]').forEach(box=>box.checked=groupSelect.checked);
        sync();updateActions();
      };
      head.onclick=e=>{if(e.target!==groupSelect && !groupSelect.disabled)groupSelect.click();};
      detail.ontoggle=()=>{if(detail.open && !items.childElementCount)fileList(items,files,sync);};
      sync();card.append(head,metrics);
      const example=eligible[0]||files[0];
      const note=example && (eligible.length?impact(example):example.reason||example.impact);
      if(note)card.append(el("p",note));
      if(stats.manager && !eligible.length && stats.reviewCount){
        const help=el("details",undefined,"clean-browser-help");
        help.append(el("summary","如何在 "+stats.manager.name+" 中清理"),
          el("p","打开浏览器，在对应的用户配置中按 Ctrl + Shift + Delete，选择时间范围，只勾选缓存。也可以在地址栏输入 "+stats.manager.url+"。"),
          button("打开 "+stats.manager.name,()=>api.cleanup_open_browser(stats.manager.key)));
        card.append(help);
      }
      if(files.length)card.append(detail);
      return card;
    }
    function draw(){
      const needle=filter.trim().toLowerCase();
      visible=source.filter(r=>(tab!=="cache"||status==="all"||r.kind===status) &&
        [r.path,r.owner,sourceName(r),r.reason].join(" ").toLowerCase().includes(needle));
      options=visible.filter(selectable);
      content.replaceChildren();
      if(tab==="cache"){
        const groups=new Map();
        for(const r of visible){
          const key=keyOf(r);
          if(!groups.has(key))groups.set(key,[]);
          groups.get(key).push(r);
        }
        const sources=report.filter(s=>(scope==="all"||s.scope===scope) && (groups.has(keyOf(s))||(!needle&&status==="all")))
          .sort((a,b)=>b.eligibleBytes-a.eligibleBytes||b.reviewBytes-a.reviewBytes||a.owner.localeCompare(b.owner));
        for(const stats of sources)content.append(groupCard(stats,groups.get(keyOf(stats))||[]));
        if(!sources.length)content.append(sectionHeading(needle||status!=="all"?"没有符合条件的来源":"本次没有识别到相关来源"));
      }else{
        fileList(content,visible);
        if(!visible.length)content.append(emptyState());
      }
      updateActions();
    }
    search.onkeydown=e=>{if(e.key==="Enter")e.preventDefault();};
    search.oninput=()=>{filter=search.value;draw();};
    const descriptions={review:"查看用途和项目关联，再决定是否保留。",protect:"已从清理范围排除。打开文件可以查看保护原因。",held:"可恢复到原位置，或移入 Windows 回收站。",kept:"你标记的保留项会在每次清理前重新核对。"};
    const top=sectionHeading(titles[tab],descriptions[tab]);
    if(tab==="held"){
      const amount=(records,key)=>records.length+" 项 · "+fmt(records.reduce((n,r)=>n+(r[key]||0),0));
      top.append(fields([["已核验留在隔离区",amount(held.filter(r=>r.heldCount),"heldBytes")],
        ["位置待查（记录占用）",amount(held.filter(r=>r.unknownCount),"unknownBytes")]]));
    }
    if(tab==="cache"){
      top.classList.add("clean-scan-summary");
      const total=report.reduce((sum,s)=>sum+s.eligibleBytes,0);
      top.replaceChildren(el("h3","已核验可清容量 · 已排除保护项"),el("strong",fmt(total),"clean-scan-total"));
      const switches=el("div",undefined,"clean-scope-options");
      for(const [key,label] of Object.entries(scopes)){
        const subset=report.filter(s=>s.scope===key);
        const size=subset.reduce((sum,s)=>sum+s.eligibleBytes,0);
        const measured=size+subset.reduce((sum,s)=>sum+s.reviewBytes,0);
        const unknown=subset.reduce((sum,s)=>sum+s.unknownReviewCount,0);
        const b=button("",()=>{scope=key;status="all";filter="";render();});
        b.dataset.cleanScope=key;b.setAttribute("aria-pressed",String(scope===key));
        b.append(icon(key==="system"?"drive":"apps"),el("span",label),el("strong","可清 "+fmt(size)),
          el("small",subset.length.toLocaleString()+" 项来源 · 已测占用 "+fmt(measured)+(unknown?" · "+unknown+" 项未测":"")));switches.append(b);
      }
      top.append(switches);
      const scanInfo=el("details",undefined,"clean-scan-info");
      const volumes=(coverage.indexedDrives||[]).join("、");
      const count=Number.isFinite(coverage.indexedCount)?" · "+coverage.indexedCount.toLocaleString()+" 项":"";
      const issues=coverage.issues||[];
      scanInfo.append(el("summary","扫描于 "+scanTime.toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit"})+" · 扫描范围"+(volumes?" · 索引盘 "+volumes:"")+(issues.length?" · "+issues.length+" 项提示":"")));
      scanInfo.append(el("p","本次列出 "+report.length+" 个来源。在线盘符："+((coverage.drives||[]).join("、")||"未知")+"。全盘索引："+(volumes||"暂无盘符记录")+count+"。受保护文件不计入可清容量。"));
      if(coverage.indexedAt)scanInfo.append(el("p","索引更新时间："+coverage.indexedAt));
      for(const issue of issues)scanInfo.append(el("p",typeof issue==="string"?issue:[issue.path,issue.reason||issue.message].filter(Boolean).join(" · ")));
      top.append(scanInfo);
      if(coverage.audit)top.append(coverageReport(coverage.audit));
      if(scope==="system" && Array.isArray(coverage.recycle)){
        const bin=el("section",undefined,"clean-recycle"),detail=el("details");
        detail.append(el("summary","回收站 · 由 Windows 管理"));
        for(const drive of coverage.recycle){
          detail.append(el("p",drive.drive+" · "+drive.count.toLocaleString()+" 项 · "+fmt(drive.bytes)));
        }
        if(!coverage.recycle.length)detail.append(el("p","本次未取得回收站占用。"));
        detail.append(el("p","回收站单独列示，不计入可清或待判断容量。"));
        bin.append(detail,button("打开回收站",()=>api.open_system_page("recycle")));top.append(bin);
      }
    }
    const toolbar=el("div",undefined,"clean-tools"),label=el("label",undefined,"clean-search");
    label.append(icon("search"),search);toolbar.append(el("h4",tab==="cache"?(scopes[scope]||"全部")+"来源":"文件明细"),label);
    if(tab==="cache"){
      const reset=button("全部来源",()=>{scope="all";status="all";filter="";render();});
      reset.dataset.cleanScope="all";reset.setAttribute("aria-pressed",String(scope==="all"));
      controls.append(reset);
      for(const [key,name] of Object.entries(statusNames)){
        const b=button(name,()=>{status=key;render();});
        b.dataset.cleanStatus=key;b.setAttribute("aria-pressed",String(status===key));controls.append(b);
      }
    }
    const blocks=[top,toolbar];if(controls.childElementCount)blocks.push(controls);blocks.push(content);
    page(blocks,["cache","held"].includes(tab)?actions:null,true);draw();
  }
  function searchStatus(row){
    return ({staged:"暂存对象已核验，可复位原名",unknown:"位置待查",original:"已核验原位置",bin:"已核验回收站对象"})[row.status];
  }
  function showHeld(row){
    const notice=row.search?searchStatus(row):row.unavailable?"无法确认隔离位置，记录已保留。":row.purging?"旧清理中断，可复核剩余缓存。":"已隔离，可恢复到原位置，或导出到同卷安全目录。";
    const actions=commandBar(button("返回隔离区",resumeOverview));
    if(row.search){
      actions.append(button("核验并复位原名",async()=>{
        try{await api.bento_restore_search(row.id);cleanupScanSession.invalidate();await load();}
        catch(e){statePage("未能复位原名",String(e),button("返回记录",()=>showHeld(row)));}
      }));
      actions.append(button("打开回收站",()=>api.open_system_page("recycle")));
    }
    const info=[[row.group?"缓存目录":"文件名",row.name],["原位置",row.path],["暂存位置",row.location||""],
      ["记录的占用",fmt(row.allocated)]];
    if(row.receipt)info.push(["Shell 回执位置",row.receipt]);
    if(row.exportTarget)info.push(["导出记录位置",row.exportTarget]);
    if(row.search && ["bin","unknown"].includes(row.status))info.push(["恢复方法","在 Windows 回收站按暂存名和原目录找到该项并还原，再点「核验并复位原名」。"]);
    page([sectionHeading(sourceName(row),notice),fields(info)],actions);
  }
  async function details(item){
    const leave=initialFile?(back ? returnToCaller : ()=>dialog.close()):resumeOverview;
    const returnButton=()=>button(initialFile && !back?"关闭":"返回",()=>{stopCopies();return leave();});
    const serial=++view;
    statePage("正在核对文件","读取使用记录和已知关联。",null,true);
    let r;
    try {r=item.key ? await api.cleanup_entry(item.key) : await api.cleanup_inspect(item.path,item.access);}
    catch(e){if(current()&&serial===view)statePage("无法读取文件",String(e),returnButton());return;}
    if(!current()||serial!==view)return;
    const scannedFile=rows.find(row=>row.path===r.path);
    const tools=el("div",undefined,"storage-choices");
    tools.append(button("在文件夹中显示",()=>api.disk_file_action("locate",r.path,r.access)),
      button(r.kept?"取消始终保留":"始终保留",async()=>{await api.cleanup_keep(r.path,r.access,!r.kept);cleanupScanSession.invalidate();scanned=false;await details(r);}));
    if(r.kind==="protect" && /游戏|运行库/.test(r.reason))tools.append(button("管理已安装应用",()=>api.open_system_page("apps")));
    const copies=list();
    if(!r.group && r.size>0 && !/离线|链接/.test(r.reason))tools.append(button("核验相同内容副本",async()=>{
      if(copyJob) return;
      const ticket=++view;
      copies.textContent="正在按大小筛选并逐份核验 SHA-256…";
      copyJob=Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
      copies.append(button("停止核验",stopCopies));
      let state;
      try {state=await api.cleanup_copies(r.path,r.access,copyJob);}
      catch(error){if(current()&&ticket===view)copies.textContent="核验失败 · "+String(error);return;}
      finally {copyJob=null;}
      if(!current()||ticket!==view)return;
      if(state.cancelled){copies.textContent="已停止核验";return;}
      copies.replaceChildren(el("p","已核验 "+state.matches.length+" 个内容相同的独立文件 · 跳过 "+state.skipped+" 项"));
      for(const other of state.matches)copies.append(button(other.path,()=>details(other)));
    }));
    const summary=sectionHeading(sourceName(r),r.kind==="cache"?impact(r):r.reason);
    summary.prepend(el("span",kinds[r.kind],"clean-status"));
    page([summary,
      fields([[r.group?"缓存目录":"文件名",r.name],["完整路径",r.path],...(r.group && r.members!=null?[["包含文件",r.members.toLocaleString()+" 个"]]:[]),
        ...(!r.group||r.kind!=="protect"?[["文件大小",fmt(r.size)]]:[]),
        ...(!r.group?[["当前磁盘占用（主数据流）",r.currentAllocated==null?"暂未取得":fmt(r.currentAllocated)],
          ...(r.hardLinks>1?[["共享数据",r.hardLinks+" 个硬链接共用这份空间"]]:[])]:[]),
        ...(scannedFile?.allocated!=null?[["扫描时磁盘占用",fmt(scannedFile.allocated)]]:[]),["系统记录的最近访问",date(r.accessed)],
        ["从 IndexDesk 打开",r.last?r.opens+" 次 · 最近 "+date(r.last):"尚无记录，其他程序的使用次数未知"],
        ["关联项目或固定项",r.projects.length?r.projects.join("、"):"当前索引中未找到关联"]]),tools,copies],
      commandBar(returnButton()));
  }
  function confirmAction(action){
    const files=(["move","clean"].includes(action)?rows.filter(canMove):held).filter(r=>selected.has(r.id));
    const ids=files.map(file=>file.id);
    if(!ids.length)return;
    const total=files.reduce((a,r)=>a+(r.allocated||0),0);
    const label={move:"移入隔离区",clean:"移入回收站",restore:"恢复到原位置",export:"导出到安全目录",recycle:"移入回收站"}[action];
    const review=list();
    const reviewBox=el("details",undefined,"clean-review");
    reviewBox.ontoggle=()=>{
      if(!reviewBox.open || review.childElementCount)return;
      let pos=0;
      const more=button("显示更多文件",append);
      function append(){
        more.remove();
        for(const r of files.slice(pos,pos+80))review.append(fields([["文件",sourceName(r)],["完整路径",r.path],["占用",fmt(r.allocated||0)]]));
        pos+=80;
        if(pos<files.length)review.append(more);
      }
      append();
    };
    reviewBox.append(el("summary","查看完整清单（"+files.length+" 项）"),review);
    const recycleNote="确认后会重新检查保护和占用状态。移入 Windows 回收站的内容仍占用磁盘，回收失败会保留隔离记录。";
    const notes={clean:recycleNote,recycle:recycleNote,move:"文件仍占用磁盘，可在隔离区恢复。",restore:"原位置有同名文件时会跳过。",export:"选择同卷目录后按身份移出隔离区。目标已有同名项时跳过。"};
    const heading=sectionHeading(label,notes[action]);
    const amountSummary=el("strong",files.length+" 项 · "+fmt(total));
    amountSummary.id=panelId+"-amount";
    heading.querySelector("p").id=panelId+"-consequence";
    const description=amountSummary.id+" "+panelId+"-consequence";
    heading.querySelector("h3").setAttribute("aria-describedby",description);
    const groups=new Map();
    for(const file of files){
      const owner=file.owner?sourceName(file):"所选文件";
      groups.set(owner,(groups.get(owner)||0)+(file.allocated||0));
    }
    const breakdown=fields([...groups].map(([owner,bytes])=>[owner,fmt(bytes)]));
    const commit=button("确认"+label,async()=>{
        if(busy)return;busy=true;host.setAttribute("data-cleanup-busy","");
        statePage("正在"+label,"逐项重新验证文件状态。",null,true);
        try{
          cleanupScanSession.invalidate();
          const result=await api.cleanup_apply(ids,action);
          const done=result.filter(r=>r.ok),failed=result.filter(r=>!r.ok);
          const doneBytes=done.reduce((sum,r)=>sum+r.bytes,0);
          const heldBytes=result.reduce((sum,r)=>sum+(r.heldBytes||0),0);
          const requested=new Map(files.map(f=>[f.id,f]));
          const skippedBytes=r=>Math.max(0,(requested.get(r.id)?.allocated||0)-(r.bytes||0));
          const unfinished=failed.reduce((sum,r)=>sum+skippedBytes(r),0);
          message=label+" "+done.length+" 项 · 未完成 "+failed.length+" 项";
          if(current()){
            const amounts=[["确认时所选",files.length+" 项 · "+fmt(total)],
              ["已核验留在隔离区",result.reduce((n,r)=>n+(r.heldCount||0),0)+" 项 · "+fmt(heldBytes)],
              ["位置待查",result.reduce((n,r)=>n+(r.unknownCount||0),0)+" 项 · "+fmt(result.reduce((n,r)=>n+(r.unknownBytes||0),0))]];
            if(action==="clean" || action==="recycle")amounts.push(["已移入回收站",fmt(doneBytes)]);
            if(action==="export")amounts.push(["已导出",fmt(doneBytes)]);
            if(action==="restore")amounts.push(["已恢复到原位置",fmt(doneBytes)]);
            if(failed.length)amounts.push(["未完成部分（按确认时估算）",fmt(unfinished)]);
            const log=list();
            for(const r of failed){
              const file=requested.get(r.id);
              log.append(el("p",[file?.path || r.name,r.reason,"未完成约 "+fmt(skippedBytes(r))].filter(Boolean).join(" · ")));
            }
            const resultHeading=sectionHeading("处理结果",message);
            resultHeading.querySelector("p").id=panelId+"-outcome";
            resultHeading.querySelector("h3").setAttribute("aria-describedby",panelId+"-outcome");
            page([resultHeading,fields(amounts),log],commandBar(button("返回清理中心",load)));
          }
        }catch(e){if(current())statePage("操作未完成",String(e),button("重新扫描",load));}
        finally{
          cleanupScanSession.invalidate();needsRescan=true;overview=null;scanned=false;
          cacheSelection.clear();heldSelection.clear();busy=false;host.removeAttribute("data-cleanup-busy");
        }
      });
    commit.classList.add(["recycle","clean"].includes(action)?"clean-danger":"primary");
    commit.setAttribute("aria-describedby",description);
    page([heading,breakdown,reviewBox],commandBar(amountSummary,button("返回修改",resumeOverview),commit));
  }
  if(initialFile) details(initialFile); else load(false);
  return {back:stepBack,release,busy:()=>busy,
    resume(){if(scanned && scanTime!==cleanupScanSession.latest?.completed)load(false);}};
};
