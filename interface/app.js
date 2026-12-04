"use strict";

const paths = {
  bluetooth: '<path d="m6 7 12 10-6 5V2l6 5L6 17"/>',
  brand: '<rect x="3" y="4" width="7.5" height="6.5" rx="1.25"/><rect x="13.5" y="4" width="7.5" height="6.5" rx="1.25"/><rect x="3" y="13.5" width="7.5" height="6.5" rx="1.25"/><path d="M14 16.5h7m-3.5-3.5v7"/>',
  grid: '<rect x="3.5" y="3.5" width="6.5" height="6.5" rx="1.1"/><rect x="14" y="3.5" width="6.5" height="6.5" rx="1.1"/><rect x="3.5" y="14" width="6.5" height="6.5" rx="1.1"/><rect x="14" y="14" width="6.5" height="6.5" rx="1.1"/>',
  files: '<rect x="8" y="5" width="12" height="15" rx="2"/><path d="M5 16H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h12m-4 8h4m-4 4h4"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>',
  image: '<rect x="3" y="4.5" width="18" height="15" rx="2"/><circle cx="8.4" cy="9" r="1.2"/><path d="m4 17 5-4 3 2 4.5-5L21 15"/>',
  film: '<rect x="3" y="4.5" width="18" height="15" rx="2"/><path d="m10 9 5 3-5 3z"/>',
  music: '<path d="M9 17V6l11-2v11M9 17c0 1.4-1.4 2.5-3 2.5S3 18.4 3 17s1.4-2.5 3-2.5 3 1.1 3 2.5Zm11-2c0 1.4-1.4 2.5-3 2.5s-3-1.1-3-2.5 1.4-2.5 3-2.5 3 1.1 3 2.5Z"/>',
  document: '<path d="M7 3h7l4 4v12a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm6 0v5h5m-9 4h5m-5 4h5"/>',
  table: '<rect x="4" y="4.5" width="16" height="15" rx="2"/><path d="M4 10h16M4 15h16M10 10v9.5m5-9.5v9.5"/>',
  presentation: '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M12 17v4m-4 0h8m-9-8 3-3 3 2 3-3"/>',
  archive: '<rect x="4" y="5" width="16" height="4" rx="1"/><path d="M5 9v8a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9m-9 4h4"/>',
  cube: '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Zm0 9v9M4 7.5l8 4.5 8-4.5"/>',
  apps: '<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M4 9h16m-13-2h.1m3 0h.1"/>',
  game: '<path d="M8 7h8c2.2 0 3.6 1.3 4.2 3.5l1 4.1c.4 1.7-.5 3.4-2.1 3.4-1.4 0-2.2-1.2-3.2-2.1l-1.3-1H9.3l-1.4 1c-1.1.9-1.9 2.1-3.2 2.1-1.5 0-2.5-1.7-2.1-3.4l1-4.1C4.2 8.3 5.8 7 8 7Zm0 2.5v4m-2-2h4m5-.2h.1m2.8 0h.1"/>',
  code: '<path d="m8 7-5 5 5 5m8-10 5 5-5 5m-2-12-4 14"/>',
  office: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2M3 12c5.5 2 12.5 2 18 0m-9 0v3"/>',
  play: '<path d="m8 5 12 7-12 7z"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3.5 12h17m-8.5-9c2.5 2.6 3.5 5.6 3.5 9s-1 6.4-3.5 9c-2.5-2.6-3.5-5.6-3.5-9s1-6.4 3.5-9Z"/>',
  tool: '<path d="M14 6a4.5 4.5 0 0 0-5 5.4l-5 5.1A2.5 2.5 0 0 0 7.5 20l5-5.1a4.5 4.5 0 0 0 5.4-5.7l-2.2 2.2-3.1-.7-.7-3.1 2.1-2.2z"/>',
  drive: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 14h18M7 16.5h.1m4 0h.1"/>',
  filter: '<path d="M4 6h16l-6 7v4l-4 2v-6z"/>',
  sort: '<path d="M8 5v14m-3-3 3 3 3-3m3-9h6m-6 5h4m-4 5h2"/>',
  settings: '<path d="M4 7h16M4 12h16M4 17h16"/><circle cx="8" cy="7" r="2" fill="var(--surface)"/><circle cx="16" cy="12" r="2" fill="var(--surface)"/><circle cx="10" cy="17" r="2" fill="var(--surface)"/>',
  appearance: '<path d="m12 3 9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5"/>',
  refresh: '<path d="M20 10a8 8 0 0 0-14-3L4 9m0-5v5h5m-5 5a8 8 0 0 0 14 3l2-2m0 5v-5h-5"/>',
  download: '<path d="M12 3v12m-4-4 4 4 4-4M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>',
  external: '<path d="M12 5h7v7m0-7-9 9m7 0v4a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1h4"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  left: '<path d="m15 6-6 6 6 6"/>',
  right: '<path d="m9 6 6 6-6 6"/>',
};

const typeStyle = {
  "图片": ["image", 264], "视频": ["film", 293], "音频": ["music", 174], "文档": ["document", 215],
  "表格": ["table", 159], "演示": ["presentation", 24], "三维与 CAD": ["cube", 252], "压缩文件": ["archive", 40],
  "游戏": ["game", 286], "编程": ["code", 208], "办公": ["office", 222], "娱乐": ["play", 324],
  "浏览器": ["globe", 185], "实用工具": ["tool", 258], "其他应用": ["apps", 236],
};

const id = name => document.getElementById(name);
const node = (tag, className, text) => {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
};
const picture = (element, name) => {
  element.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (paths[name] || paths.files) + "</svg>";
  return element;
};
const glyph = name => picture(node("span"), name);
const number = new Intl.NumberFormat("zh-CN");
const state = {
  view: { name: "图片", kind: "文件", category: "图片", icon: "image" },
  data: null, result: null, items: [], selected: null,
  source: null, sourceRevision: -1, indexTool: "",
  filters: { text: "", extension: "", order: "最近修改" },
  page: 0, generation: 0, activeJob: 0,
};
const queued = new Map();
const cards = new Map();
let observer, pendingPreview = false, previewTimer, toastTimer, jobTimer;
let classicRanked=true;
const bodyScroll = id("body-scroll");
const resultsGrid = id("results-grid");
const api = () => window.pywebview.api;
const all = [
  { name: "全部内容", kind: "", category: "", icon: "grid" },
  { name: "文件", kind: "文件", category: "", icon: "files" },
  { name: "应用", kind: "应用", category: "", icon: "apps" },
];

