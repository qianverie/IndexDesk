"use strict";

const paths = {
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
  data: null, result: null, items: [], selected: null, source: null,
  filters: { text: "", extension: "", order: "最近修改" },
  page: 0, generation: 0, activeJob: 0,
};
const queued = new Map();
const cards = new Map();
let observer, pendingPreview = false, previewTimer, searchTimer, toastTimer, jobTimer;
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
  return { ...state.filters, kind: state.view.kind, category: state.view.category, ...window.themeHost?.filters };
}

function notify(text, error = false) {
  const toast = id("notice");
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
  id("app-category").replaceChildren(...groups.filter(group => group.kind === "应用").map(group => new Option(group.name, group.name)));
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

function chooseView(view) {
  if (state.view.name === view.name) return;
  state.view = view;
  state.filters.extension = "";
  state.page = 0;
  id("view-name").textContent = view.name;
  id("crumb").textContent = view.category ? view.kind + "分类" : "资料库";
  id("search").placeholder = view.category ? "在" + view.category + "中搜索" : "搜索文件名、路径或应用";
  updateFormats();
  updateActiveNav();
  loadPage();
}

async function loadSummary() {
  state.data = await api().summary();
  if (state.source === null) state.source = state.data.source;
  const select = id("source");
  if (![...select.options].some(option => option.value === state.source)) select.add(new Option(state.source, state.source));
  select.value = state.source;
  id("disk-title").textContent = state.data.roots ? "本机磁盘 · " + state.data.roots : "本机文件库";
  id("disk-subtitle").textContent = state.data.updated ? "更新 " + state.data.updated.slice(0, 10) : "Everything 索引";
  id("disk-dot").classList.toggle("ready", state.data.ready);
  renderNav();
  updateFormats();
  window.themeHost?.event("summary");
}

async function loadPage() {
  const generation = ++state.generation;
  const start = performance.now();
  window.themeHost?.event("loading");
  resultsGrid.setAttribute("aria-busy", "true");
  resultsGrid.inert = true;
  id("export").disabled = true;
  id("previous").disabled = true;
  id("next").disabled = true;
  try {
    const filters = currentFilter();
    const signature = JSON.stringify(filters);
    const data = await api().page(filters, state.page);
    if (generation !== state.generation) return;
    state.result = data;
    state.elapsed = Math.round(performance.now() - start);
    state.page = data.page;
    state.items = data.items;
    if (state.querySignature !== signature && state.selected && !data.items.some(item => item.key === state.selected.key)) {
      selectItem(null);
    }
    state.querySignature = signature;
    if (window.themeHost?.active === "classic") renderGrid();
    else window.themeHost?.event("page");
    const pages = Math.max(1, Math.ceil(data.count / data.pageSize));
    const first = data.page * data.pageSize + 1;
    const last = Math.min(data.count, first + data.pageSize - 1);
    id("view-total").textContent = state.data?.ready ? number.format(data.count) + " 个项目" : "正在准备本机目录";
    id("grid-title").textContent = data.count ? "第 " + number.format(first) + "–" + number.format(last) + " 项" : "0 项";
    id("page-label").textContent = data.count ? number.format(data.page + 1) + " / " + number.format(pages) : "–";
    id("previous").disabled = data.page === 0;
    id("next").disabled = data.page + 1 >= pages;
    id("export").disabled = !data.count || Boolean(state.activeJob);
    resultsGrid.setAttribute("aria-busy", "false");
    resultsGrid.inert = false;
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
    id("empty-title").textContent = state.data?.ready ? "没有匹配的项目" : "正在准备文件库";
    id("empty-note").textContent = state.data?.ready ? "可切换分类、文件格式或搜索词。" : "正在从 Everything 读取本机目录。";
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
  button.addEventListener("click", () => selectItem(entry));
  button.addEventListener("dblclick", () => act("open_item", entry));
  button.addEventListener("contextmenu", event => {
    event.preventDefault();
    selectItem(entry);
    openMenu(event.clientX, event.clientY, entry);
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
  id("locate").disabled = !entry.locatable;
}

async function act(action, entry = state.selected) {
  closeMenu();
  if (!entry) return;
  try {
    await api()[action](entry.key);
    if (action === "copy_path") notify("已复制路径");
  } catch (error) {
    report(error);
  }
}

function cardKeys(event, index, entry) {
  if (event.key === "Enter") {
    event.preventDefault();
    selectItem(entry);
    act("open_item", entry);
    return;
  }
  if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
    event.preventDefault();
    selectItem(entry);
    const rect = event.currentTarget.getBoundingClientRect();
    openMenu(rect.left + 18, rect.bottom - 13, entry);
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

function openMenu(x, y, entry) {
  const menu = id("context-menu");
  const options = [["打开", "external", () => act("open_item", entry)]];
  if (entry.locatable) options.push(["在资源管理器中定位", "folder", () => act("locate", entry)]);
  options.push(["复制路径", "copy", () => act("copy_path", entry)]);
  if (entry.kind === "应用") options.push(["调整应用分类", "apps", () => editCategory(entry)]);
  menu.replaceChildren(...options.map(([text, icon, handler]) => {
    const item = node("button", "", text);
    item.type = "button";
    item.role = "menuitem";
    item.prepend(glyph(icon));
    item.addEventListener("click", handler);
    return item;
  }));
  menu.hidden = false;
  menu.style.left = Math.max(5, Math.min(x, innerWidth - menu.offsetWidth - 6)) + "px";
  menu.style.top = Math.max(5, Math.min(y, innerHeight - menu.offsetHeight - 6)) + "px";
  menu.firstElementChild.focus({ preventScroll: true });
}

function closeMenu() {
  id("context-menu").hidden = true;
}

let editing = null;
function editCategory(entry) {
  closeMenu();
  editing = entry;
  id("category-item").textContent = entry.name;
  id("app-category").value = entry.category;
  id("category-dialog").returnValue = "cancel";
  id("category-dialog").showModal();
}

id("category-dialog").addEventListener("close", async () => {
  if (id("category-dialog").returnValue !== "save" || !editing || id("app-category").value === editing.category) return;
  try {
    await api().assign(editing.key, id("app-category").value);
    await loadSummary();
    await loadPage();
    notify("应用分类已保存");
  } catch (error) {
    report(error);
  }
});

function showSettings() {
  id("source").value = state.source;
  id("settings").returnValue = "cancel";
  id("settings").showModal();
}

async function startRefresh(rebuild = false) {
  try {
    const job = await api().refresh(state.source || "", rebuild);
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
  }
}

async function checkJob() {
  try {
    const job = await api().job();
    if (job.status === "running") {
      status(job.message, true);
      jobTimer = setTimeout(checkJob, 500);
      return;
    }
    state.activeJob = 0;
    window.themeHost?.event("job");
    id("refresh").disabled = false;
    id("rebuild").disabled = false;
    status(job.message || "双击打开项目");
    if (job.status === "error") {
      id("export").disabled = !state.result?.count;
      notify(job.message, true);
    } else {
      await loadSummary();
      await loadPage();
    }
  } catch (error) {
    report(error);
  }
}

id("settings").addEventListener("close", () => {
  if (id("settings").returnValue === "save") state.source = id("source").value;
});
id("settings-button").addEventListener("click", showSettings);
id("refresh").addEventListener("click", () => startRefresh());
id("rebuild").addEventListener("click", () => {
  id("settings").close("cancel");
  startRefresh(true);
});
id("open").addEventListener("click", () => act("open_item"));
id("locate").addEventListener("click", () => act("locate"));
id("copy").addEventListener("click", () => act("copy_path"));
id("export").addEventListener("click", async () => {
  id("export").disabled = true;
  try {
    if (await api().export(currentFilter())) notify("筛选结果已导出");
  } catch (error) {
    report(error);
  } finally {
    id("export").disabled = !state.result?.count || Boolean(state.activeJob);
  }
});
id("search").addEventListener("input", () => {
  const value = id("search").value;
  id("clear-search").hidden = !value;
  id("search-shortcut").hidden = Boolean(value);
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.filters.text = value.trim();
    state.page = 0;
    loadPage();
  }, 190);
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
  state.filters.order = event.currentTarget.value;
  state.page = 0;
  loadPage();
});
id("previous").addEventListener("click", () => { state.page -= 1; loadPage(); });
id("next").addEventListener("click", () => { state.page += 1; loadPage(); });
document.addEventListener("click", event => { if (!event.target.closest("#context-menu")) closeMenu(); });
bodyScroll.addEventListener("scroll", closeMenu, { passive: true });
document.addEventListener("keydown", event => {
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
    await loadSummary();
    id("search").placeholder = "在图片中搜索";
    id("crumb").textContent = "文件分类";
    await loadPage();
    if (!state.data.ready) startRefresh(true);
    else status("双击打开 · 右键查看更多操作");
  } catch (error) {
    report(error);
  }
});
