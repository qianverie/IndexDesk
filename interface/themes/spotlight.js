window.themeHost.register("spotlight", (root, c) => {
  root.innerHTML = `<div class="pal">
    <div class="q"><span>${c.icon("search")}</span><span class="tok g" data-token hidden></span>
      <input data-search class="soft-input" type="search" aria-label="搜索文件" placeholder="搜索文件名、路径或应用">
      <span class="cnt"><b data-count>0</b> 项 · <span data-ms>0</span> ms</span></div>
    <div class="fac"><div data-facets style="display:contents"></div><span class="fac-gap"></span>
      <select data-category aria-label="更多分类"></select><select data-format aria-label="文件格式"></select>
      <select data-range aria-label="时间范围"></select><select data-sort aria-label="排序"></select></div>
    <div class="body"><div class="list" data-list></div>
      <div class="pv" data-details></div></div>
    <div class="foot"><span class="brand"><i></i><span class="theme-status" data-progress></span></span>
      <span class="quick"><kbd>↑↓</kbd>选择</span><span class="quick"><kbd>Tab</kbd>分类</span>
      <span class="quick"><kbd>空格</kbd>预览</span>
      <span class="pager"><button class="clean" data-action="prev" title="上一页">‹</button><span data-pages></span><button class="clean" data-action="next" title="下一页">›</button></span>
      <button class="clean mini" data-action="export">${c.icon("download")}导出</button>
      <button class="clean mini" data-action="refresh">${c.icon("refresh")}刷新</button>
      <button class="clean mini" data-action="theme">${c.icon("grid")}主题</button>
      <button class="clean mini" data-action="settings" aria-label="索引设置">${c.icon("settings")}</button></div></div>`;
  const $ = selector => root.querySelector(selector);
  const input = $("[data-search]");
  const state = c.state;
  let related = [], showing = false, relatedGeneration = 0;
  const primary = [["全部","",""],["图片","文件","图片"],["视频","文件","视频"],
    ["文档","文件","文档"],["音频","文件","音频"],["应用","应用",""],["压缩","文件","压缩文件"]];
  const fmt = {"最近修改":"最近修改","名称 A–Z":"名称 A–Z","从大到小":"从大到小"};
  const fmtNum = value => Number(value || 0).toLocaleString("zh-CN");
  function facets() {
    const groups = state.data?.groups || [];
    $("[data-progress]").dataset.idle = `文件库 · ${fmtNum(c.total())} 项已索引 · Everything`;
    $("[data-token]").hidden = !state.view.kind;
    $("[data-token]").textContent = state.view.category || state.view.kind;
    $("[data-facets]").innerHTML = primary.map(([label,kind,category], index) => {
      const selected = state.view.kind === kind && state.view.category === category;
      const counts = state.filters.text && state.view.category
        ? [...related,{kind:state.view.kind,name:state.view.category,count:state.result?.count || 0}] : groups;
      const count = counts.filter(item => (!kind || item.kind === kind) && (!category || item.name === category)).reduce((tot,item) => tot+item.count,0);
      return `<button type="button" data-facet="${index}" aria-pressed="${selected}"><span class="${selected?"on":""}"><i style="background:${category || kind?c.colorOf(category || kind):"#fff"}"></i>${label}<em>${fmtNum(count)}</em></span></button>`;
    }).join("");
    const categories = {"":"更多分类","文件|":"所有文件","应用|":"所有应用"};
    for (const group of groups) categories[group.kind+"|"+group.name] = group.name;
    c.opts(root,"[data-category]",categories,state.view.kind ? state.view.kind+"|"+state.view.category : "");
    c.opts(root,"[data-format]",c.formatChoices(),state.filters.extension);
    $("[data-format]").hidden = Object.keys(c.formatChoices()).length < 2;
    c.opts(root,"[data-range]",c.rangeOptions(),c.viewFilters().range || "");
    c.opts(root,"[data-sort]",fmt,state.filters.order);
  }
  function marked(name) {
    const query = state.filters.text;
    if (!query) return c.safe(name);
    const at = name.toLowerCase().indexOf(query.toLowerCase());
    return at < 0 ? c.safe(name) : c.safe(name.slice(0,at)) + "<mark>"+c.safe(name.slice(at,at+query.length))+"</mark>"+c.safe(name.slice(at+query.length));
  }
  function entryRow(entry) {
    const row = document.createElement("div");
    row.className = "r" + (state.selected?.key === entry.key ? " on" : "");
    const source = entry.target || entry.path;
    const folder = source.includes("\\") ? source.split("\\").slice(-4,-1).join("\\") : source;
    row.innerHTML = `<div class="ic">${c.icon(c.iconFor(entry))}</div>
      <div class="nm"><b>${marked(entry.name)}</b><small>${c.safe(folder)}</small></div>
      <div class="k"><kbd>↵</kbd></div><div class="m">${entry.sizeText?c.safe(entry.sizeText)+" · ":""}${c.shortDate(entry.dateText)}</div>`;
    c.bindEntry(row,entry);
    c.bindImage(row.querySelector(".ic"),entry);
    return row;
  }
  function groupTitle(name, count) {
    const div = document.createElement("div");
    div.className = "gh";
    div.innerHTML = `<span>${name}</span><span>${fmtNum(count)}</span>`;
    return div;
  }
  function plus(label, click) {
    const button = document.createElement("button");
    button.className = "clean more-results";
    button.type = "button";
    button.textContent = label;
    button.addEventListener("click",click);
    return button;
  }
  function list() {
    const box = $("[data-list]");
    const items = state.items || [];
    const cut = related.length && !showing ? Math.min(4,items.length) : items.length;
    const head = groupTitle(state.filters.text ? "最佳匹配" : "最近修改",state.result?.count);
    if (cut < items.length) head.lastElementChild.replaceWith(plus(fmtNum(state.result.count) + " 项 ›",() => { showing=true; list(); }));
    const children = [head, ...items.slice(0,cut).map(entryRow)];
    if (!items.length) {
      const empty = document.createElement("p");
      empty.className = "theme-empty";
      empty.textContent = state.data?.ready ? "没有匹配的项目" : "正在读取本机目录…";
      children.push(empty);
    }
    if (related.length) {
      children.push(groupTitle("其他类型中也有匹配",related.reduce((sum,group)=>sum+group.count,0)));
      for (const group of related) {
        children.push(...group.items.map(entryRow));
        if (group.count > group.items.length) children.push(plus("查看全部 "+group.name+" · "+fmtNum(group.count)+" 项 ›",
          () => c.choose(group.kind,group.name)));
      }
    }
    box.replaceChildren(...children);
    details();
  }
  function details() {
    const selected = state.selected;
    for (const row of root.querySelectorAll("[data-item]")) row.classList.toggle("on",row.dataset.item === selected?.key);
    const box = $("[data-details]");
    if (!selected) {
      box.innerHTML = `<div class="img theme-thumb">${c.icon("image")}</div><h3>选择项目预览</h3><div class="path">文件名、路径与可用操作</div>`;
      return;
    }
    box.innerHTML = `<div class="img theme-thumb">${c.icon(c.iconFor(selected))}${selected.sizeText?`<span class="size-tag">${c.safe(selected.sizeText)}</span>`:""}</div>
      <h3>${c.safe(selected.name)}</h3><div class="path">${c.safe(selected.target || selected.path)}</div>
      <div class="acts"><button data-action="open"><span>打开 <kbd>↵</kbd></span></button>
      <button data-action="locate" ${selected.locatable?"":"disabled"}><span>定位 <kbd>Ctrl ↵</kbd></span></button>
      <button data-action="copy"><span>复制路径 <kbd>Ctrl C</kbd></span></button></div>`;
    c.bindImage(box.querySelector(".img"),selected,{always:true});
  }
  function event(name) {
    if (name === "selection") { details(); return; }
    if (name === "summary" || name === "page") facets();
    if (name !== "page") return;
    const run = ++relatedGeneration;
    if (root.getRootNode().activeElement !== input) input.value = state.filters.text;
    related = [];
    showing = false;
    $("[data-count]").textContent = fmtNum(state.result?.count);
    $("[data-ms]").textContent = state.elapsed || 0;
    if (!state.selected && state.items.length) c.select(state.items[0]);
    list();
    if (state.filters.text && state.view.kind) {
      c.api().related(c.currentFilter()).then(value => {
        if (root.isConnected && run === relatedGeneration && value.length) { related = value; facets(); list(); }
      }).catch(c.report);
    }
  }
  root.addEventListener("click",event => {
    const facet = event.target.closest("[data-facet]");
    if (facet) {
      const [,,category] = primary[Number(facet.dataset.facet)];
      c.choose(primary[Number(facet.dataset.facet)][1],category);
    }
  });
  $("[data-category]").addEventListener("change", event => c.choose(...event.target.value.split("|")));
  $("[data-format]").addEventListener("change", event => { state.filters.extension=event.target.value; c.request(); });
  $("[data-range]").addEventListener("change", event => c.range(event.target.value));
  $("[data-sort]").addEventListener("change", event => { state.filters.order=event.target.value; c.request(); });
  input.value = state.filters.text;
  input.addEventListener("input",() => c.search(input.value));
  root.addEventListener("keydown", event => {
    if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      event.preventDefault(); c.focusEntry(event.key === "ArrowUp" ? -1 : 1,root);
    } else if (event.key === "Enter" && event.target === input && !event.ctrlKey) {
      event.preventDefault(); c.buttons("open");
    } else if (event.code === "Space" && event.target !== input && !event.target.matches("button,select")) {
      event.preventDefault(); c.buttons("preview");
    } else if (event.key === "Escape" && event.target === input) {
      input.value=""; c.search("",0);
    }
  });
  facets();
  if (state.result) event("page"); else list();
  return {event,unmount() { relatedGeneration++; }};
});