document.querySelectorAll("[data-icon]").forEach(element => picture(element, element.dataset.icon));
picture(id("crumb-icon"), "folder");

function currentFilter() {
  const filters={ ...state.filters, kind: state.view.kind, category: state.view.category, ...window.themeHost?.filters };
  if(window.themeHost?.active==="classic")filters.typeFirst=classicRanked && Boolean(state.filters.text);
  return filters;
}

function notify(text, error = false) {
  const toast = id("notice");
  if (!text || (!toast.hidden && toast.textContent === text && toast.classList.contains("error") === error)) return;
  toast.textContent = text;
  toast.classList.toggle("error", error);
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, error ? 7000 : 2800);
}

function report(error) {
  notify(error.message || String(error), true);
}

function status(text, running = false) {
  id("status-text").textContent = text;
  id("status").classList.toggle("running", running);
  window.themeHost?.status(text, running);
}

function navRow(view, count) {
  const button = node("button", "nav-button");
  button.type = "button";
  button.dataset.viewName = view.name;
  button.append(glyph(view.icon), node("span", "nav-name", view.name));
  if (count !== undefined) button.append(node("span", "nav-count", number.format(count)));
  button.addEventListener("click", () => chooseView(view));
  return button;
}

function renderNav() {
  const groups = state.data?.groups || [];
  const totals = { "文件": 0, "应用": 0 };
  for (const group of groups) totals[group.kind] += group.count;
  id("collection-nav").replaceChildren(...all.map(view => navRow(view, state.data ? (view.kind ? totals[view.kind] : totals["文件"] + totals["应用"]) : undefined)));
  for (const [kind, box] of [["文件", "file-nav"], ["应用", "app-nav"]]) {
    id(box).replaceChildren(...groups.filter(group => group.kind === kind && group.count > 0).map(group => navRow({
      name: group.name, category: group.name, kind, icon: typeStyle[group.name]?.[0] || "files",
    }, group.count)));
  }
  const category=id("app-category"), draft=id("category-dialog").open && category.value;
  category.replaceChildren(...groups.filter(group => group.kind === "应用").map(group => new Option(group.name, group.name)));
  if(draft)category.value=draft;
  updateActiveNav();
}

