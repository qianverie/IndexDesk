(() => {
  const catalog = new Map();
  const host = id("alternate-theme");
  const shadow = host.attachShadow({ mode: "open" });
  const known = [
    ["spotlight", "搜索即界面", "#0a0a0a"], ["timeline", "时间河流", "#f6f4ef"],
    ["atlas", "空间版图", "#0b0f17"], ["bento", "便当仪表盘", "#f4efe1"],
    ["terminal", "键盘流分栏", "#0d0a05"], ["classic", "经典", "#13131d"],
  ];
  const colors = {
    图片:"#4cc2ff", 视频:"#ff6b6b", 音频:"#b388ff", 文档:"#ffd166", 表格:"#3ddc97",
    演示:"#ff9f43", 压缩文件:"#9aa5b1", 应用:"#5b8cff", "三维与 CAD":"#e88fc2",
  };
  const sharedCSS = `
    :host{display:block;height:100%;width:100%}
    [hidden]{display:none!important}
    .theme-view{width:100%;height:100%;position:relative;isolation:isolate}
    .theme-view:before,.theme-view:after{pointer-events:none}
    .theme-view button,.theme-view input,.theme-view select{font:inherit;color:inherit}
    .theme-view button{cursor:pointer}
    .theme-view button:disabled{cursor:default;opacity:.45}
    .theme-view input{min-width:0}
    .theme-view button.clean{border:0;padding:0;background:none;color:inherit;text-align:inherit}
    .theme-view button:focus-visible,.theme-view select:focus-visible,.theme-view [tabindex]:focus-visible{
       outline:2px solid var(--acc,var(--a,#4cc2ff));outline-offset:-2px}
    .theme-view .soft-input{background:none;border:none;color:inherit;flex:1;min-width:0;padding:0;outline:none}
    .theme-view .soft-input::placeholder{color:inherit;opacity:.55}
    .theme-view .theme-entry{cursor:pointer}
    .theme-view .theme-empty{padding:12px;color:inherit;opacity:.7}
    .theme-view .theme-meta{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .theme-view .theme-thumb{display:grid;place-items:center;background-repeat:no-repeat}
    .theme-view .theme-thumb.has-image svg{display:none}
    .theme-view .theme-thumb.natural{background-position:center;background-size:contain}
    .theme-view .theme-tools{display:flex;align-items:center;gap:8px;flex:none}
    .theme-view .theme-tools button{white-space:nowrap}
    .theme-view .theme-status{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
    .theme-view.theme-fade{animation:themeFade 200ms ease both}
    .window-controls{display:flex;align-items:center;gap:1px;margin-left:8px;flex:none}
    .window-controls button,.theme-view .window-controls button{border:0;background:transparent;color:inherit;padding:0;display:grid;place-items:center;width:25px;height:26px;border-radius:5px}
    .window-controls button:hover{background:#8884}.window-controls button:last-child:hover{background:#c93541;color:#fff}
    .window-controls svg,.theme-view .window-controls svg{width:13px;height:13px;color:inherit;stroke-width:1.6}
    @media(max-width:950px){.window-controls{margin-left:3px}.window-controls button,.theme-view .window-controls button{width:23px}}
    @keyframes themeFade{from{opacity:.35}to{opacity:1}}
    @media(prefers-reduced-motion:reduce){.theme-view .theme-fade{animation:none}}
  `;
  let instance = null, searchTimeout, observed, writing = Promise.resolve(), preference = {theme:"spotlight",pinned:[]};
  let message = "", running = false;
  const previews = new Map();
  const requests = new Map();
  const queued = new Set();
  let loadingImages = false;
  let previewTimer;
  const safe = value => String(value ?? "").replace(/[&<>"']/g, symbol => ({
    "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;",
  })[symbol]);
  const selectedClass = entry => state.selected?.key === entry.key ? "on" : "";
  const files = () => state.data?.groups?.filter(group => group.kind === "文件") || [];
  const programs = () => state.data?.groups?.filter(group => group.kind === "应用") || [];
  const total = () => (state.data?.groups || []).reduce((amount, group) => amount+group.count,0);
  const glyphHTML = name => glyph(name).innerHTML;
  const kindOf = entry => entry.kind === "应用" ? "应用" : entry.category;
  const colorOf = kind => colors[kind] || colors.应用;
  const iconFor = entry => typeStyle[entry.category]?.[0] || (entry.kind === "应用" ? "apps" : "document");
  const form = (value, palette = "auto") => {
    const options = Object.entries(value).map(([key, name]) => `<option value="${safe(key)}">${safe(name)}</option>`).join("");
    return options;
  };
  const opts = (container, selector, values, current) => {
    const select = container.querySelector(selector);
    if (!select) return;
    select.innerHTML = form(values);
    select.value = current in values ? current : Object.keys(values)[0];
  };
  function localDay(value = new Date()) {
    const date = new Date(value);
    return [date.getFullYear(), String(date.getMonth()+1).padStart(2,"0"), String(date.getDate()).padStart(2,"0")].join("-");
  }
  function moveDay(date, days) {
    const result = new Date(date);
    result.setDate(result.getDate()+days);
    return result;
  }
  function shortDate(value) {
    if (!value) return "—";
    const day = value.slice(0, 10);
    if (day === localDay()) return "今天";
    if (day === localDay(moveDay(new Date(),-1))) return "昨天";
    return day.slice(5);
  }
  function formatChoices() {
    const options = {"":"所有格式"};
    if (state.view.kind === "应用") return options;
    for (const [name, extension] of state.data?.formats || []) {
      if (!state.view.category || name === state.view.category) options[extension] = extension.toUpperCase();
    }
    return options;
  }
  function sizeText(bytes) {
    if (bytes == null) return "—";
    const units = ["B","KiB","MiB","GiB","TiB"];
    let i = 0, value = bytes;
    while (value >= 1024 && i < units.length-1) { value /= 1024; i++; }
    return `${value.toLocaleString("zh-CN",{maximumFractionDigits:i?2:0})} ${units[i]}`;
  }
  function resultLabel() {
    const result = state.result;
    return result?.count ? `${number.format(result.page+1)} / ${number.format(Math.ceil(result.count/result.pageSize))}` : "–";
  }
  function rangeOptions() {
    return {"":"全部时间",today:"今天",week:"本周",month:"本月",last30:"近 30 天"};
  }
  function range(value) {
    const now = new Date();
    let start = now;
    if (value === "week") start = moveDay(now,-(now.getDay()+6)%7);
    else if (value === "month") start = new Date(now.getFullYear(),now.getMonth(),1);
    else if (value === "last30") start = moveDay(now,-29);
    hostApi.filters.range = value;
    hostApi.filters.dateFrom = value ? localDay(start) : "";
    hostApi.filters.dateUntil = value ? localDay(moveDay(now,1)) : "";
    request();
  }
  function request() { state.page = 0; return loadPage(); }
  function choose(kind = "", category = "", title = "") {
    const label = title || category || kind || "全部内容";
    if (state.view.kind === kind && state.view.category === category && state.view.name === label) {
      return request();
    }
    chooseView({ name:label,kind,category,icon:typeStyle[category]?.[0] || (kind==="应用"?"apps":"grid") });
  }
  function search(value, delay = 120) {
    clearTimeout(searchTimeout);
    state.filters.text = value.trim();
    id("search").value = value;
    id("clear-search").hidden = !value;
    id("search-shortcut").hidden = Boolean(value);
    if (!delay) return request();
    // Invalidate an in-flight reply immediately when input changes.
    state.generation++;
    searchTimeout = setTimeout(request,delay);
  }
  function flush() {
    clearTimeout(previewTimer);
    if (loadingImages || !queued.size) return;
    loadingImages = true;
    const keys = Array.from(queued).slice(0,10);
    keys.forEach(key => queued.delete(key));
    api().previews(keys).then(data => {
      for (const key of keys) {
        previews.delete(key);
        previews.set(key, data[key] || null);
        while (previews.size > 220) previews.delete(previews.keys().next().value);
        const listeners = requests.get(key) || [];
        requests.delete(key);
        listeners.forEach(callback => callback(data[key] || null));
      }
    }).catch(() => {
      for (const key of keys) {
        const listeners = requests.get(key) || [];
        requests.delete(key);
        listeners.forEach(callback => callback(null));
      }
    }).finally(() => {
      loadingImages = false;
      if (queued.size) previewTimer = setTimeout(flush,12);
    });
  }
  function preview(entry, callback) {
    if (!entry?.preview) { callback(null); return; }
    if (previews.has(entry.key)) { callback(previews.get(entry.key)); return; }
    if (!requests.has(entry.key)) {
      requests.set(entry.key,[]);
      queued.add(entry.key);
    }
    requests.get(entry.key).push(callback);
    clearTimeout(previewTimer);
    previewTimer = setTimeout(flush,24);
  }
  const imageTasks = new WeakMap();
  function bindImage(element, entry, {natural=false, always=false, coverOnly=false} = {}) {
    if (!element) return;
    element.classList.add("theme-thumb");
    element.classList.toggle("natural",natural);
    if (!entry?.preview) return;
    const ready = data => {
      if (element.isConnected && data && (!coverOnly || (data.cover && !data.small))) {
        element.style.backgroundImage = `url("${data.src}")`;
        element.classList.toggle("natural",natural || data.small || !data.cover);
        element.classList.add("has-image");
      }
    };
    if (always) preview(entry,ready);
    else {
      imageTasks.set(element,() => preview(entry,ready));
      observed.observe(element);
    }
  }
  function buttonAction(action) {
    const actions = {
      open:() => act("open_item"), locate:() => act("locate"), copy:() => act("copy_path"),
      refresh:() => startRefresh(), export:() => id("export").click(),
      settings:() => showSettings(), theme:() => openPicker(), preview:() => openPreview(state.selected),
      prev:() => turn(-1), next:() => turn(1),
    };
    return actions[action]?.();
  }
  function turn(delta) {
    if (!state.result || state.page + delta < 0 ||
        state.page + delta >= Math.ceil(state.result.count/state.result.pageSize)) return;
    state.page += delta;
    return loadPage();
  }
  function openPreview(entry) {
    if (!entry) return;
    id("shared-heading").textContent = entry.name;
    const content = id("shared-content");
    content.replaceChildren(node("div","shared-path",entry.target || entry.path));
    const dialog = id("shared-dialog");
    if (!dialog.open) dialog.showModal();
    preview(entry, data => {
      if (data && dialog.open && id("shared-heading").textContent === entry.name) {
        const image = node("img");
        image.alt = entry.name;
        image.src = data.src;
        content.prepend(image);
      }
    });
  }
  function dialog(title, content) {
    id("shared-heading").textContent = title;
    id("shared-content").innerHTML = content;
    if (!id("shared-dialog").open) id("shared-dialog").showModal();
  }
  function bindEntry(element, entry) {
    if (!element) return;
    element.classList.add("theme-entry");
    element.dataset.item = entry.key;
    element.title = entry.name + "\n" + entry.path;
    if (element.tagName !== "BUTTON") {
      element.tabIndex = 0;
      element.setAttribute("role","button");
    }
    element.addEventListener("click", () => selectItem(entry));
    element.addEventListener("dblclick", () => act("open_item",entry));
    element.addEventListener("contextmenu", event => {
      event.preventDefault();
      event.stopPropagation();
      selectItem(entry);
      openMenu(event.clientX,event.clientY,entry);
    });
    element.addEventListener("keydown", event => {
      if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
        event.preventDefault();
        selectItem(entry);
        const point = element.getBoundingClientRect();
        openMenu(point.x+10,point.y+10,entry);
      } else if (event.key === "Enter" && !event.defaultPrevented) {
        event.preventDefault();
        selectItem(entry);
        act("open_item",entry);
      }
    });
  }
  function focusEntry(delta, root) {
    const entries = Array.from(root.querySelectorAll("[data-item]")).filter(item => item.getClientRects().length);
    if (!entries.length) return;
    const index = entries.findIndex(item => item.dataset.item === state.selected?.key);
    const item = entries[Math.max(0,Math.min(entries.length-1,index+delta))];
    item.focus({preventScroll:true});
    item.click();
    item.scrollIntoView({block:"nearest"});
  }
  function stripe(root) {
    root.querySelectorAll("[data-progress]").forEach(item => {
      item.textContent = running ? message : (item.dataset.idle || message || "Everything");
      item.title = item.textContent;
    });
    root.querySelectorAll("[data-action=refresh],[data-action=export]").forEach(button => {
      button.disabled = running || Boolean(state.activeJob);
    });
    root.querySelectorAll("[data-action=prev]").forEach(button => { button.disabled = state.page === 0; });
    root.querySelectorAll("[data-action=next]").forEach(button => {
      button.disabled = !state.result || state.page+1 >= Math.ceil(state.result.count/state.result.pageSize);
    });
    root.querySelectorAll("[data-pages]").forEach(item => { item.textContent = resultLabel(); });
  }
  function controls(root) {
    root.addEventListener("click", event => {
      const target = event.target.closest("[data-action]");
      if (target && !target.disabled) buttonAction(target.dataset.action);
    });
  }
  function openPicker() {
    for (const [index,[key, label]] of known.entries()) {
      const button = node("button","button quiet");
      button.type = "button";
      button.textContent = label;
      if (index < 5) button.append(node("kbd",null,"Ctrl "+(index+1)));
      button.disabled = key === hostApi.active || (key !== "classic" && !catalog.has(key));
      button.addEventListener("click",() => {
        id("theme-dialog").close();
        hostApi.switchTo(key);
      });
      if (!index) id("theme-options").replaceChildren();
      id("theme-options").append(button);
    }
    id("theme-dialog").showModal();
  }
  function windowControls(header) {
    if (!header || header.querySelector(".window-controls")) return;
    const wrap = node("div","window-controls");
    const icons = [
      ["minimize","最小化",'<path d="M5 12h14"/>'],
      ["maximize","最大化或还原",'<rect x="5" y="5" width="14" height="14" rx="1"/>'],
      ["close","关闭",'<path d="m6 6 12 12M18 6 6 18"/>'],
    ];
    for (const [action,label,shape] of icons) {
      const button=node("button","window-action");
      button.type="button";
      button.title=label;
      button.setAttribute("aria-label",label);
      button.dataset.window=action;
      button.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" aria-hidden="true">'+shape+"</svg>";
      button.addEventListener("click",()=>api().window_action(action).catch(report));
      wrap.append(button);
    }
    header.append(wrap);
    const dragArea=header.closest(".topbar,.bar") || header;
    const interactive=target=>target.closest("button,input,select,label,summary,[role=button],.filter-control");
    dragArea.addEventListener("mousedown",event=>{
      if(event.button===0 && !interactive(event.target) && event.detail===1) api().window_gesture("drag").catch(report);
    });
    dragArea.addEventListener("dblclick",event=>{
      if(!interactive(event.target))api().window_action("maximize").catch(report);
    });
  }
  function addFrameEdges(){
    if(document.querySelector(".frame-edge"))return;
    for(const direction of ["n","s","e","w","nw","ne","sw","se"]){
      const edge=node("div","frame-edge frame-"+direction);
      edge.addEventListener("mousedown",event=>{
        if(event.button===0){event.preventDefault();api().window_gesture(direction).catch(report);}
      });
      document.body.append(edge);
    }
  }
  function remember(value) {
    preference = { ...preference, ...value };
    writing = writing.catch(() => {}).then(() => api().save_preferences(value)).catch(report);
    return writing;
  }
  const core = {
    state, api, safe, icon:glyphHTML, iconFor, kindOf, colorOf, colors, files, programs, total, sizeText, shortDate,
    localDay, moveDay, form, opts, formatChoices, rangeOptions, range, choose, search, request, resultLabel, turn,
    currentFilter, bindImage, preview, bindEntry, focusEntry, select:selectItem, act, buttons:buttonAction,
    dialog, stripe, report, notify, prefs:() => preference, remember, viewFilters:() => hostApi.filters,
    render(key) { hostApi.event(key); },
  };
  const hostApi = {
    active:"", filters:{}, core,
    register(theme, mount) { catalog.set(theme,mount); },
    event(name) {
      if (name === "job" && !state.activeJob) previews.clear();
      instance?.event?.(name);
      if (instance) stripe(instance.root);
    },
    status(text, busy) {
      message = text;
      running = busy;
      if (instance) stripe(instance.root);
    },
    async init() {
      preference = await api().preferences();
      addFrameEdges();
      windowControls(document.querySelector(".top-actions"));
      const start = catalog.has(preference.theme) ? preference.theme : "classic";
      if (start !== "classic") state.view = {name:"全部内容",kind:"",category:"",icon:"grid"};
      this.switchTo(start,false);
    },
    switchTo(key, save = true) {
      if (key === this.active || (key !== "classic" && !catalog.has(key))) return;
      if (save && document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
        document.startViewTransition(() => this.applyTheme(key,save));
      } else this.applyTheme(key,save);
    },
    applyTheme(key, save) {
      instance?.unmount?.();
      instance = null;
      observed?.disconnect();
      observed = new IntersectionObserver(entries => {
        for (const hit of entries) {
          if (!hit.isIntersecting) continue;
          observed.unobserve(hit.target);
          imageTasks.get(hit.target)?.();
        }
      },{rootMargin:"100px"});
      this.active = key;
      document.body.dataset.theme = key;
      const [, , background] = known.find(item => item[0] === key);
      document.body.style.backgroundColor = background;
      host.hidden = key === "classic";
      shadow.replaceChildren();
      if (key !== "classic") {
        const style = node("style");
        style.textContent = sharedCSS + prototypeStyles[key];
        const root = node("div","theme-view");
        root.dataset.view = key;
        shadow.append(style,root);
        controls(root);
        instance = {root, ...catalog.get(key)(root,core)};
        if(!save || !document.startViewTransition)root.classList.add("theme-fade");
        if(key==="terminal"){
          const clock=root.querySelector(".bar .clock");
          if(clock){const wrapper=node("span","window-shell");clock.after(wrapper);windowControls(wrapper);}
        }else windowControls(root.querySelector(key==="spotlight"?".q":".top"));
        stripe(root);
      } else if (state.result) {
        id("view-name").textContent = state.view.name;
        id("search").value = state.filters.text;
        id("order").value = state.filters.order;
        renderNav();
        updateFormats();
        renderGrid();
      }
      if (save) remember({theme:key});
      api().set_chrome(key).catch(report);
    },
  };
  window.themeHost = hostApi;
  id("theme-button").addEventListener("click",openPicker);
  document.addEventListener("keydown", event => {
    if (event.ctrlKey && ((event.shiftKey && event.code === "KeyT") || /^[1-5]$/.test(event.key))) {
      event.preventDefault();
      event.stopImmediatePropagation();
      if (event.shiftKey) {
        const enabled = known.filter(([name]) => name === "classic" || catalog.has(name));
        hostApi.switchTo(enabled[(enabled.findIndex(([name]) => name === hostApi.active)+1)%enabled.length][0]);
      } else hostApi.switchTo(known[Number(event.key)-1][0]);
      return;
    }
    if (!instance || document.querySelector("dialog[open]")) return;
    if (event.ctrlKey && event.code === "KeyF") {
      event.preventDefault();
      event.stopImmediatePropagation();
      const input = instance.root.querySelector("[data-search]");
      input?.focus();
      input?.select();
    } else if (event.altKey && event.code === "KeyR") {
      event.preventDefault();
      startRefresh();
    } else if (event.ctrlKey && event.key === "Enter") {
      event.preventDefault();
      act("locate");
    } else if (event.ctrlKey && event.code === "KeyC" && !/INPUT|TEXTAREA/.test(event.composedPath()[0]?.tagName)
        && !String(getSelection())) {
      if (!instance.copy?.()) act("copy_path");
    }
  },true);
})();
