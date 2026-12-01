window.themeHost.register("spotlight", (root, c) => {
  root.innerHTML = `<div class="pal">
    <div class="q"><span>${c.icon("search")}</span><span class="tok g" data-token hidden></span>
      <input data-search class="soft-input" type="search" aria-label="搜索文件" placeholder="搜索应用、项目、素材或完整路径">
      <span class="cnt"><b data-count>0</b> 项 · <span data-ms>0</span> ms</span></div>
    <div class="fac"><div data-facets style="display:contents"></div><span class="fac-gap"></span>
      <select data-category aria-label="更多分类"></select><select data-format aria-label="文件格式"></select>
      <select data-range aria-label="时间范围"></select><select data-sort aria-label="排序"></select></div>
    <div class="launch-categories" data-launch-categories aria-label="快捷分类"></div>
    <div class="body"><div class="list" data-list></div>
      </div><dialog class="tile-dialog" aria-label="项目详情"><button type="button" data-close-details autofocus>关闭</button><div class="pv" data-details></div></dialog>
    <div class="foot"><span class="brand"><i></i><span class="theme-status" data-progress></span></span>
      <span class="quick"><kbd>方向键</kbd>选择</span><span class="quick"><kbd>Tab</kbd>分类</span>
      <span class="quick"><kbd>空格</kbd>详情</span>
      <button class="clean mini" data-action="export">${c.icon("download")}导出</button>
      <button class="clean mini" data-action="refresh">${c.icon("refresh")}刷新</button>
      <button class="clean mini" data-action="theme">${c.icon("grid")}主题</button>
      <button class="clean mini" data-action="settings" aria-label="设置">${c.icon("settings")}</button></div></div>`;
  const $ = selector => root.querySelector(selector);
  const input = $("[data-search]");
  const state = c.state;
  const filters = c.viewFilters();
  filters.launcherRank = true;
  filters.typeFirst = Boolean(state.filters.text);
  let related = [], showing = false, relatedGeneration = 0;
  let launcher = {pinned:[],desktop:[]}, launcherGeneration = 0, previousQuery;
  const pinned = key => c.prefs().pinned.includes(key);
  const home = () => !state.filters.text && !state.view.kind && !filters.desktopOnly && !filters.range && !filters.folder;
  function loadLauncher() {
    if (!state.data?.ready) return;
    const run = ++launcherGeneration;
    c.api().launcher_items().then(items => {
      if (!root.isConnected || run !== launcherGeneration) return;
      launcher = items;
      if (home()) list();
      else details();
    }).catch(c.report);
  }
  async function togglePin(item) {
    const keys = c.prefs().pinned;
    const exists = keys.includes(item.key);
    if (!exists && keys.length >= 48) { c.notify("最多固定 48 项",true); return; }
    await c.remember({pinned:exists ? keys.filter(key => key !== item.key) : [item.key,...keys]});
    c.notify(exists ? "已取消固定" : "已固定到首屏");
    loadLauncher();
  }
  const primary = [["全部","",""],["图片","文件","图片"],["视频","文件","视频"],
    ["文档","文件","文档"],["音频","文件","音频"],["应用","应用",""],["压缩","文件","压缩文件"]];
  const fmt = {"相关度":"相关度","最近修改":"最近修改","名称 A–Z":"名称 A–Z","从大到小":"从大到小"};
  const fmtNum = value => Number(value || 0).toLocaleString("zh-CN");
  function facets() {
    const groups = state.data?.groups || [];
    $("[data-progress]").dataset.idle = `文件库 · ${fmtNum(c.total())} 项已索引 · Everything`;
    $("[data-token]").hidden = !state.view.kind && !filters.desktopOnly;
    $("[data-token]").textContent = filters.desktopOnly ? "桌面" : (state.view.category || state.view.kind);
    $("[data-launch-categories]").innerHTML = [
      `<button type="button" data-desktop aria-pressed="${Boolean(filters.desktopOnly)}">桌面快捷方式</button>`,
      ...c.programs().filter(group => group.count).map(group =>
        `<button type="button" data-app-group="${c.safe(group.name)}" aria-pressed="${state.view.kind === "应用" && state.view.category === group.name}">${c.safe(group.name)}</button>`),
    ].join("");
    $("[data-facets]").innerHTML = primary.map(([label,kind,category], index) => {
      const selected = !filters.desktopOnly && state.view.kind === kind && state.view.category === category;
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
    c.opts(root,"[data-sort]",fmt,filters.launcherRank ? "相关度" : state.filters.order);
  }
  function marked(name) {
    const query = state.filters.text;
    if (!query) return c.safe(name);
    const at = name.toLowerCase().indexOf(query.toLowerCase());
    return at < 0 ? c.safe(name) : c.safe(name.slice(0,at)) + "<mark>"+c.safe(name.slice(at,at+query.length))+"</mark>"+c.safe(name.slice(at+query.length));
  }
  function launchTiles(items) {
    const grid = document.createElement("div");
    grid.className = "launch-grid";
    for (const item of items) {
      const tile = document.createElement("button");
      tile.type = "button";
      tile.className = "launch-tile";
      tile.dataset.item = item.key;
      tile.title = item.name + "\n" + (item.target || item.path);
      tile.innerHTML = `<span class="tile-icon">${c.icon(c.iconFor(item))}</span><span>${marked(item.name)}</span>`;
      tile.onfocus = () => c.select(item);
      tile.onclick = event => { if(event.detail<2)c.act("open_item",item); };
      tile.oncontextmenu = event => {
        event.preventDefault(); c.select(item);
        const options=entryMenuOptions(item,tile,()=>assignFile(item));
        openMenu(event.clientX,event.clientY,item,tile,options);
      };
      const cell = document.createElement("div");
      cell.className = "tile-cell";
      const more = document.createElement("button");
      more.type = "button";
      more.className = "tile-more";
      more.textContent = "⋯";
      more.setAttribute("aria-label",item.name+"的详情");
      more.onclick = () => showDetails(item);
      cell.append(tile,more);
      grid.append(cell);
      c.bindImage(tile.firstElementChild,item,{natural:true});
    }
    return grid;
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
  const foldPath = value => value.trim().replace(/^"(.*)"$/,"$1").replaceAll("\\","/").replace(/\/$/,"").toLowerCase();
  const absolute = value => /^[a-z]:($|\/)/i.test(foldPath(value));
  async function openDisk(item) {
    const action = item.openable ? "open" : "locate";
    await c.api().disk_file_action(action,item.path,item.access);
    if (action === "open" && window.themeHost.summoned) {
      window.themeHost.summoned = false;
      await c.api().window_action("minimize");
    }
  }
  const discoveries = document.createElement("section");
  discoveries.className = "discovery";
  discoveries.setAttribute("aria-label","项目与全盘结果");
  let discoveryReady = Promise.resolve();
  function assignFile(item,raw=false){
    return window.projectView.attachFile(root,c,item,raw,()=>{
      const query=state.filters.text;
      if(!query)return;
      const restore=raw && root.getRootNode().activeElement?.dataset.diskPath===item.path;
      discoveryReady=discover(query,++relatedGeneration);
      if(restore)discoveryReady.then(()=>{
        if(document.activeElement===document.body && input.value.trim()===query)
          discoveries.querySelector('[data-disk-path="'+CSS.escape(item.path)+'"]')?.focus({preventScroll:true});
      }).catch(c.report);
    });
  }
  function discover(query,run) {
    discoveries.replaceChildren();
    const active = () => root.isConnected && run === relatedGeneration && query === input.value.trim() &&
      state.querySignature === JSON.stringify(c.currentFilter());
    if (!query || state.view.kind || filters.desktopOnly || filters.range || filters.folder || state.filters.extension)
      return Promise.resolve();
    function add(label,items,describe,activate,diskResults=false) {
      if (!active() || !items.length) return;
      const group = document.createElement("div");
      group.className = "discovery-grid";
      for (const item of items) {
        const [name,detail] = describe(item);
        const button = document.createElement("button");
        const caption = document.createElement("small");
        caption.textContent = detail;
        button.type = "button";
        button.title = name + "\n" + detail;
        button.append(name,caption);
        button.onclick = () => { if (active()) Promise.resolve(activate(item)).catch(c.report); };
        if(diskResults && !item.folder && item.access){
          button.dataset.diskPath=item.path;
          button.oncontextmenu=event=>{
            event.preventDefault();
            openMenu(event.clientX,event.clientY,item,button,[
              [item.openable?"打开":"在资源管理器中定位",item.openable?"external":"folder",()=>openDisk(item)],
              ["归入项目","folder",()=>assignFile(item,true)]
            ]);
          };
        }
        group.append(button);
      }
      discoveries.append(groupTitle(label,items.length),group);
    }
    const system = c.systemMatches(query).map(hit => hit.page);
    add("Windows 快捷入口",system,item => [item.name,item.group],item => c.openSystemPage(item));
    const projects = c.api().search_projects(query).then(items => add("关联项目",items,
      item => [item.title,item.matchedFile?.name || item.anchor],item => window.openProjects(item)));
    const disk = async () => {
      if (query.length < 2 || state.items.length >= 5 && !/[\\/]/.test(query)) return;
      let {items} = await c.api().disk_search(query,0,6,absolute(query));
      if (!items.length && absolute(query) && active()) ({items} = await c.api().disk_search(query,0,6));
      const known = new Set(state.items.map(item => foldPath(item.path)));
      add("全盘结果",items.filter(item => !known.has(foldPath(item.path))),
        item => [item.name,item.path],openDisk,true);
    };
    return Promise.all([projects.catch(error => { if (active()) c.report(error); }),disk().catch(() => {})]);
  }
  function list() {
    const box = $("[data-list]");
    const items = state.items || [];
    const cut = items.length;
    const head = groupTitle(state.filters.text ? "最佳匹配" : (filters.desktopOnly ? "桌面快捷方式" : "浏览结果"),state.result?.count);
    if (cut < items.length) head.lastElementChild.replaceWith(plus(fmtNum(state.result.count) + " 项 ›",() => { showing=true; list(); window.themeHost.checkStreamSoon(); }));
    const children = [], seen = new Set();
    if (home()) {
      for (const [name, group] of [["固定",launcher.pinned],["桌面快捷方式",launcher.desktop]]) {
        const fresh = group.filter(item => !seen.has(item.key));
        if (!fresh.length) continue;
        children.push(groupTitle(name,fresh.length), launchTiles(fresh));
        fresh.forEach(item => seen.add(item.key));
      }
    }
    if (home() && launcher.desktopCount > launcher.desktop.length) {
      children.push(plus("全部桌面快捷方式 · "+fmtNum(launcher.desktopCount),() => { filters.desktopOnly=true; c.choose(); }));
    }
    const query=state.filters.text;
    const appsFirst=filters.typeFirst && !state.view.kind && items[0]?.kind==="应用" &&
      !absolute(query) && !c.systemMatches(query).some(hit=>hit.exact);
    if (!home() || !children.length) {
      const grid=launchTiles(items.slice(0,cut));
      grid.dataset.results="";
      if(appsFirst){
        const firstFile=items.findIndex(item=>item.kind!=="应用");
        grid.insertBefore(discoveries,firstFile<0?null:grid.children[firstFile]);
      }
      children.push(head,grid);
    }
    if (!items.length) {
      const empty = document.createElement("p");
      empty.className = "theme-empty";
      empty.textContent = state.data?.ready ? "没有匹配的项目" : "正在读取本机目录…";
      children.push(empty);
    }
    if (related.length) {
      children.push(groupTitle("其他类型中也有匹配",related.reduce((sum,group)=>sum+group.count,0)));
      for (const group of related) {
        children.push(launchTiles(group.items));
        if (group.count > group.items.length) children.push(plus("查看全部 "+group.name+" · "+fmtNum(group.count)+" 项 ›",
          () => c.choose(group.kind,group.name)));
      }
    }

    if(appsFirst)box.replaceChildren(...children);
    else box.replaceChildren(discoveries,...children);
    details();
  }
  const dialog = $(".tile-dialog");
  $("[data-close-details]").onclick = () => dialog.close();
  function showDetails(item) {
    c.select(item);
    dialog.showModal();
    details();
  }
  function details() {
    const selected = state.selected;
    for (const row of root.querySelectorAll("[data-item]")) row.classList.toggle("on",row.dataset.item === selected?.key);
    if (!dialog.open) return;
    const box = $("[data-details]");
    if (!selected) {
      box.innerHTML = `<div class="img theme-thumb">${c.icon("image")}</div><h3>选择项目预览</h3><div class="path">文件名、路径与可用操作</div>`;
      return;
    }
    box.innerHTML = `<div class="img theme-thumb">${c.icon(c.iconFor(selected))}${selected.sizeText?`<span class="size-tag">${c.safe(selected.sizeText)}</span>`:""}</div>
      <div class="launch-title"><h3>${c.safe(selected.name)}</h3><button type="button" data-pin-launcher aria-pressed="${pinned(selected.key)}">${pinned(selected.key) ? "取消固定" : "固定"}</button></div>
      <div class="path">${c.safe(selected.target || selected.path)}</div>
      <div class="acts"><button data-action="open"><span>打开 <kbd>↵</kbd></span></button>
      <button data-action="locate" ${selected.locatable?"":"disabled"}><span>定位 <kbd>Ctrl ↵</kbd></span></button>
      <button data-action="copy"><span>复制路径 <kbd>Ctrl C</kbd></span></button>
      ${selected.kind==="文件" && selected.locatable?'<button type="button" data-assign-file>归入项目</button>':""}</div>`;
    box.querySelector("[data-pin-launcher]").onclick = () => togglePin(selected);
    const assign=box.querySelector("[data-assign-file]");
    if(assign)assign.onclick=()=>assignFile(selected).catch(c.report);
    c.bindImage(box.querySelector(".img"),selected,{always:true});
  }
  function event(name) {
    if (name === "selection") { details(); return; }
    if (name === "summary") loadLauncher();
    if (name === "summary" || name === "page") facets();
    if (name !== "page") return;
    const run = ++relatedGeneration;
    if (root.getRootNode().activeElement !== input) input.value = state.filters.text;
    related = [];
    showing = false;
    $("[data-count]").textContent = fmtNum(state.result?.count);
    $("[data-ms]").textContent = state.elapsed || 0;
    const query = state.filters.text;
    if (query && (query !== previousQuery || !state.selected)) c.select(state.items[0] || null);
    else if (!query && previousQuery) c.select(null);
    previousQuery = query;
    list();
    discoveryReady = discover(query,run);
    $("[data-list]").scrollTop = 0;
    if (state.filters.text && state.view.kind) {
      c.api().related(c.currentFilter()).then(value => {
        if (root.isConnected && run === relatedGeneration && value.length) { related = value; facets(); list(); }
      }).catch(c.report);
    }
  }
  root.addEventListener("click",event => {
    const desktop = event.target.closest("[data-desktop]");
    const appGroup = event.target.closest("[data-app-group]");
    const facet = event.target.closest("[data-facet]");
    if (desktop) {
      filters.desktopOnly = !filters.desktopOnly;
      c.choose();
    } else if (appGroup) {
      delete filters.desktopOnly;
      c.choose("应用",appGroup.dataset.appGroup);
    } else if (facet) {
      delete filters.desktopOnly;
      const [,,category] = primary[Number(facet.dataset.facet)];
      c.choose(primary[Number(facet.dataset.facet)][1],category);
    }
  });
  $("[data-category]").addEventListener("change", event => {
    delete filters.desktopOnly;
    c.choose(...event.target.value.split("|"));
  });
  $("[data-format]").addEventListener("change", event => { state.filters.extension=event.target.value; c.request(); });
  $("[data-range]").addEventListener("change", event => c.range(event.target.value));
  $("[data-sort]").addEventListener("change", event => {
    filters.launcherRank = event.target.value === "相关度";
    filters.typeFirst = filters.launcherRank && Boolean(input.value.trim());
    state.filters.order = filters.launcherRank ? "最近修改" : event.target.value;
    c.request();
  });
  async function openSearchResult() {
    const query = input.value.trim();
    if (query !== state.filters.text || state.querySignature !== JSON.stringify(c.currentFilter())) {
      await c.search(input.value,0);
      if (!root.isConnected || input.value.trim() !== query ||
          state.querySignature !== JSON.stringify(c.currentFilter())) return;
    }
    const globalSearch = !state.view.kind && !filters.desktopOnly && !filters.range && !filters.folder && !state.filters.extension;
    if (absolute(query)) {
      const exact = state.items.find(item => foldPath(item.path)===foldPath(query));
      if (exact) { await c.act("open_item",exact); return; }
      if (globalSearch) {
        const signature = state.querySignature;
        const {items} = await c.api().disk_search(query,0,1,true);
        if (!root.isConnected || input.value.trim()!==query || signature!==JSON.stringify(c.currentFilter())) return;
        if (items.length) { await openDisk(items[0]); return; }
      }
      c.notify("没有找到这个完整路径");
      return;
    }
    const system = globalSearch && c.systemMatches(query).find(hit => hit.exact);
    if (system) await c.openSystemPage(system.page);
    else if (state.items.length) c.buttons("open");
    else {
      await discoveryReady;
      if (query === input.value.trim() && root.isConnected) discoveries.querySelector("button")?.click();
    }
  }
  input.value = state.filters.text;
  function search(value){
    filters.typeFirst=filters.launcherRank && Boolean(value.trim());
    discoveries.replaceChildren();
    c.search(value,value?120:0);
  }
  input.addEventListener("input",() => search(input.value));
  root.addEventListener("keydown", event => {
    if (event.isComposing || event.keyCode === 229) return;
    if (dialog.open || event.target.matches("select")) return;
    const tile = event.target.closest(".launch-tile");
    if (event.key.startsWith("Arrow") && (tile || event.target === input)) {
      if (!tile && !["ArrowDown","ArrowUp"].includes(event.key)) return;
      const tiles = Array.from(root.querySelectorAll(".launch-tile"));
      if (!tile && !discoveries.parentElement?.hasAttribute("data-results") && discoveries.querySelector("button")) {
        event.preventDefault();
        discoveries.querySelector("button").focus();
        return;
      }
      if (!tiles.length) return;
      event.preventDefault();
      let next = tiles[0];
      if (tile) {
        const index = tiles.indexOf(tile);
        if (["ArrowLeft","ArrowRight"].includes(event.key)) {
          next = tiles[index + (event.key === "ArrowLeft" ? -1 : 1)] || tile;
        } else {
          const origin = tile.parentElement.getBoundingClientRect();
          const direction = event.key === "ArrowDown" ? 1 : -1;
          const candidates = tiles.map(el => ({el,rect:el.parentElement.getBoundingClientRect()}))
            .filter(({rect}) => (rect.top-origin.top)*direction > origin.height/2);
          candidates.sort((a,b) => Math.abs(a.rect.top-origin.top)-Math.abs(b.rect.top-origin.top) ||
            Math.abs(a.rect.left-origin.left)-Math.abs(b.rect.left-origin.left));
          next = candidates[0]?.el || tile;
        }
      }
      next.focus();
    } else if (event.code === "Space" && tile) {
      event.preventDefault(); showDetails(state.selected);
    } else if (event.key === "Enter" && event.target === input && !event.ctrlKey) {
      event.preventDefault(); if (!event.repeat) openSearchResult().catch(c.report);
    } else if (event.code === "Space" && event.target !== input && !event.target.matches("button,select")) {
      event.preventDefault(); c.buttons("preview");
    } else if (event.key === "Escape" && event.target === input) {
      if (!input.value && window.themeHost.summoned) {
        event.preventDefault(); event.stopPropagation();
        window.themeHost.summoned = false;
        c.api().window_action("minimize");
      } else { input.value=""; search(""); }
    }
  });
  facets();
  if (state.result) event("page"); else list();
  loadLauncher();
  input.focus();
  return {event,streamBox:()=> $("[data-results]") && $("[data-list]"),
    extend(items){
      const results=$("[data-results]"),cells=[...launchTiles(items).children];
      if(discoveries.parentElement!==results){results.append(...cells);return;}
      cells.forEach((cell,index)=>{
        if(items[index].kind==="应用")discoveries.before(cell);
        else results.append(cell);
      });
    },unmount() {
    window.themeHost.summoned = false;
    relatedGeneration++;
    launcherGeneration++;
    delete filters.launcherRank;
    delete filters.typeFirst;
    delete filters.desktopOnly;
  }};
});