function updateActiveNav() {
  document.querySelectorAll(".nav-button").forEach(button => {
    const active = button.dataset.viewName === state.view.name;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
}

function updateFormats() {
  const only = state.view.category;
  const formats = new Set((state.data?.formats || []).filter(([category]) => !only || only === category).map(([, extension]) => extension));
  id("format-control").hidden = state.view.kind === "应用" || !formats.size;
  if (!formats.has(state.filters.extension)) state.filters.extension = "";
  id("format").replaceChildren(new Option("所有格式", ""), ...[...formats].sort().map(ext => new Option(ext.toUpperCase(), ext)));
  id("format").value = state.filters.extension;
}

function displayView(view) {
  id("view-name").textContent = view.name;
  id("crumb").textContent = view.category ? view.kind + "分类" : "资料库";
  id("search").placeholder = view.category ? "在" + view.category + "中搜索" : "搜索文件名、路径或应用";
  updateFormats();
  updateActiveNav();
}
function chooseView(view) {
  if (state.view.name === view.name) return;
  state.view = view;
  state.filters.extension = "";
  state.page = 0;
  displayView(view);
  loadPage();
}

let summaryRequest = 0;
function recordSource({source, sourceRevision, indexTool}) {
  Object.assign(state, {source, sourceRevision, indexTool});
}

async function loadSummary(checkConnection = false) {
  const request = ++summaryRequest;
  const data = await api().summary(checkConnection);
  if (request !== summaryRequest || data.sourceRevision < state.sourceRevision) return;
  state.data = data;
  recordSource(data);
  if (settingsDialog.open) {
    // A late summary can fill in untouched controls without replacing a user's draft.
    if (!editedInstance) initialSettings.source = displayInstance(state.source);
    if (!editedTool) {
      displayIndexTool(state.indexTool);
      initialSettings.tool = draftIndexTool;
    }
  }
  id("disk-title").textContent = state.data.roots ? "本机磁盘 · " + state.data.roots : "本机文件库";
  id("disk-subtitle").textContent = state.data.updated ? "更新 " + state.data.updated.slice(0, 10) : "本地文件索引";
  id("disk-dot").classList.toggle("ready", state.data.ready);
  renderNav();
  updateFormats();
  window.themeHost?.event("summary");
}

async function loadPage(throughPage, keepPosition=false, returnTo=null) {
  const generation = ++state.generation;
  const start = performance.now();
  const classicFocus=keepPosition && resultsGrid.contains(document.activeElement) ? document.activeElement : null;
  window.themeHost?.event("loading");
  resultsGrid.setAttribute("aria-busy", "true");
  resultsGrid.inert = true;
  id("export").disabled = true;
  try {
    const filters = currentFilter();
    const signature = JSON.stringify(filters);
    const host=window.themeHost;
    const preserve=keepPosition && state.querySignature===signature;
    const data = await api().page(filters, preserve ? (host.streamFirst ?? state.page) : state.page);
    if (generation !== state.generation) return;
    let lastPage=data.page;
    const items=[...data.items];
    while(lastPage<throughPage && (lastPage+1)*data.pageSize<data.count){
      const more=await api().page(filters,lastPage+1);
      if(generation!==state.generation)return;
      if(more.page!==lastPage+1 || more.count!==data.count || !more.items.length)break;
      items.push(...more.items);
      lastPage=more.page;
    }
    const box=(preserve && host.resultScrollBox()) || null;
    const remembered=box && returnTo?.box===box && returnTo.signature===signature ? returnTo : null;
    const top=remembered?.scroll ?? box?.scrollTop ?? 0;
    const rect=box?.getBoundingClientRect();
    const cardSelector="[data-item],[data-key]";
    const anchor=top && rect ? Array.from(box.querySelectorAll(cardSelector)).find(el=>el.getBoundingClientRect().bottom>rect.top) : null;
    const keySelector=el=>el && (el.dataset.item ? '[data-item="'+CSS.escape(el.dataset.item)+'"]' :
      el.dataset.key ? '[data-key="'+CSS.escape(el.dataset.key)+'"]' : null);
    const anchorSelector=keySelector(anchor), anchorTop=anchor?.getBoundingClientRect().top;
    const activeElement=box?.getRootNode().activeElement;
    const focused=activeElement===document.body && classicFocus ? classicFocus : activeElement;
    const toolbarAction=remembered?remembered.action:focused?.closest("[data-selection]") && focused.dataset.resultAction;
    const focusedItem=focused && box.contains(focused)?focused.closest(cardSelector):
      toolbarAction && box.querySelector('[data-item="'+CSS.escape(state.selected?.key || "")+'"]');
    const focusedCard=remembered?'[data-item="'+CSS.escape(remembered.key)+'"]':keySelector(focusedItem);
    const focusIndex=remembered?remembered.index:focusedCard?state.items.findIndex(i=>i.key===(focusedItem.dataset.item || focusedItem.dataset.key)):-1;
    const selectedWasListed=preserve && state.selected && state.items.some(i=>i.key===state.selected.key);
    const pageChanged = state.result?.page !== data.page;
    const animateResult = pageChanged || state.querySignature !== signature;
    state.result = data;
    state.elapsed = Math.round(performance.now() - start);
    state.page = data.page;
    state.items = items;
    if ((pageChanged || state.querySignature !== signature || selectedWasListed) && state.selected && !items.some(item => item.key === state.selected.key)) {
      selectItem(null);
    }
    state.querySignature = signature;
    if(selectedWasListed && state.selected)state.selected=items.find(i=>i.key===state.selected.key) || null;
    if (window.themeHost?.active === "classic") renderGrid();
    else window.themeHost?.event("page");
    resultsGrid.inert = false;
    if(box && box.isConnected){
      const same=anchorSelector && box.querySelector(anchorSelector);
      if(same&&!remembered)box.scrollTop+=same.getBoundingClientRect().top-anchorTop;
      else box.scrollTop=top;
      if(focusedCard){
        const sameCard=box.querySelector(focusedCard);
        const adjacent=items[Math.min(focusIndex,items.length-1)];
        const card=sameCard || (adjacent && box.querySelector('[data-item="'+CSS.escape(adjacent.key)+'"],[data-key="'+CSS.escape(adjacent.key)+'"]'));
        const root=box.getRootNode();
        const action=sameCard && toolbarAction && root.querySelector('[data-selection]:not([hidden]) [data-result-action="'+CSS.escape(toolbarAction)+'"]');
        const target=action || (focused?.hasAttribute("data-pin") && card?.querySelector("[data-pin]")) || card || root.querySelector("[data-search]") || id("search");
        target.focus({preventScroll:true});
      }
    }
    if (animateResult) window.themeHost?.animatePage();
    id("view-total").textContent = state.data?.ready || state.data?.appsReady ? number.format(data.count) + " 个项目" : "正在准备本机目录";
    id("grid-title").textContent = number.format(data.count)+" 项";
    window.themeHost.resetStream(data.page,lastPage);
    id("export").disabled = !data.count || Boolean(state.activeJob);
    resultsGrid.setAttribute("aria-busy", "false");
  } catch (error) {
    if (generation === state.generation) {
      resultsGrid.setAttribute("aria-busy", "false");
      resultsGrid.inert = false;
      report(error);
      window.themeHost?.event("page-error");
    }
  }
}

function renderGrid() {
  const order=id("order"), relevance=order.querySelector('option[value="相关度"]');
  if(state.filters.text && !relevance)order.add(new Option("相关度","相关度"),0);
  else if(!state.filters.text)relevance?.remove();
  order.value=state.filters.text && classicRanked?"相关度":state.filters.order;
  closeMenu();
  observer?.disconnect();
  queued.clear();
  cards.clear();
  const selected = state.selected;
  selectItem(null);
  id("hero-preview").replaceChildren();
  const items = state.items;
  id("empty").hidden = Boolean(items.length);
  if (!items.length) {
    id("empty-title").textContent = state.data?.appsReady || state.data?.ready ? "没有匹配的项目" : "正在准备文件库";
    id("empty-note").textContent = state.data?.ready ? "可切换分类、文件格式或搜索词。" :
      state.data?.appsReady ? "正在准备文件索引，可在设置中选择目录。" : "正在读取本机应用。";
  }
  const fragment = document.createDocumentFragment();
  items.forEach((entry, index) => fragment.append(createCard(entry, index)));
  resultsGrid.replaceChildren(fragment);
  if (selected) selectItem(selected);
  bodyScroll.scrollTop = 0;
  if (!items.length) return;
  observer = new IntersectionObserver(intersections => {
    for (const hit of intersections) {
      const key = hit.target.dataset.key;
      if (hit.isIntersecting && cards.get(key)?.entry.preview) {
        queued.set(key, hit.target);
        observer.unobserve(hit.target);
      }
    }
    clearTimeout(previewTimer);
    previewTimer = setTimeout(loadPreviews, 44);
  }, { root: bodyScroll, rootMargin: "160px 0px", threshold: 0.01 });
  for (const value of cards.values()) observer.observe(value.button);
}

function createCard(entry, index) {
  const button = node("button", "card");
  button.type = "button";
  button.dataset.key = entry.key;
  button.dataset.index = String(index);
  button.setAttribute("aria-pressed", "false");
  button.title = entry.name + "\n" + (entry.target || entry.path);
  const [icon, hue] = typeStyle[entry.category] || ["files", 260];
  const media = node("span", "card-media");
  media.style.setProperty("--hue", hue);
  const placeholder = picture(node("span", "placeholder"), icon);
  media.append(placeholder);
  if (entry.extension) media.append(node("span", "format-tag", entry.extension.toUpperCase()));
  if (entry.category === "视频") media.append(picture(node("span", "media-badge"), "play"));
  else if (entry.shortcut) media.append(picture(node("span", "media-badge"), "external"));
  const label = node("span", "card-label");
  const meta = entry.kind === "应用" ? entry.category : [entry.sizeText, entry.dateText.slice(0, 10)].filter(Boolean).join("  ·  ") || entry.category;
  label.append(node("span", "card-title", entry.name), node("span", "card-meta", meta));
  button.append(media, label);
  cards.set(entry.key, { button, media, placeholder, entry });
  button.addEventListener("focus",()=>selectItem(entry));
  button.addEventListener("click",event=>{
    selectItem(entry);
    if(entry.kind==="应用" && event.detail<2)act("open_item",entry);
  });
  if(entry.kind!=="应用")button.addEventListener("dblclick",()=>act("open_item",entry));
  button.addEventListener("contextmenu", event => {
    event.preventDefault();
    selectItem(entry);
    openMenu(event.clientX, event.clientY, entry, button);
  });
  button.addEventListener("keydown", event => cardKeys(event, index, entry));
  return button;
}

async function loadPreviews() {
  if (pendingPreview || !queued.size) return;
  pendingPreview = true;
  const generation = state.generation;
  const keys = [...queued.keys()].slice(0, 10);
  keys.forEach(key => queued.delete(key));
  try {
    const previews = await api().previews(keys);
    if (generation !== state.generation) return;
    for (const [key, preview] of Object.entries(previews)) {
      if (!preview) continue;
      const card = cards.get(key);
      if (!card) continue;
      const image = node("img", preview.cover ? "cover" : "icon");
      if (preview.small) image.classList.add("preview-small");
      image.alt = "";
      image.src = preview.src;
      card.placeholder.hidden = true;
      card.media.prepend(image);
      const overview = id("hero-preview");
      if (preview.cover && !preview.small && ["图片", "视频"].includes(card.entry.category) && overview.children.length < 3) {
        overview.append(image.cloneNode());
      }
    }
  } catch {
    // Cards retain their format icons when Windows cannot return a preview.
  } finally {
    pendingPreview = false;
    if (queued.size) previewTimer = setTimeout(loadPreviews, 12);
  }
}

function selectItem(entry) {
  if (state.selected) {
    const prior = cards.get(state.selected.key)?.button;
    prior?.classList.remove("selected");
    prior?.setAttribute("aria-pressed", "false");
  }
  state.selected = entry;
  window.themeHost?.event("selection");
  id("selection-strip").hidden = !entry;
  if (!entry) return;
  const card = cards.get(entry.key)?.button;
  card?.classList.add("selected");
  card?.setAttribute("aria-pressed", "true");
  picture(id("selection-icon"), typeStyle[entry.category]?.[0] || "files");
  id("selection-name").textContent = entry.name;
  id("selection-path").textContent = entry.target || entry.path;
  id("selection-path").title = entry.path + (entry.target ? "\n" + entry.target : "");
  id("selection-projects").hidden = entry.kind !== "文件";
  id("locate").disabled = !entry.locatable;
}

async function act(action, entry = state.selected) {
  closeMenu();
  if (!entry) return;
  try {
    await api()[action](entry.key);
    if (action === "open_item" && entry.kind === "应用") window.themeHost?.event("app-opened");
    if (action === "open_item" && window.themeHost?.summoned) {
      window.themeHost.summoned = false;
      await api().window_action("minimize");
    }
    if (action === "copy_path") notify("已复制路径");
  } catch (error) {
    report(error);
  }
}

function cardKeys(event, index, entry) {
  if(event.isComposing || event.keyCode===229 || event.ctrlKey || event.altKey || event.metaKey)return;
  if (event.key === "Enter") {
    event.preventDefault();
    if(event.repeat || event.shiftKey)return;
    selectItem(entry);
    act("open_item", entry);
    return;
  }
  if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
    event.preventDefault();
    selectItem(entry);
    const rect = event.currentTarget.getBoundingClientRect();
    openMenu(rect.left + 18, rect.bottom - 13, entry, event.currentTarget);
    return;
  }
  const columns = getComputedStyle(resultsGrid).gridTemplateColumns.split(/\s+/).length;
  const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columns, ArrowDown: columns }[event.key];
  if (!step) return;
  event.preventDefault();
  const item = state.items[Math.min(state.items.length - 1, Math.max(0, index + step))];
  if (item) {
    cards.get(item.key)?.button.focus();
    selectItem(item);
  }
}

