window.themeHost.register("terminal",(root,c) => {
  const state = c.state, filters = c.viewFilters();
  const $ = selector => root.querySelector(selector);
  const selectedKeys = state.marked || (state.marked = new Map());
  const count = value => (value || 0).toLocaleString("zh-CN");
  const order = {"最近修改":"mtime↓","名称 A–Z":"name↑","从大到小":"size↓"};
  let sub = {folders:[],formats:[]}, subKey = "", epoch = 0, active = 2, previousKey = 0, pendingJump = "", expandedFolders = false;
  root.innerHTML = `<div class="bar"><span class="inv">FILELIB</span><span><button data-mode="browse">1:浏览</button></span>
    <span><button data-mode="search">2:搜索</button></span><span><button data-mode="apps">3:应用</button></span>
    <span><button data-mode="stats">4:统计</button></span><span class="sp"></span>
      <span><button data-action="theme">主题</button></span><span><button data-action="settings">设置</button></span>
    <span data-disk></span><span class="inv" data-total>0</span><span class="clock" data-clock></span></div>
    <div class="path"><div class="current-path" data-path></div><div class="settings">
      <select data-format-select aria-label="格式"></select><select data-order aria-label="排序"></select>
      <button data-clear>清除</button></div></div>
    <div class="cols"><div class="col" data-col="0"></div><div class="col" data-col="1"></div>
      <div class="col files" data-col="2"></div><div class="pv" data-col="3"></div></div>
    <div class="status"><span>已标记 <b data-marked>0</b> 项 <span data-mark-size></span></span><span data-current></span>
      <span class="theme-status" data-progress></span></div>
    <div class="cmd"><span data-prompt>:</span><input data-search aria-label="命令或搜索" placeholder="open · locate · project · resume · sort · theme · export · refresh"><div class="keys">
      <span><b>hjkl</b> 移动</span><span><b>/</b> 搜索</span><span><b>space</b> 标记</span><span><b>gg</b> 顶部</span>
      <span><button data-action="export"><b>↧</b> 导出</button></span>
      <span><button data-action="refresh"><b>↻</b> 刷新</button></span><span><button data-command><b>:</b> 命令</button></span><span><button data-help><b>?</b> 帮助</button></span></div></div>`;
  let mode = "search", ranked=true;
  filters.typeFirst=Boolean(state.filters.text);
  const input = $("[data-search]");
  input.placeholder="输入文件名、路径或应用";input.value=state.filters.text;$("[data-prompt]").textContent="/";
  function edit(type) {
    mode = type;
    $("[data-prompt]").textContent = type === "search" ? "/" : ":";
    input.placeholder = type === "search" ? "输入文件名、路径或应用" : "open · locate · project · resume · sort · theme · export · refresh";
    input.value = type === "search" ? state.filters.text : "";
    input.focus();
    input.select();
  }
  function clock() {
    $("[data-clock]").textContent = new Date().toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit"});
  }
  const interval = setInterval(clock,1000);
  clock();
  function heading(value) { return `<h6>${c.safe(value)}</h6>`; }
  function row(label, action, value, number, on = false) {
    const compact = number >= 1000 ? (number / 1000).toFixed(number >= 10000 ? 0 : 1)+"k" : count(number);
    return `<div class="r${on?" par":""}" tabindex="0" role="button" data-${action}="${c.safe(value)}">
      <span class="k">${on?"›":"·"}</span><span class="n">${c.safe(label)}</span><span class="c" title="${count(number)}">${compact}</span></div>`;
  }
  function navigation() {
    const files = c.files(), apps = c.programs();
    const sum = records => records.reduce((total, item) => total+item.count,0);
    $("[data-col='0']").innerHTML = heading("LIBRARY") + [
      ["全部内容","|",c.total()],
      ["文件","文件|",sum(files)],
      ["应用","应用|",sum(apps)],
    ].map(([label,value,amount])=>row(label,"group",value,amount,value === state.view.kind+"|"+state.view.category)).join("")+
      heading("TYPE")+files.filter(item=>item.count || item.name===state.view.category).map(item=>row(item.name,"group","文件|"+item.name,item.count,item.name===state.view.category)).join("")+
      heading("APPS")+apps.map(item=>row(item.name,"group","应用|"+item.name,item.count,item.name===state.view.category)).join("");
    $("[data-disk]").textContent = (state.data?.roots || "本机")+" ● "+(state.data?.ready?"ONLINE":"INDEX");
    $("[data-total]").textContent = count(c.total());
    $("[data-format-select]").innerHTML = c.form(c.formatChoices());
    $("[data-format-select]").value = state.filters.extension;
    c.opts(root,"[data-order]",state.filters.text?{"相关度":"相关度",...order}:order,ranked&&state.filters.text?"相关度":state.filters.order);
  }
  function groups() {
    const box = $("[data-col='1']");
    const folders = expandedFolders ? sub.folders : sub.folders.slice(0,8);
    box.innerHTML = heading("按文件夹 / FOLDERS") + folders.map(([path,n])=>row(
      path.split("\\").slice(-2).join("\\"), "folder",path,n,filters.folder===path,
    )).join("") + (sub.folders.length>8?`<button class="clean folder-more" data-more-folders>${expandedFolders?"收起文件夹":"更多文件夹 +"+(sub.folders.length-8)}</button>`:"") + heading("按格式 / FORMATS") + sub.formats.map(([ext,n])=>row(
      "."+ext,"format",ext,n,state.filters.extension===ext,
    )).join("");
    $("[data-progress]").dataset.idle = state.view.name+" "+count(state.result?.count)+(sub.size?" · "+c.sizeText(sub.size):"");
    for (const item of box.querySelectorAll("[data-folder]")) item.title = item.dataset.folder;
  }
  function loadGroups() {
    const f = c.currentFilter();
    const key = JSON.stringify([f.kind,f.category,f.text,f.dateFrom,f.dateUntil,f.hidden,f.extension,f.folder]);
    if (!state.data?.ready || key===subKey) return;
    subKey=key;
    const serial=++epoch;
    c.api().subgroups(f).then(data => {
      if (root.isConnected && serial===epoch) { sub=data; groups(); c.stripe(root); }
    }).catch(c.report);
  }
  function records(batch, backwards=false) {
    const box = $("[data-col='2']");
    const header = `<div class="r hd"><span></span><span>NAME</span><span class="s">SIZE</span><span>MTIME</span></div>`;
    const items = batch || state.items || [];
    if (!batch) {box.scrollTop=0; box.innerHTML=header;}
    const rows=document.createElement("div");
    rows.innerHTML=items.map(item =>
      `<div class="r"><span class="k">›</span><span class="n">${c.safe(item.name)}</span>
      <span class="s">${c.safe(item.sizeText || "—")}</span><span>${c.safe(item.dateText?.slice(5,10) || "—")}</span></div>`).join("");
    rows.querySelectorAll(".r").forEach((element,i)=>{
      const entry=items[i];
      c.bindEntry(element,entry,{singleClick:entry.kind==="应用",selectOnFocus:true});
      if(entry.kind==="应用")c.bindImage(element.firstElementChild,entry,{natural:true});
    });
    if (backwards) box.firstElementChild.after(...rows.children); else box.append(...rows.children);
    if (!items.length) box.insertAdjacentHTML("beforeend",`<p class="theme-empty">${state.data?.ready?"没有匹配项":"正在加载索引…"}</p>`);
    if (pendingJump && items.length) {
      const last = pendingJump === "last";
      pendingJump="";
      c.select(items[last ? items.length-1 : 0]);
      if (last) box.scrollTop = box.scrollHeight;
      else box.scrollTop = 0;
    } else if (!state.selected && items.length) c.select(items[0]);
    details();
  }
  function details() {
    const item = state.selected;
    for (const row of root.querySelectorAll("[data-item]")) {
      row.classList.toggle("on",row.dataset.item===item?.key);
      row.classList.toggle("mk",selectedKeys.has(row.dataset.item));
    }
    const preview = $("[data-col='3']");
    $("[data-marked]").textContent = count(selectedKeys.size);
    $("[data-mark-size]").textContent = selectedKeys.size?" · "+c.sizeText([...selectedKeys.values()].reduce((total,item)=>total+(item.size || 0),0)):"";
    $("[data-current]").textContent = item ? "选中 "+item.name : "选中 —";
    $("[data-path]").innerHTML = `~ / <b>${c.safe(state.view.name)}</b>${filters.folder?" / "+c.safe(filters.folder):""}
      ${item?" / <b>"+c.safe(item.name)+"</b>":""}`;
    preview.innerHTML = item ? `<div class="img theme-thumb">${c.icon(c.iconFor(item))}</div>
      <dl class="meta"><dt>name</dt><dd>${c.safe(item.name)}</dd><dt>path</dt><dd>${c.safe(item.target || item.path)}</dd>
      ${item.sizeText?`<dt>size</dt><dd>${c.safe(item.sizeText)} (${count(item.size)} B)</dd>`:""}
      ${item.dateText?`<dt>mtime</dt><dd>${c.safe(item.dateText)}</dd>`:""}
      <dt>type</dt><dd>${c.safe(item.category)}</dd></dl><div class="ascii">
      <button data-action="open">[o]打开</button> <button data-action="locate" ${item.locatable?"":"disabled"}>[l]定位</button>
      ${item.kind==="文件" && item.locatable?'<button data-assign-file>归入项目</button> ':""}<button data-batch-copy>[y]复制路径</button> <button data-mark>[space]标记</button></div>` : '<div class="ascii">选择文件查看预览</div>';
    preview.querySelector("[data-assign-file]")?.addEventListener("click",()=>window.projectView.attachFile(root,c,item));
    if (item) c.bindImage(preview.querySelector(".img"),item,{always:true});
    root.querySelectorAll(".cols [data-col]").forEach(col=>col.classList.toggle("term-active",Number(col.dataset.col)===active));
  }
  function mark() {
    const item=state.selected;
    if (!item) return;
    if (selectedKeys.has(item.key)) selectedKeys.delete(item.key);
    else if (selectedKeys.size<600) selectedKeys.set(item.key,item);
    else c.notify("一次最多标记 600 项",true);
    details();
  }
  function copy() {
    if (!selectedKeys.size) { c.buttons("copy"); return true; }
    c.api().copy_items([...selectedKeys.keys()]).then(()=>c.notify("已复制 "+selectedKeys.size+" 条路径")).catch(c.report);
    return true;
  }
  function exportItems() {
    if (state.activeJob) return;
    const f=selectedKeys.size ? {keys:[...selectedKeys.keys()],order:state.filters.order} : c.currentFilter();
    c.api().export(f).then(saved=>{if(saved)c.notify("已导出文件");}).catch(c.report);
  }
  function help() {
    c.dialog("键盘流分栏 · 键位",`
      <div><b>h j k l / 方向键</b> 移动 · <b>Enter / o</b> 打开 · <b>文件栏 l</b> 定位</div>
      <div><b>y</b> 复制路径 · <b>Space</b> 标记 · <b>/</b> 搜索 · <b>gg / G</b> 首项或末项</div>
      <div><b>:</b> 命令 · <b>:sort name|size|mtime</b> 排序 · <b>:theme id</b> 主题</div>
      <div><b>:project 素材名</b> 查找关联项目 · <b>:resume</b> 继续上次项目</div>
      <div><b>:open :locate :export :refresh</b> 文件操作 · <b>Ctrl+1…5</b> 选择主题</div>`);
  }
  function move(delta) {
    const column=$("[data-col='"+active+"']");
    if (active===2) { c.focusEntry(delta,column); return; }
    const items=[...column.querySelectorAll(".r[tabindex],button")];
    if (!items.length) return;
    const index=items.indexOf(root.getRootNode().activeElement);
    items[Math.min(items.length-1,Math.max(0,index+delta))].focus();
  }
  function changeColumn(delta) {
    active=Math.max(0,Math.min(3,active+delta));
    details();
    const column=$("[data-col='"+active+"']");
    (column.querySelector(".on,[tabindex],button") || input).focus({preventScroll:true});
  }
  function jump(last) {
    const page=last?Math.max(0,Math.ceil((state.result?.count || 1)/(state.result?.pageSize || 60))-1):0;
    pendingJump=last?"last":"first";
    if (page!==state.page) c.turn(page-state.page);
    else records();
  }
  function command() {
    const [word,...rest]=input.value.trim().replace(/^:/,"").split(/\s+/);
    const arg=rest.join(" ");
    if (word==="open" || word==="locate" || word==="refresh") c.buttons(word);
    else if (word==="project") window.openProjects(null,arg || state.filters.text);
    else if (word==="resume") {
      window.projectView.lastVisit().then(project => {
        if (!root.isConnected) return;
        if (project) window.openProjects(project);
        else c.notify("还没有访问过的项目");
      }).catch(c.report);
    } else if (word==="export") exportItems();
    else if (word==="sort" && {name:1,size:1,mtime:1}[arg]) {
      ranked=false;filters.typeFirst=false;state.filters.order={name:"名称 A–Z",size:"从大到小",mtime:"最近修改"}[arg]; c.request();
    } else if (word==="theme") {
      if (!arg) c.buttons("theme"); else window.themeHost.switchTo(arg);
    } else if (word) c.notify("无法识别命令 :"+word,true);
    input.blur();
  }
  root.addEventListener("click",event => {
    const target=event.target.closest("[data-group],[data-folder],[data-format],[data-mode],[data-help],[data-command],[data-more-folders],[data-mark],[data-batch-copy],[data-clear],[data-action=export]");
    const column=event.target.closest("[data-col]");
    if(column) active=Number(column.dataset.col);
    if (!target) return;
    if (target.matches("[data-group]")) {
      filters.folder=""; expandedFolders=false; c.choose(...target.dataset.group.split("|"));
    } else if (target.matches("[data-folder]")) {
      filters.folder=filters.folder===target.dataset.folder?"":target.dataset.folder; c.request();
    } else if (target.matches("[data-format]")) {
      state.filters.extension=state.filters.extension===target.dataset.format?"":target.dataset.format; c.request();
    } else if (target.matches("[data-mode]")) {
      if(target.dataset.mode==="search") edit("search");
      else if(target.dataset.mode==="apps"){filters.folder="";expandedFolders=false;c.choose("应用");}
      else if(target.dataset.mode==="stats") c.dialog("文件库统计",`<div>${count(c.total())} 个已索引项目</div>`);
      else {filters.folder=""; c.choose();}
    } else if(target.matches("[data-help]")) help();
    else if(target.matches("[data-command]")) edit("command");
    else if(target.matches("[data-more-folders]")) { expandedFolders=!expandedFolders;groups(); }
    else if(target.matches("[data-mark]")) mark();
    else if(target.matches("[data-batch-copy]")) copy();
    else if(target.matches("[data-clear]")) { filters.folder=""; state.filters.extension=""; c.search("",0); }
  });
  root.addEventListener("click",event=>{
    if(event.target.closest("[data-action=export]")) { event.stopImmediatePropagation(); exportItems(); }
  },true);
  $("[data-format-select]").addEventListener("change",event=>{state.filters.extension=event.target.value;c.request();});
  $("[data-order]").addEventListener("change",event=>{
    ranked=event.target.value==="相关度";filters.typeFirst=ranked && Boolean(state.filters.text);
    state.filters.order=ranked?"最近修改":event.target.value;c.request();
  });
  input.addEventListener("input",()=>{if(mode==="search"){filters.typeFirst=ranked && Boolean(input.value.trim());c.search(input.value);}});
  root.addEventListener("keydown",event=>{
    if (event.isComposing || event.keyCode === 229) return;
    if (event.ctrlKey || event.altKey || event.metaKey) return;
    if (event.target===input) {
      if (event.key==="Enter") {
        event.preventDefault();if(event.repeat || event.shiftKey)return;
        if(mode==="command")command();else c.firstSearchMatch(input).then(item=>item && c.act("open_item",item)).catch(c.report);
      }else if(event.key==="ArrowDown" && mode==="search" && state.querySignature===JSON.stringify(c.currentFilter())){
        const first=$(".files [data-item]");if(first){event.preventDefault();active=2;first.focus();}
      }
      else if (event.key==="Escape") input.blur();
      return;
    }
    const key=event.key, target=event.target;
    if (/SELECT/.test(target.tagName)) return;
    if (key==="Enter" && target.matches("[data-group],[data-folder],[data-format]")) {
      event.preventDefault();target.click();return;
    }
    if (key==="Enter" && target.matches("button")) return;
    const actions={
      ArrowUp:()=>move(-1), ArrowDown:()=>move(1), j:()=>move(1), k:()=>move(-1),
      ArrowLeft:()=>changeColumn(-1), ArrowRight:()=>changeColumn(1), h:()=>changeColumn(-1),
      l:()=>active===2?c.buttons("locate"):changeColumn(1),
      Enter:()=>c.buttons("open"), o:()=>c.buttons("open"), y:copy,
      " ":mark, "/":()=>edit("search"), ":":()=>edit("command"), "?":help, G:()=>jump(true),
      g:()=>{const now=performance.now(); if(now-previousKey<650) {jump(false);previousKey=0;}else previousKey=now;},
    };
    if (actions[key]) {event.preventDefault();event.stopImmediatePropagation();if(key!=="Enter" || !event.repeat)actions[key]();}
  },true);
  function event(name) {
    if(name==="selection") {details();return;}
    if(name==="page" || name==="summary") navigation();
    if(name==="page") {groups();records();loadGroups();}
  }
  navigation();
  records();
  loadGroups();
  return {event,streamBox:()=>$("[data-col='2']"),extend:records,copy,focusSearch:()=>edit("search"),unmount(){delete filters.typeFirst;clearInterval(interval);epoch++;}};
});