// Replacing a pressed button prevents the browser from delivering its click.
function renderAfterPointerRelease(container,render,visible,signal){
  let pressed=null,pending=false;
  container.addEventListener("pointerdown",event=>{
    if(event.isPrimary && event.target.closest("button"))pressed=event.pointerId;
  },{capture:true,signal});
  function update(){
    if(pressed!==null){pending=true;return;}
    render();
  }
  function release(event){
    if(pressed===null || (event.pointerId!=null && event.pointerId!==pressed))return;
    pressed=null;
    if(pending){
      pending=false;
      requestAnimationFrame(()=>{if(container.isConnected && visible())update();});
    }
  }
  for(const name of ["pointerup","pointercancel","blur"])
    window.addEventListener(name,release,{capture:name!=="blur",signal});
  window.addEventListener("pointermove",event=>{if(!event.buttons)release(event);},{signal});
  return update;
}

function entryMenuOptions(entry,origin,assignFile){
  const options = [["打开", "external", () => act("open_item", entry)]];
  if(entry.kind==="文件" && entry.locatable)options.push(["归入项目","folder",assignFile ||
    (()=>window.projectView.attachFile(origin?.closest(".theme-view") || document.body,window.themeHost.core,entry))]);
  if (entry.kind === "文件" && entry.locatable) options.push(["查看占用与用途", "folder", () => {
    closeMenu();
    window.openStorageCleanup(window.themeHost.core,entry);
    id("shared-dialog").addEventListener("close",()=>origin?.focus({preventScroll:true}),{once:true});
  }]);
  if (entry.locatable) options.push(["在资源管理器中定位", "folder", () => act("locate", entry)]);
  options.push(["复制路径", "copy", () => act("copy_path", entry)]);
  if (entry.kind === "应用") options.push(["调整应用分类", "apps", () => editCategory(entry)]);
  return options;
}
let menuOrigin=null;
function openMenu(x,y,entry,origin,options=entryMenuOptions(entry,origin)) {
  const menu=id("context-menu");
  menuOrigin=origin;
  menu.replaceChildren(...options.map(([text, icon, handler]) => {
    const item = node("button", "", text);
    item.type = "button";
    item.role = "menuitem";
    item.prepend(glyph(icon));
    item.addEventListener("click",()=>{closeMenu(true);Promise.resolve(handler()).catch(report);});
    return item;
  }));
  menu.hidden = false;
  menu.style.left = Math.max(5, Math.min(x, innerWidth - menu.offsetWidth - 6)) + "px";
  menu.style.top = Math.max(5, Math.min(y, innerHeight - menu.offsetHeight - 6)) + "px";
  menu.firstElementChild.focus({ preventScroll: true });
}

function closeMenu(restoreFocus=false) {
  id("context-menu").hidden = true;
  if(restoreFocus===true && menuOrigin?.isConnected)menuOrigin.focus({preventScroll:true});
  menuOrigin=null;
}

id("context-menu").addEventListener("keydown", event => {
  if(event.key==="Escape"){
    event.preventDefault();event.stopPropagation();closeMenu(true);return;
  }
  const items = Array.from(event.currentTarget.querySelectorAll("button"));
  const index = items.indexOf(document.activeElement);
  const next = { ArrowDown: (index+1)%items.length, ArrowUp: (index+items.length-1)%items.length,
    Home: 0, End: items.length-1 }[event.key];
  if (next !== undefined) {
    event.preventDefault();
    items[next].focus();
  }
});

let editing = null;
let categorySaving=false,categoryReturn=null;
function editCategory(entry) {
  closeMenu();
  editing = entry;
  const box=window.themeHost?.active==="bento" && window.themeHost.resultScrollBox();
  const index=state.items.findIndex(item=>item.key===entry.key);
  const origin=box?.getRootNode?.().activeElement;
  categoryReturn=box && box.querySelector('[data-item="'+CSS.escape(entry.key)+'"]') && index>=0 ?
    {box,index,key:entry.key,scroll:box.scrollTop,signature:state.querySignature,action:origin?.dataset.resultAction} : null;
  id("category-item").textContent = entry.name;
  id("app-category").value = entry.category;
  id("category-status").hidden=true;
  id("category-dialog").returnValue = "cancel";
  id("category-dialog").preserveOnSummon=()=>categorySaving || id("app-category").value!==entry.category;
  id("category-dialog").showModal();
}

const categoryDialog=id("category-dialog");
categoryDialog.addEventListener("cancel",event=>{if(categorySaving)event.preventDefault();});
categoryDialog.querySelector("form").addEventListener("submit", async event => {
  if(categorySaving){event.preventDefault();return;}
  const category=id("app-category"),value=category.value;
  if(event.submitter?.value!=="save" || !editing || value===editing.category)return;
  event.preventDefault();
  const controls=[...event.currentTarget.elements],notice=id("category-status");
  const submitter=event.submitter;
  let saved=false;
  categorySaving=true;
  controls.forEach(control=>control.disabled=true);
  notice.hidden=false;notice.textContent="正在保存分类…";
  try {
    await api().assign(editing.key,value);
    saved=true;
  } catch (error) {
    notice.textContent=error.message || String(error);
  } finally {
    categorySaving=false;
    controls.forEach(control=>control.disabled=false);
  }
  if(!saved){submitter.focus();return;}
  const returnTo=categoryReturn;
  categoryDialog.close("save");
  try{
    await loadSummary();
    await loadPage(window.themeHost?.streamLast,true,returnTo);
    notify("应用分类已保存");
  }catch(error){report(error);}
});

let draftIndexTool = "";
let editedInstance = false, editedTool = false;
let settingsSession = 0;
let settingsOpener = null, savingSettings = false, initialSettings = null;
const settingsDialog = id("settings");

let fixedRoots=new Set(), rootDraft=[], rootsSnapshot="[]";
function renderRootDraft(){
  id("native-roots").replaceChildren(...rootDraft.map(entry=>{
    const row=node("label"), check=document.createElement("input");
    check.type="checkbox";check.checked=entry.enabled;check.value=entry.path;
    check.onchange=()=>{entry.enabled=check.checked;};
    row.title=entry.path;
    row.append(check,node("span",null,window.themeHost.core.friendlyPath(entry.path)));
    const line=node("div","native-root-line");
    line.append(row);
    if(entry.manual || !fixedRoots.has(rootKey(entry.path))){
      const remove=node("button","remove-root","移除");
      remove.type="button";
      remove.setAttribute("aria-label","移除 "+entry.path);
      remove.onclick=()=>{
        rootDraft=rootDraft.filter(other=>other!==entry);
        renderRootDraft();
        id("add-native-root").focus();
      };
      line.append(remove);
    }
    return line;
  }));
}
const rootKey=path=>path.replace(/[\\/]+$/,"").toLowerCase();
function addRootChoice(path,enabled,manual){
  const existing=rootDraft.find(entry=>rootKey(entry.path)===rootKey(path));
  if(!existing)rootDraft.push(manual===undefined ? {path,enabled} : {path,enabled,manual});
  else if(enabled)existing.enabled=true;
}
async function loadRootDraft(session){
  rootDraft=[];rootsSnapshot="[]";
  const add=id("add-native-root");
  add.disabled=true;id("native-mode").textContent="正在读取索引范围…";renderRootDraft();
  try{
    const config=await api().index_settings();
    if(session!==settingsSession || !settingsDialog.open)return;
    fixedRoots=new Set([...(config.defaultRoots||[]),...config.drives].map(rootKey));
    for(const entry of config.roots)addRootChoice(entry.path,entry.enabled,
      entry.manual ?? !fixedRoots.has(rootKey(entry.path)));
    for(const drive of config.drives)addRootChoice(drive,false);
    rootsSnapshot=JSON.stringify(rootDraft);renderRootDraft();
    const stats=config.stats||{};
    id("native-mode").textContent=(config.mode==="everything"?"Everything 索引":"本地文件索引")+
      (Number.isFinite(stats.files)?" · "+number.format(stats.files)+" 个文件":"");
    add.disabled=false;
  }catch(error){if(session===settingsSession && settingsDialog.open)id("native-mode").textContent=error.message||String(error);}
}
id("add-native-root").onclick=async()=>{
  const session=settingsSession;
  try{
    const path=await api().pick_index_root();
    if(path && settingsDialog.open && session===settingsSession){addRootChoice(path,true,true);renderRootDraft();}
  }catch(error){if(settingsDialog.open && session===settingsSession)sourceError(error.message||String(error));}
};
let virtualRuleSnapshot=null;
function ruleValues(){
  return ["include","exclude"].map(key=>Array.from(id("virtual-rules").querySelectorAll(`[data-rule-list="${key}"] input`),
    el=>el.value.trim()).filter(Boolean));
}
function addRule(key,path=""){
  const row=document.createElement("div"),input=document.createElement("input"),remove=document.createElement("button");
  input.type="text";input.value=path;input.placeholder="本地绝对路径";
  const label=key==="include"?"包含路径":"排除路径";input.setAttribute("aria-label",label);
  remove.type="button";remove.textContent="移除";remove.className="button quiet";remove.setAttribute("aria-label","移除"+label);
  remove.onclick=()=>{row.remove();id("virtual-rules").querySelector(`[data-add-rule="${key}"]`).focus();};
  row.append(input,remove);id("virtual-rules").querySelector(`[data-rule-list="${key}"]`).append(row);return input;
}
id("virtual-rules").addEventListener("input",()=>{id("virtual-rule-message").textContent="";});
for(const button of id("virtual-rules").querySelectorAll("[data-add-rule]")){
  button.onclick=()=>addRule(button.dataset.addRule).focus();
}
async function loadVirtualRules(session){
  const box=id("virtual-rules"), output=id("virtual-rule-message");
  virtualRuleSnapshot=null;box.disabled=true;output.textContent="正在读取规则…";
  box.querySelectorAll("[data-rule-list]").forEach(el=>el.replaceChildren());
  try{
    const rules=await virtualCall("rules");
    if(session!==settingsSession || !settingsDialog.open)return;
    for(const key of ["include","exclude"])rules[key].forEach(path=>addRule(key,path));
    virtualRuleSnapshot=JSON.stringify(ruleValues());box.disabled=false;output.textContent="";
  }catch(e){if(session===settingsSession)output.textContent=e.message;}
}
function settingsValues(){
  return {source:id("source").value,tool:draftIndexTool,auto_refresh:id("auto-refresh").checked,
          win_key_launcher:id("win-key-launcher").checked,tray_reminders:id("tray-reminders").checked,
          bento_motion:id("bento-motion").value,theme:id("settings-theme").value};
}
function releaseSettingsPage(restoreFocus){
  if(settingsDialog.slot){
    delete id("alternate-theme").dataset.settingsPage;
    settingsDialog.removeAttribute("slot");
    settingsDialog.removeAttribute("role");
    document.body.append(settingsDialog);
  }
  if(restoreFocus && settingsOpener?.isConnected)settingsOpener.focus({preventScroll:true});
  settingsOpener=null;
}
function closeSettings(reason,restoreFocus=true){
  if(!settingsDialog.open)return;
  settingsDialog.close(reason);
  releaseSettingsPage(restoreFocus);
}
settingsDialog.addEventListener("close",()=>{
  if(settingsDialog.open || !settingsOpener)return;
  const focused=document.activeElement;
  // A native close event may arrive after focus has moved into a new action.
  releaseSettingsPage(!focused || focused===document.body || settingsDialog.contains(focused));
});
settingsDialog.addEventListener("cancel",event=>{
  event.preventDefault();
  if(!savingSettings)closeSettings("cancel");
});
document.addEventListener("keydown",event=>{
  if(event.key!=="Escape" || !settingsDialog.open || !settingsDialog.slot || event.defaultPrevented || event.isComposing ||
      settingsDialog.querySelector("select:open") || document.querySelector("dialog:modal"))return;
  event.preventDefault();event.stopImmediatePropagation();
  if(!savingSettings)closeSettings("cancel");
},true);
for(const button of settingsDialog.querySelectorAll('[value="cancel"],[data-cancel-settings]')){
  button.onclick=()=>{if(!savingSettings)closeSettings("cancel");};
}
function displayInstance(instance) {
  const select = id("source");
  if (instance && ![...select.options].some(option => option.value === instance)) {
    select.add(new Option(instance, instance));
  }
  select.value = instance;
  return select.value;
}
for (const event of ["input", "change"]) {
  id("source").addEventListener(event, () => { editedInstance = true; });
}
function displayIndexTool(path) {
  draftIndexTool = path;
  id("index-tool").textContent = path || "自动查找";
  id("index-tool").title = path;
  id("reset-index-tool").disabled = !path && state.sourceRevision >= 0;
}
function sourceError(message = "") {
  id("index-source-error").textContent = message;
  id("index-source-error").hidden = !message;
}
id("pick-index-tool").addEventListener("click", async () => {
  const session = settingsSession;
  try {
    const path = await api().pick_index_tool();
    if (path && id("settings").open && session === settingsSession) {
      editedTool = true;
      displayIndexTool(path);
      sourceError();
    }
  } catch (error) {
    if (id("settings").open && session === settingsSession) sourceError(error.message || String(error));
  }
});
id("reset-index-tool").addEventListener("click", () => {
  editedTool = true;
  displayIndexTool("");
  sourceError();
});
function showSettings(opener) {
  if(settingsDialog.open)return;
  ++settingsSession;
  editedInstance = editedTool = false;
  sourceError();
  displayInstance(state.source);
  displayIndexTool(state.indexTool);
  id("rebuild").textContent=state.data?.ready ? "重新筛选现有索引" : "读取本机索引";
  id("auto-refresh").checked = window.themeHost?.core.prefs().auto_refresh !== false;
  id("win-key-launcher").checked = window.themeHost?.core.prefs().win_key_launcher === true;
  id("tray-reminders").checked = window.themeHost?.core.prefs().tray_reminders === true;
  const host=window.themeHost;
  id("settings-theme").replaceChildren(...host.availableThemes().map(([key,label])=>new Option(label,key)));
  id("settings-theme").value=host.active;
  id("bento-motion-setting").hidden=host.active!=="bento";
  id("bento-motion").value=host.core.prefs().bento_motion||"system";
  settingsDialog.returnValue="cancel";
  settingsOpener=opener || id("settings-button");
  initialSettings=settingsValues();
  settingsDialog.preserveOnSummon=()=>savingSettings || (virtualRuleSnapshot!==null && JSON.stringify(ruleValues())!==virtualRuleSnapshot) || JSON.stringify(rootDraft)!==rootsSnapshot || editedInstance || editedTool ||
    JSON.stringify(settingsValues())!==JSON.stringify(initialSettings);
  if(host.active==="bento"){
    const pageHost=id("alternate-theme");
    settingsDialog.slot="bento-settings";
    settingsDialog.setAttribute("role","region");
    pageHost.append(settingsDialog);
    pageHost.dataset.settingsPage="";
    settingsDialog.show();
    settingsDialog.querySelector("[value=cancel]").focus();
  }else settingsDialog.showModal();
  settingsDialog.querySelector(".settings-groups").scrollTop=0;
  loadRootDraft(settingsSession);
  loadVirtualRules(settingsSession);
}

let requestingRefresh=false, pendingSourceRefresh=null;
async function startRefresh(rebuild = false, automatic = false, explicitConnection = false) {
  if(requestingRefresh || state.activeJob){
    return;
  }
  requestingRefresh=true;
  try {
    const job = await api().refresh(state.source || "", rebuild, automatic, explicitConnection);
    if (job.sourceRevision < state.sourceRevision) return;
    if (automatic) lastAutoAttempt = Date.now();
    state.activeJob = job.id;
    window.themeHost?.event("job");
    status(job.message, true);
    id("refresh").disabled = true;
    id("rebuild").disabled = true;
    id("export").disabled = true;
    clearTimeout(jobTimer);
    jobTimer = setTimeout(checkJob, 360);
  } catch (error) {
    report(error);
  } finally {requestingRefresh=false; refreshSavedSource();}
}

function refreshSavedSource() {
  if (pendingSourceRefresh === null || requestingRefresh || state.activeJob) return;
  const verify = pendingSourceRefresh;
  pendingSourceRefresh = null;
  startRefresh(false, false, verify);
}

let checkingShortcuts = false, checkShortcutsAgain = false;
async function syncLauncherShortcuts() {
  if (!state.data?.appsReady || state.activeJob) return;
  if (checkingShortcuts) { checkShortcutsAgain = true; return; }
  checkingShortcuts = true;
  try {
    do {
      checkShortcutsAgain = false;
      if (await api().sync_shortcuts()) {
        window.themeHost?.event("shortcuts");
        await loadSummary();
        await loadPage(window.themeHost?.streamLast,true);
      }
    } while (checkShortcutsAgain);
  } catch (error) { report(error); }
  finally { checkingShortcuts = false; }
}

window.addEventListener("focus",syncLauncherShortcuts);
setInterval(syncLauncherShortcuts, 30000);

let lastAutoAttempt = 0;
function refreshIfDue() {
  if (!state.data || state.activeJob || window.themeHost?.core.prefs().auto_refresh === false) return;
  const now = Date.now();
  const hour = 3600000;
  const snapshot = Date.parse(state.data.fullScanTime);
  if (now - lastAutoAttempt < hour || (Number.isFinite(snapshot) && now - snapshot < 24 * hour)) return;
  lastAutoAttempt = now;
  startRefresh(false, true);
}

async function checkJob() {
  const idAtRequest = state.activeJob;
  try {
    const job = await api().job();
    if (idAtRequest !== state.activeJob) return;
    const stale = () => job.sourceRevision < state.sourceRevision;
    if (job.status === "running" && !stale()) {
      if (job.appsReady && !state.data?.appsReady) {
        await loadSummary();
        await loadPage();
      }
      if (!stale()) {
        status(job.message, true);
        jobTimer = setTimeout(checkJob, 500);
        return;
      }
    }
    if (!stale()) await loadSummary();
    state.activeJob = 0;
    window.themeHost?.event("job");
    id("refresh").disabled = false;
    id("rebuild").disabled = false;
    id("export").disabled = !state.result?.count;
    if (stale()) {
      refreshSavedSource();
      return;
    }
    status(job.status === "error" ? "更新已结束" : job.message || "双击打开项目");
    if (job.status === "error") {
      if (!job.automatic || !state.data.appsReady) notify(job.message, true);
    } else {
      const host = window.themeHost;
      if (!job.automatic || host.streamFirst === host.streamLast) await loadPage();
      window.projectView?.refresh();
    }
    refreshSavedSource();
  } catch (error) {
    report(error);
    if (state.activeJob === idAtRequest) jobTimer = setTimeout(checkJob, 1000);
  }
}

id("settings").querySelector("form").addEventListener("submit", async event => {
  if (event.submitter?.value !== "save") return;
  event.preventDefault();
  if(savingSettings)return;
  const values=settingsValues(),host=window.themeHost;
  const instance = editedInstance || values.source !== initialSettings.source ? values.source : null;
  const path = editedTool || values.tool !== initialSettings.tool ? values.tool : null;
  const newSource = instance !== null || path !== null;
  const changes={};
  for(const key of ["auto_refresh","win_key_launcher","tray_reminders","theme","bento_motion"]){
    if(values[key]!==initialSettings[key])changes[key]=values[key];
  }
  const verify = event.submitter.id==="verify-index" || !!path;
  savingSettings=true;
  const form=settingsDialog.querySelector("form");
  form.inert=true;settingsDialog.setAttribute("aria-busy","true");sourceError();
  let refreshConnection = null;
  try{
    const rules=ruleValues();
    if(virtualRuleSnapshot!==null && JSON.stringify(rules)!==virtualRuleSnapshot){
      try{await virtualCall("save_rules",...rules);}
      catch(e){id("virtual-rule-message").textContent=e.message;return;}
      virtualRuleSnapshot=JSON.stringify(rules);
      window.dispatchEvent(new Event("virtual-rules-saved"));
      notify("规则已保存，刷新全盘索引后生效");
    }
    if(newSource || verify){
      const saved=await api().configure_index_source(instance,path,verify);
      refreshConnection = verify || !!saved.indexTool;
      if (saved.sourceRevision > state.sourceRevision) {
        recordSource(saved);
        if (state.data) Object.assign(state.data,saved);
      }
      // A preference write can still fail. Retrying it should only save pending edits.
      editedInstance = editedTool = false;
      initialSettings.source = displayInstance(state.source);
      displayIndexTool(state.indexTool);
      initialSettings.tool = draftIndexTool;
    }
    if(JSON.stringify(rootDraft)!==rootsSnapshot){
      const job=await api().save_index_roots(rootDraft);
      // Saving a scope already starts a native refresh, including its connection probe.
      refreshConnection=null;
      rootsSnapshot=JSON.stringify(rootDraft);
      state.activeJob=job.id;
      status(job.message||"正在更新本地索引",true);
      clearTimeout(jobTimer);jobTimer=setTimeout(checkJob,250);
    }
    if(Object.keys(changes).length)await host.saveSettings(changes);
    closeSettings("save");
    if(changes.theme)host.switchTo(changes.theme,false);
  }catch(error){
    sourceError((refreshConnection !== null ? "索引来源已保存。" : "")+(error.message || String(error)));
  }finally{
    form.inert=false;savingSettings=false;settingsDialog.removeAttribute("aria-busy");
    if(settingsDialog.open)event.submitter.focus();
    if(refreshConnection !== null){pendingSourceRefresh=refreshConnection;refreshSavedSource();}
  }
});
id("settings-button").addEventListener("click",()=>showSettings(id("settings-button")));
id("open-organizer").addEventListener("click",()=>{
  if(settingsDialog.preserveOnSummon?.()){sourceError("请先保存设置或取消更改，再打开整理台。");return;}
  closeSettings("cancel",false);
  window.themeHost.openOrganizer();
});
id("refresh").addEventListener("click", () => startRefresh());
id("rebuild").addEventListener("click", () => {
  if(settingsDialog.preserveOnSummon?.()){sourceError("请先保存设置或取消更改，再重新筛选。");return;}
  closeSettings("cancel");
  startRefresh(true);
});
id("open").addEventListener("click", () => act("open_item"));
id("selection-projects").addEventListener("click", () => {
  if (state.selected?.kind === "文件") window.openProjects(null,state.selected.path);
});
id("locate").addEventListener("click", () => act("locate"));
id("copy").addEventListener("click", () => act("copy_path"));
let exporting=false;
async function exportResults() {
  if(exporting || state.activeJob || !state.result?.count || state.querySignature!==JSON.stringify(currentFilter()))return;
  exporting=true;
  id("export").disabled = true;
  try {
    if (await api().export(currentFilter())) notify("筛选结果已导出");
  } catch (error) {
    report(error);
  } finally {
    exporting=false;
    id("export").disabled = !state.result?.count || Boolean(state.activeJob);
  }
}
id("export").addEventListener("click",exportResults);
id("search").addEventListener("input", () => {
  window.themeHost.core.search(id("search").value);
});
id("search").addEventListener("keydown",event=>{
  if(event.isComposing || event.keyCode===229 || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey)return;
  if(event.key==="Enter"){
    event.preventDefault();
    if(!event.repeat)window.themeHost.core.firstSearchMatch(event.currentTarget).then(item=>item && act("open_item",item)).catch(report);
  }else if(event.key==="ArrowDown" && state.querySignature===JSON.stringify(currentFilter())){
    const first=resultsGrid.querySelector(".card");if(first){event.preventDefault();first.focus();}
  }
});
id("clear-search").addEventListener("click", () => {
  id("search").value = "";
  id("search").dispatchEvent(new Event("input"));
  id("search").focus();
});
id("format").addEventListener("change", event => {
  state.filters.extension = event.currentTarget.value;
  state.page = 0;
  loadPage();
});
id("order").addEventListener("change", event => {
  classicRanked=event.currentTarget.value==="相关度";
  state.filters.order = classicRanked?"最近修改":event.currentTarget.value;
  state.page = 0;
  loadPage();
});
document.addEventListener("click", event => { if (!event.target.closest("#context-menu")) closeMenu(); });
bodyScroll.addEventListener("scroll", closeMenu, { passive: true });
document.addEventListener("keydown", event => {
  if (event.isComposing || event.keyCode === 229 || document.querySelector("dialog[open]")) return;
  if (event.ctrlKey && event.key.toLowerCase() === "f") {
    event.preventDefault();
    id("search").focus();
    id("search").select();
  } else if (event.key === "Escape") {
    if (!id("context-menu").hidden) closeMenu();
    else if (state.selected && !document.querySelector("dialog[open]")) selectItem(null);
  }
});

window.addEventListener("pywebviewready", async () => {
  try {
    await window.themeHost?.init();
    await loadSummary(true);
    // A settings save can invalidate the first summary before startup has any snapshot.
    while (!state.data) await loadSummary();
    syncLauncherShortcuts();
    if (state.data.ready) api().scan_projects().then(()=>window.themeHost?.event("project-scan")).catch(report);
    id("search").placeholder = "在图片中搜索";
    id("crumb").textContent = "文件分类";
    await loadPage();
    if (!state.data.ready) startRefresh(true, true);
    else status("双击打开 · 右键查看更多操作");
    setTimeout(refreshIfDue, 15000);
    setInterval(refreshIfDue, 10 * 60000);
  } catch (error) {
    report(error);
  }
});
