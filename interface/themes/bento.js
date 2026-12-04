window.themeHost.register("bento",(root,c)=>{
  const s=c.state, extra=c.viewFilters(), $=sel=>root.querySelector(sel);
  const types=["图片","视频","音频","文档","表格","演示","压缩文件","应用"];
  const fmt=n=>Number(n||0).toLocaleString("zh-CN");
  const color=c.colorOf;
  const icon=name=>c.icon(typeStyle[name]?.[0] || (name==="应用"?"apps":"grid"));
  let home=!s.view.kind&&!s.filters.text, data=null, version=0, dismissed=false, projectsOpen=false, projectTimer;
  let projectSearchGeneration=0, searchScope="library", diskTimer, diskQuery, assetTimer, assetRevision, assetPreview;
  let diskPeek, launchRequest, activeLocation=null, recentFeed=null;
  let cleanupPanel=null,cleanupController=null;
  let organizerHome=window.themeHost.bentoHomeMode==="organizer";
  const scoped=()=>searchScope!=="library";
  const foldPath=value=>value.replace(/^"(.+)"$/,"$1").replaceAll("\\","/").toLowerCase();
  const isDrivePath=value=>/^[a-z]:\//.test(foldPath(value));
  extra.launcherRank = true;
  extra.typeFirst = !s.view.kind && !!s.filters.text;
  const more=(label,attr)=>`<button class="clean more" ${attr}>${label}</button>`;
  const title=(ic,label,tail="")=>`<h3>${c.icon(ic)}${label}${tail}</h3>`;
  const coverPalette=Object.entries(c.colors).map(([kind,fill])=>
    `.bento-cover[data-cover-kind="${CSS.escape(kind)}"]{--art-fill:${fill};--art-paper:color-mix(in srgb,${fill} 38%,#fffdfa)}`).join("\n");
  root.innerHTML=`<style>${coverPalette}</style><header class="top"><div class="logo"><i>${c.icon("grid")}</i>IndexDesk</div>
    <nav class="tabs" aria-label="主导航">${["首页","文件","应用","项目","整理"].map(x=>`<button data-tab="${x}" ${x==="整理"?"data-organizer-entry":""}><span>${x}</span></button>`).join("")}</nav><div class="sp"></div>
    <button class="btn" data-action="export">${c.icon("download")}<span>导出</span></button><button class="btn" data-action="refresh">${c.icon("refresh")}<span data-refresh-label>更新索引</span></button>
    <button class="btn icon-only" data-action="theme" title="切换视图" aria-label="切换视图">${c.icon("appearance")}</button>
    <button class="btn icon-only" data-action="settings" title="设置" aria-label="设置">${c.icon("settings")}</button></header>
    <main class="bento-settings-slot" aria-label="设置"><slot name="bento-settings"></slot></main>
    <div class="bento-controls bento-global-search">
      <label>${c.icon("search")}<input type="search" class="soft-input" data-search data-hsearch data-bsearch aria-label="搜索应用、文件、项目或路径"></label>
      <div class="bento-scope" aria-label="搜索范围">
        <button type="button" data-scope="library" aria-pressed="true">文件库</button>
        <button type="button" data-scope="disk" aria-pressed="false">全盘</button>
        <button type="button" data-scope="content" aria-pressed="false">画面文字</button>
      </div>
    </div>
    <main class="virtual-workspace" data-organizer hidden></main>
    <main class="grid bento-overview" data-home>
      <section class="first-library" data-first-library hidden aria-labelledby="first-library-title">
        <div class="library-connection"><h2 id="first-library-title"><span class="scope-emblem" aria-hidden="true">${c.icon("folder")}</span>本机文件整理</h2>
        <p data-index-availability></p>
        <div><button class="btn y" data-open-organizer>浏览全盘虚拟分类</button><button class="btn" data-action="connect-index">设置索引范围</button></div></div>
      </section>
      <section class="t search"><div class="hero-top"><div><h2 data-salute></h2><small data-greeting></small><div class="home-counts">
        <button data-view="文件">文件 <b data-home-count="files">—</b></button>
        <button data-view="应用">应用 <b data-home-count="apps">—</b></button>
        <button data-view="项目">项目 <b data-home-count="projects">—</b></button></div></div><div data-hero-scope></div></div><div data-hero-input></div><div>
      <div class="sug" data-index-tips>${[["week","本周的图片"],["png","PNG 图片"],["video","最近的视频"],["documents","本周修改的文档"]].map(([key,label])=>`<button data-suggest="${key}"><span>${label}</span></button>`).join("")}</div>
      <div class="sug" data-app-tips hidden><button data-view="应用"><span>全部应用</span></button><button data-view="桌面"><span>桌面快捷方式</span></button></div></div><div data-history-tools hidden></div></section>
      <section class="t home-shortcuts">${title("folder","常用位置",more("系统入口","data-all-shortcuts"))}
        <div class="home-shortcut-grid" data-home-shortcuts id="bento-places"></div>
        <button type="button" class="home-expand" data-expand-places aria-controls="bento-places" aria-expanded="false" hidden>更多位置</button></section>
      <section class="t disk"><button type="button" class="storage-summary" data-open-storage aria-label="磁盘储存空间，查看占用排行">
        <strong class="disk-heading">${c.icon("drive")}磁盘储存空间 <span aria-hidden="true">›</span></strong>
        <div class="disk-total"><b class="v" data-size>—</b><small>已用</small></div>
        <div class="bar" data-storage aria-hidden="true"></div><span data-storage-free></span></button>
        <div class="storage-breakdown"><small data-indexed-size></small><div class="bar" data-storage-types aria-hidden="true"></div>
        <div class="lg" data-legend></div></div><button class="btn disk-clean" data-show-insights>空间清理</button></section>
      <section class="home-files" aria-labelledby="bento-file-types">
        <header><h3 id="bento-file-types">${c.icon("files")}分类浏览</h3><select class="vt-jump" data-virtual-jump aria-label="跳转到全盘大类"></select><button class="home-file-recent" data-recent>最近修改 ${c.icon("right")}</button></header>
        <div class="types" data-tiles></div>
      </section>
      <section class="t apps">${title("apps","启动台",'<span class="launcher-tools">'+more("管理固定项","data-manage-pins")+more("所有应用 ›","data-launch-all")+'</span>')}<div class="ag" data-apps id="bento-app-grid"></div>
        <button type="button" class="home-expand" data-expand-apps aria-controls="bento-app-grid" aria-expanded="false" hidden></button></section>
      <section class="t week">${title("sort","本周修改",more("按日期查看","data-timeline"))}<div class="chart" data-week></div></section>
      <section class="t project-tile"><button type="button" class="project-overview" data-tab="项目">
        <span class="project-tile-label"><i>${c.icon("folder")}</i><strong>项目</strong></span>
        <small class="home-scan-status" data-project-scanning hidden>更新中</small><strong class="project-tile-number" data-project-count></strong><span aria-hidden="true">›</span>
      </button><div class="recent-projects" data-recent-projects></div></section>
      <section class="t recent-changes">${title("files","最近修改",more("全部 ›","data-recent"))}<div data-recent-list></div></section>
      <section class="t music" data-home-audio><h3>${c.icon("audio")}最近音频</h3><div class="audio-line"><span class="equalizer" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span><strong data-audio-title>暂无音频</strong><button class="btn" data-play-audio hidden aria-label="播放最近音频">播放</button></div><small data-audio-state></small></section>
    </main><main class="bento-browser" data-browser hidden><div class="bento-controls">
      <button type="button" class="btn" data-history-back>返回</button><span data-location-label aria-label="当前位置"></span>
      <button type="button" class="btn" data-open-location hidden>在资源管理器中打开</button>
      <select data-category aria-label="分类"></select><select data-file-type aria-label="文件类型"></select>
      <select data-file-directory aria-label="所在目录"></select><select data-format aria-label="格式"></select><select data-range aria-label="修改时间"></select><select data-order aria-label="排序"></select>
      <div class="mode-switch" aria-label="文件排列"><button type="button" data-mode="grid">网格</button><button type="button" data-mode="compact">紧凑列表</button></div><button type="button" class="btn" data-thumbs aria-pressed="true">缩略图</button><button type="button" class="btn" data-restore-apps hidden>已隐藏应用</button><button type="button" class="btn" data-asset-scan hidden>继续识别</button><div data-filter-chips hidden aria-label="当前筛选"></div></div>
      <div class="bento-results"><div class="bento-search-matches">
        <div class="bento-project-matches" data-project-matches hidden></div>
        <section class="bento-disk-peek" data-disk-peek aria-label="全盘匹配" hidden>
          <header><strong>全盘匹配</strong><button type="button" data-scope="disk">查看全盘 ${c.icon("right")}</button></header>
          <div class="bento-disk-peek-items" data-disk-peek-items></div>
        </section></div>
        <div class="bento-items" data-items></div>
        <div class="bento-disk-items" data-disk-items hidden aria-label="全盘结果"></div>
      </div><div class="bento-foot"><span class="theme-status" data-progress></span><span data-disk-status role="status" hidden></span><span data-asset-status hidden></span>
</div></main>
    <main class="bento-projects" data-projects aria-label="项目" hidden>
      <header class="bento-project-heading"><button type="button" class="btn" data-history-back>返回</button><h2>${c.icon("folder")}项目</h2><select class="vt-jump" data-virtual-jump aria-label="跳转到全盘项目或大类"></select><button type="button" class="btn" data-archived>已归档</button></header>
    </main>
    <main class="bento-clean-page" data-clean-page aria-label="空间清理" hidden>
      <header class="bento-project-heading"><button type="button" class="btn" data-history-back>返回</button><h2>空间清理</h2></header>
      <slot name="bento-cleanup"></slot><aside class="clean-timeline"><h3>文件时间线</h3><div data-clean-timeline></div></aside>
    </main><div class="bento-selection" data-selection hidden></div>`;
  const knownFolders=new Set();
  const searchMatches=$(".bento-search-matches");
  const results=$(".bento-results");
  const searchField=$("[data-search]");
  root.addEventListener("click",event=>{
    const button=event.target.closest(".top [data-action],.tabs [data-tab],button[data-action=settings]");
    if(!button)return;
    if(cleanupController?.busy() && button.dataset.action==="settings"){
      event.stopImmediatePropagation();c.notify("正在处理所选文件，完成后可进入设置。");return;
    }
    if(!settingsDialog.open || !settingsDialog.slot || button.dataset.action==="settings")return;
    if(settingsDialog.preserveOnSummon()){
      event.stopImmediatePropagation();sourceError("请先保存设置或取消更改，再离开设置页。");
    }else closeSettings("cancel",false);
  },true);
  root.classList.add("bento31");
  const scopeControl=$(".bento-scope"),searchLabel=searchField.closest("label"),globalSearch=$(".bento-global-search");
  $(".recent-changes h3").childNodes[1].textContent="最近修改与项目";
  $(".recent-changes h3").after($(".project-tile"));
  $("[data-home]").append($(".recent-changes"),$(".apps"),$(".home-files"),$(".week"),$(".music"));
  for(const [i,cls] of ["search","home-shortcuts","disk","recent-changes","apps","home-files","week","music"].entries())$("."+cls).style.setProperty("--i",i);
  const currentHour=new Date().getHours();
  $("[data-salute]").innerHTML=(currentHour<6?"夜深了":currentHour<11?"上午好":currentHour<14?"中午好":currentHour<18?"下午好":"晚上好")+"，<br>今天想找点什么？";
  let audioGrant=null, audioRequest=0, audioKey="", audioLoading=false, audioSample=false;
  const player=new Audio();
  function stopAudio(){
    audioRequest++;audioLoading=false;audioSample=false;player.pause();player.removeAttribute("src");player.load();
    if(audioGrant){c.api().release_project_playback(audioGrant.token).catch(c.report);audioGrant=null;}
  }
  function audioUI(){
    const item=data?.audio,playing=!player.paused;
    $(".music").classList.toggle("playing",playing);
    $(".music").classList.toggle("empty",!item);
    $("[data-audio-title]").textContent=item?.name||"暂无音频";
    $("[data-play-audio]").hidden=!item;
    $("[data-play-audio]").disabled=audioLoading;
    $("[data-play-audio]").textContent=playing?"暂停":"播放";
    $("[data-play-audio]").setAttribute("aria-label",(playing?"暂停":"播放")+(item?.name||"最近音频"));
    $("[data-audio-state]").textContent=audioLoading?"正在读取…":item?(audioSample?(playing?"正在试听片段":"音频试听片段"):(playing?"正在播放":"最近修改的音频")):"收录音频后可在这里试听";
  }
  for(const name of ["play","pause","ended"])player.addEventListener(name,audioUI);
  $("[data-play-audio]").onclick=async()=>{
    if(!player.paused){player.pause();return;}
    if(!data?.audio||audioLoading)return;
    const ticket=++audioRequest;audioLoading=true;audioUI();
    try{
      if(!audioGrant){
        const grant=await c.api().file_playback(data.audio.key);
        if(ticket!==audioRequest){await c.api().release_project_playback(grant.token);return;}
        audioGrant=grant;player.src=grant.url;
      }
      try{await player.play();}
      catch(error){
        if(ticket!==audioRequest||error.name!=="NotSupportedError"||audioSample)throw error;
        const sample=await c.api().project_media_sample(audioGrant.token,0);
        if(ticket!==audioRequest)return;
        if(!sample)throw Error("当前编码无法在窗口中试听，可在文件库中打开原音频。");
        player.src=sample;audioSample=true;await player.play();
      }
    }catch(error){if(ticket===audioRequest){stopAudio();c.report(error);}}
    finally{if(ticket===audioRequest)audioLoading=false;audioUI();}
  };
  const history=[];
  const resultCards=new WeakMap();
  let highlightedResult=null,renderedResult=null;
  const offscreenPages=new WeakMap();
  let navigationRevision=0;
  const pinLabel=(item,pinned)=>(pinned?"取消固定 ":"固定到启动台 ")+(item.workTitle||item.name);
  const pinButton=(item,pinned=item.link ? hasLink(item.link,item.target) : c.prefs().pinned.includes(item.key))=>{
    return `<button type="button" class="pin" data-pin ${pinned?"data-pinned":""} aria-label="${c.safe(pinLabel(item,pinned))}">${pinned?"★":"☆"}</button>`;
  };
  function updateResultPin(key,enabled){
    for(const star of root.querySelectorAll('.bento-item[data-item="'+CSS.escape(key)+'"] [data-pin]')){
      star.toggleAttribute("data-pinned",enabled);
      const current=resultCards.get(star.closest("[data-item]"));
      if(current)star.setAttribute("aria-label",pinLabel(current.item,enabled));
      star.textContent=enabled?"★":"☆";
    }
  }
  async function pin(item){
    const existing=c.prefs().pinned;
    const keys=existing.includes(item.key)?existing.filter(key=>key!==item.key):[item.key,...existing];
    const saved=await c.remember({pinned:keys});
    if(!saved){
      if(c.prefs().pinned===keys)c.prefs().pinned=existing;
      return;
    }
    if(c.prefs().pinned===keys)c.prefs().pinned=saved.pinned;
    await fetchData();
    c.notify(saved.pinned.includes(item.key)?"已固定到启动台":"已取消固定");
    updateResultPin(item.key,saved.pinned.includes(item.key));
  }
  const linkKey=(kind,target)=>kind+":"+(kind==="path"?foldPath(target):target);
  const hasLink=(kind,target)=>(data?.links||[]).some(item=>linkKey(item.link,item.target)===linkKey(kind,target));
  let linkWrites=Promise.resolve();
  function toggleLink(kind,target,access=null,desired){
    const write=linkWrites.then(async()=>{
      const enabled=desired ?? !hasLink(kind,target);
      const links=await c.api().pin_link(kind,target,enabled,access);
      const first=!data;
      version++;
      data={...data,links};
      if(kind==="path"){updateResultPin(target,enabled);loadLocations().catch(c.report);}
      if(home)drawLauncher();
      if(first || searchScope==="pins" || home)await fetchData();
      c.notify(enabled?"已固定到启动台":"已取消固定");
    });
    linkWrites=write.catch(()=>{});
    return write;
  }
  function bindProjectPin(button,project){
    const paint=()=>button.textContent=hasLink("project",project.id)?"取消固定":"固定到启动台";
    paint();
    button.onclick=async()=>{
      button.disabled=true;
      try{await toggleLink("project",project.id);paint();}
      catch(error){c.report(error);}
      finally{button.disabled=false;}
    };
  }
  function markSection(){
    const settingsActive=Boolean(settingsDialog.open && settingsDialog.slot);
    const settingsButton=$('.top [data-action="settings"]');
    if(settingsActive)settingsButton.setAttribute("aria-current","page");
    else settingsButton.removeAttribute("aria-current");
    const section=settingsActive?"":projectsOpen?"项目":home?(organizerHome?"整理":"首页"):scoped()?"":s.view.kind;
    for(const button of root.querySelectorAll(".tabs [data-tab]")){
      const active=button.dataset.tab===section;
      button.firstElementChild.classList.toggle("on",active);
      if(active)button.setAttribute("aria-current","page");else button.removeAttribute("aria-current");
    }
  }
  $('slot[name="bento-settings"]').addEventListener("slotchange",markSection);
  function top(){
    markSection();
    const pageTitle={system:"首页 › 系统入口",pins:"首页 › 管理固定项",recent:"首页 › 最近修改",cleanup:"空间清理",disk:"全盘",content:"画面文字"};
    $("[data-location-label]").textContent=activeLocation?(activeLocation.trail || "首页")+" › "+activeLocation.name:scoped()?pageTitle[searchScope]:s.filters.text?"搜索结果":[s.view.kind,s.view.category].filter(Boolean).join(" › ")||"文件库";
    $("[data-open-location]").hidden=!activeLocation;
    const wasEditing=root.getRootNode().activeElement===searchField;
    const showOrganizer=home&&!projectsOpen&&organizerHome;
    organizer.show(showOrganizer);
    updateJumps(projectsOpen?"项目":home&&!showOrganizer?"首页":"");
    $("[data-home]").hidden=projectsOpen||!home||showOrganizer;
    root.getRootNode().host.toggleAttribute("data-overview", !$("[data-home]").hidden);
    const native=s.data?.indexMode==="native";
    scopeControl.querySelector('[data-scope="disk"]').hidden=native && !s.data.everythingConnected;
    const setup=s.data?.ready===false;
    const historyOnly=s.data?.ready && s.data.indexMode!=="native" && s.data.everythingConnected===false;
    const setupCard=$("[data-first-library]"), historyTools=$("[data-history-tools]");
    setupCard.hidden=!setup;
    historyTools.hidden=!historyOnly;
    const connection=$(".library-connection"), connectionHost=historyOnly?historyTools:setupCard;
    if(connection.parentElement!==connectionHost)connectionHost.append(connection);
    $("[data-index-availability]").textContent=setup
      ?"正在准备本地文件索引。可在设置中选择目录和磁盘。"
      :"Everything 暂未连接。文件搜索使用历史快照，本机目录仍可整理。";
    const inHero=home&&!projectsOpen&&!showOrganizer;
    globalSearch.hidden=inHero || showOrganizer;
    const inputHost=inHero?$("[data-hero-input]"):globalSearch;
    if(searchLabel.parentElement!==inputHost){
      inputHost.prepend(searchLabel);
      (inHero?$("[data-hero-scope]"):globalSearch).append(scopeControl);
      if(wasEditing)searchField.focus({preventScroll:true});
    }
    $("[data-restore-apps]").hidden=s.view.kind!=="应用"||!(c.prefs().hidden_apps||[]).length;
    $(".mode-switch").hidden=["cleanup","pins","system","recent"].includes(searchScope);
    $("[data-thumbs]").hidden=$(".mode-switch").hidden;
    if(!inHero&&(audioGrant||audioLoading))stopAudio();
    if(inHero)audioUI();
    enhance.navigation();
    $("[data-app-tips]").hidden=!setup;
    $("[data-index-tips]").hidden=setup;
    searchField.placeholder="搜索应用、文件、项目或路径";
    searchField.setAttribute("aria-label","搜索应用、文件、项目或路径");
    const cleaning=searchScope==="cleanup";
    $("[data-browser]").hidden=projectsOpen||home||cleaning;
    $("[data-clean-page]").hidden=!cleaning;
    if(!cleaning && cleanupPanel?.isConnected)cleanupPanel.remove();
    $("[data-projects]").hidden=!projectsOpen;
    if (projectsOpen || home) $("[data-selection]").hidden=true;
    $('.top [data-action="refresh"]').hidden=projectsOpen||scoped();
    const exportButton=$('.top [data-action="export"]');
    exportButton.hidden=home||projectsOpen||scoped();
    exportButton.querySelector("span").textContent="导出 "+fmt(s.result?.count)+" 项";
    exportButton.title=s.result?.count?"导出当前筛选结果":"没有可导出的结果";
    for(const scope of root.querySelectorAll("[data-scope]")) {
      scope.setAttribute("aria-pressed",String(scope.dataset.scope===searchScope));
    }
    $("[data-category]").hidden=$("[data-order]").hidden=scoped();
    $("[data-items]").hidden=scoped();
    $("[data-disk-items]").hidden=!scoped();
    $("[data-disk-status]").hidden=!scoped();
    $("[data-browser] [data-progress]").hidden=scoped();
    const content=searchScope==="content";
    $("[data-asset-scan]").hidden=$("[data-asset-status]").hidden=!content;
    searchField.placeholder=activeLocation?"在"+activeLocation.name+"中查找":content?"输入截图或录屏里出现过的文字":
      searchScope==="disk"?"实时查找文件名、目录或完整路径":searchField.placeholder;
    const summary=$("[data-greeting]");
    summary.textContent=s.data?.indexMode==="native"?"本地文件索引":setup?"正在更新文件库":"文件库概览";
    const counts=s.data?.counts;
    for(const el of root.querySelectorAll("[data-home-count]")){
      const n=counts?.[el.dataset.homeCount];
      if(n!==undefined)el.textContent=fmt(n);
    }
    const filePage=!scoped() && !home && !projectsOpen && s.view.kind==="文件";
    $("[data-category]").hidden=scoped()||filePage;
    $("[data-file-type]").hidden=$("[data-file-directory]").hidden=!filePage;
    if(filePage){
      const choices={"":"全部类型",screenshots:"截图","文档":"文档","压缩文件":"压缩包","安装包":"安装包",media:"音视频","代码":"代码"};
      for(const group of c.files())choices[group.name]??=group.name;
      c.opts(root,"[data-file-type]",choices,extra.fileType||s.view.category);
      const folders={"":"全部目录"};
      for(const entry of (s.data?.nativeStats?.roots||[])){
        const path=typeof entry==="string"?entry:entry.path;
        if(path && entry.enabled!==false)folders[path]=c.friendlyPath(path);
      }
      for(const place of knownLocations)if(place.path)folders[place.path]=place.name;
      for(const path of knownFolders)folders[path]=c.friendlyPath(path);
      if(extra.folder)folders[extra.folder]=c.friendlyPath(extra.folder);
      folders.__choose="选择其他目录…";
      c.opts(root,"[data-file-directory]",folders,extra.folder||"");
    }
    const cats=s.view.kind==="应用"?{"应用|":"所有应用","desktop":"桌面快捷方式"}:s.view.kind==="文件"?{"文件|":"所有文件"}:{"":"全部内容","文件|":"所有文件","应用|":"所有应用"};
    for(const group of s.data?.groups || [])if(!s.view.kind || s.view.kind===group.kind)cats[group.kind+"|"+group.name]=group.name;
    c.opts(root,"[data-category]",cats,extra.desktopOnly?"desktop":s.view.kind?s.view.kind+"|"+s.view.category:"");
    c.opts(root,"[data-format]",c.formatChoices(),s.filters.extension);
    $("[data-format]").hidden=scoped()||Object.keys(c.formatChoices()).length<2;
    const orders={"最近修改":"最近修改","名称 A–Z":"名称 A–Z","从大到小":"从大到小"};
    const hasQuery=Boolean(s.filters.text);
    c.opts(root,"[data-order]",hasQuery?{"按类型":"按类型","相关度":"相关度",...orders}:orders,
      hasQuery && extra.typeFirst?"按类型":hasQuery && extra.launcherRank?"相关度":s.filters.order);
    c.opts(root,"[data-range]",c.rangeOptions(),extra.range||"");
    $("[data-range]").hidden=scoped();
    const chips=$("[data-filter-chips]");
    chips.replaceChildren();
    const chip=(label,clear)=>{
      if(!label)return;
      const button=node("button","btn",label+" ×");
      button.setAttribute("aria-label","移除筛选："+label);
      button.onclick=clear;chips.append(button);
    };
    chip(s.view.category||s.view.kind,()=>c.choose());
    chip(s.filters.extension,()=>{s.filters.extension="";c.request();});
    chip(extra.range && c.rangeOptions()[extra.range],()=>c.range(""));
    chip(extra.desktopOnly && "桌面快捷方式",()=>{delete extra.desktopOnly;c.request();});
    chip(extra.folder,()=>{delete extra.folder;c.request();});
    if(scoped())chips.replaceChildren();
    if(activeLocation)chip("位置："+activeLocation.name,()=>view("全盘"));
    chips.hidden=!chips.childElementCount;
  }
  function tiles(){
    const totals=new Map((data?.totals || []).map(i=>[i.name,i]));
    const count=name=>name==="应用"?c.programs().reduce((n,i)=>n+i.count,0):(c.files().find(i=>i.name===name)?.count||0);
    const grid=$("[data-tiles]");
    if(!grid.childElementCount)grid.innerHTML=types.map(name=>`<button class="ty" data-view="${name}" style="--c:${color(name)}"><i aria-hidden="true">${icon(name)}</i><span>${name}</span><b></b></button>`).join("");
    for(const button of grid.children){
      const name=button.dataset.view;
      button.querySelector("b").textContent=fmt(totals.get(name)?.count ?? count(name));
    }
  }
  const coverContent=iconName=>`<span class="bento-cover-symbol" aria-hidden="true">${c.icon(iconName)}</span>`;
  const bindArtwork=(target,item)=>c.bindImage(target,item,{natural:true,iconFallback:item.kind==="应用"});
  let resumeTicket=0;
  async function showResume(){
    const ticket=++resumeTicket, list=$("[data-recent-projects]");
    const projects=await window.projectView.recentVisits();
    if(ticket!==resumeTicket||!root.isConnected||!home)return;
    const focused=root.getRootNode().activeElement?.dataset.resume;
    if(!projects.length){list.replaceChildren();return;}
    const existing=new Map([...list.querySelectorAll("[data-resume]")].map(button=>[button.dataset.resume,button]));
    if(!list.querySelector(".recent-project-label"))list.prepend(node("small","recent-project-label","最近访问"));
    for(const [index,project] of projects.entries()){
      let button=existing.get(project.id);
      if(!button){
        button=node("button","project-resume");
        button.type="button";button.dataset.resume=project.id;
        button.append(node("strong"));
      }
      existing.delete(project.id);
      const title=button.firstElementChild;
      if(title.textContent!==project.title)title.textContent=project.title;
      const file=button.querySelector("small");
      if(project.matchedFile){
        if(!file)button.append(node("small",null,project.matchedFile.name));
        else if(file.textContent!==project.matchedFile.name)file.textContent=project.matchedFile.name;
      }else file?.remove();
      button.title=project.matchedFile?.key || project.anchor;
      button.onclick=()=>view("项目",project);
      // A refresh can finish between pointer-down and pointer-up on this button.
      const position=list.children[index+1] || null;
      if(button!==position)list.insertBefore(button,position);
    }
    for(const removed of existing.values())removed.remove();
    if(focused)list.querySelector('[data-resume="'+CSS.escape(focused)+'"]')?.focus({preventScroll:true});
  }
  let locationVersion=0,knownLocations=[];
  async function loadLocations(){
    const version=++locationVersion;
    const locations=await c.api().browse_locations();
    if(!root.isConnected || version!==locationVersion)return;
    knownLocations=locations;
    const recycle=c.systemPages().find(page=>page.id==="recycle");
    const places=recycle?[...locations,recycle]:locations;
    const morePlaces=$("[data-expand-places]");
    const grid=$("[data-home-shortcuts]");
    const buttons=places.map(place=>{
      const button=node("button","home-shortcut");
      button.type="button";button.dataset.place=place.id;button.title=place.path || place.name;
      if(place.path)button.dataset.locationPath=place.path;
      button.innerHTML=c.icon(({downloads:"download",drive:"drive",recycle:"archive"})[place.id] || "folder");
      button.append(node("span",null,place.name));
      button.onclick=()=>place.path?view("全盘",null,true,place):c.openSystemPage(place);
      return button;
    });
    const expanded=morePlaces.getAttribute("aria-expanded")==="true";
    const updatePlaces=open=>{
      buttons.forEach((button,index)=>{button.hidden=index>=3 && !open;});
      morePlaces.hidden=buttons.length<=3;
      morePlaces.setAttribute("aria-expanded",String(open));
      morePlaces.textContent=open?"收起位置":"更多位置";
    };
    grid.replaceChildren(...buttons);
    updatePlaces(expanded);
    morePlaces.onclick=()=>updatePlaces(morePlaces.getAttribute("aria-expanded")!=="true");
  }
  loadLocations().catch(c.report);
  $("[data-open-location]").onclick=()=>activeLocation && c.api().disk_file_action("open",activeLocation.path,activeLocation.access).catch(c.report);
  $("[data-all-shortcuts]").onclick=()=>view("系统入口");
  function systemEntries(){
    const icons={"常用位置":"folder","文件管理":"files","系统设置":"settings","系统操作":"apps"};
    const box=$("[data-disk-items]");
    box.replaceChildren();
    for(const [group,iconName] of Object.entries(icons)){
      const items=c.systemPages().filter(p=>p.group===group);
      if(!items.length)continue;
      const heading=node("h3","scope-heading",group);
      box.append(heading);
      for(const page of items){
        const button=node("button","scope-file");
        button.type="button";button.dataset.systemPage=page.id;button.innerHTML=c.icon(iconName);
        button.append(node("strong",null,page.name));
        button.onclick=()=>{
          const place=knownLocations.find(p=>p.aliases.includes(page.id));
          if(place)view("全盘",null,true,place);
          else if(page.id==="computer")view("全盘");
          else c.openSystemPage(page);
        };
        box.append(button);
      }
    }
    $("[data-disk-status]").textContent=c.systemPages().length+" 个系统入口";
  }
  $("[data-show-insights]").onclick=()=>window.openStorageCleanup(c);
  function changedFile(item,quickOpen=false){
    const row=node("button","changed-file");
    row.type="button";row.setAttribute("aria-pressed","false");
    const label=node("span");label.append(node("strong"),node("small"));
    row.append(node("i"),label,node("time"));
    updateChangedFile(row,item);
    bindResult(row,item,"recent",quickOpen);
    return row;
  }
  function updateChangedFile(row,item){
    const date=item.dateText||"", day=date.slice(0,10);
    const stamp=day===c.localDay() || day===c.localDay(c.moveDay(new Date(),-1))?c.shortDate(date)+" "+date.slice(11,16):date;
    const icon=c.iconFor(item);
    if(row.dataset.iconName!==icon){row.firstChild.innerHTML=c.icon(icon);row.dataset.iconName=icon;}
    row.querySelector("strong").textContent=item.name;
    row.querySelector("small").textContent=item.path.replace(/[\\/][^\\/]*$/,"");
    row.querySelector("time").textContent=stamp||"日期未知";
    row.title=item.name+"\n"+item.path;
  }
  function showChanges(day="",saved=null){
    const box=$("[data-disk-items]"),status=$("[data-disk-status]");
    const feed=recentFeed=saved || {day,list:node("div","changed-days"),sections:new Map(),ready:false};
    box.replaceChildren(feed.list);
    const active=()=>recentFeed===feed && searchScope==="recent" && root.isConnected;
    const filters={kind:"文件",order:"最近修改"};
    async function extend(state){
      if(!active() || state.busy || state.done)return;
      const {section,marker,record}=state;
      state.busy=true;
      feed.observer.unobserve(marker);
      try{
        const items=await c.api().daily_entries(filters,record.day,state.offset,60,false);
        const before=section.getBoundingClientRect(),above=active() && before.bottom<=box.getBoundingClientRect().top;
        marker.before(...items.map(item=>changedFile(item)));
        state.offset+=items.length;
        state.done=items.length<60 || state.offset>=record.count;
        marker.replaceChildren();section.removeAttribute("data-waiting");
        if(state.done)marker.remove();
        if(above)box.scrollTop+=section.getBoundingClientRect().height-before.height;
      }catch(error){
        const retry=node("button","btn","重试读取 "+(record.day||"日期未知"));
        retry.title=error.message||String(error);
        retry.onclick=()=>{marker.replaceChildren();extend(state);};
        marker.replaceChildren(retry);
      }finally{
        state.busy=false;
        if(active() && !state.done && !marker.childElementCount)feed.observer.observe(marker);
      }
    }
    function observe(){
      feed.observer?.disconnect();
      feed.observer=new IntersectionObserver(entries=>{
        for(const entry of entries)if(entry.isIntersecting)extend(feed.sections.get(entry.target));
      },{root:box,rootMargin:"140px 0px"});
      for(const [marker,state] of feed.sections)if(!state.done && !state.busy && !marker.childElementCount)feed.observer.observe(marker);
      status.textContent=fmt(feed.count)+" 个文件 · 按修改日期";
    }
    if(feed.ready){observe();selection();return;}
    status.textContent="正在读取修改日期…";
    const ticket=feed.request={};
    c.api().chronology(filters).then(({days})=>{
      if(feed.request!==ticket)return;
      feed.count=days.reduce((sum,r)=>sum+r.count,0);
      if(feed.day && !days.some(r=>r.day===feed.day)){
        days.push({day:feed.day,count:0});
        days.sort((a,b)=>b.day.localeCompare(a.day));
      }
      const sections=days.map(record=>{
        const section=node("section","changed-day"), marker=node("div","changed-marker");
        section.dataset.changedDay=record.day;section.setAttribute("aria-label",record.day||"日期未知");
        section.append(node("h3",null,(record.day||"日期未知")+" · "+fmt(record.count)+" 项"));
        if(record.count){
          section.dataset.waiting="";
          section.append(marker);
          feed.sections.set(marker,{section,marker,record,offset:0,busy:false,done:false});
        }else section.append(node("p",null,"当天没有修改的文件"));
        return section;
      });
      feed.list.replaceChildren(...sections);
      if(!sections.length)feed.list.append(node("p",null,"文件库里还没有文件"));
      feed.ready=true;
      if(!active())return;
      observe();
      const target=feed.day && feed.list.querySelector('[data-changed-day="'+CSS.escape(feed.day)+'"]');
      if(target)box.scrollTop+=target.getBoundingClientRect().top-box.getBoundingClientRect().top;
    }).catch(error=>{
      if(!active() || feed.request!==ticket)return;
      status.textContent=error.message||String(error);
      const retry=node("button","btn","重新读取最近修改");
      retry.onclick=()=>showChanges(feed.day);feed.list.replaceChildren(retry);
    });
  }
  function draw(){
    if(audioKey!==(data?.audio?.key||"")){stopAudio();audioKey=data?.audio?.key||"";}
    audioUI();
    tiles();
    showResume().catch(c.report);
    drawLauncher();
    const now=new Date(), mon=c.moveDay(now,-(now.getDay()+6)%7), byDay=new Map((data?.activity||[]).map(i=>[i.day,i.count]));
    const days=Array.from({length:7},(_,i)=>c.localDay(c.moveDay(mon,i)));
    const counts=days.map(day=>byDay.get(day)||0);
    const scaled=counts.map((count,i)=>{
      const others=counts.filter((_,j)=>j!==i).sort((a,b)=>a-b);
      return Math.min(count,Math.max(1,5*(others[2]+others[3])));
    });
    const max=Math.max(1,...scaled);
    $("[data-week]").replaceChildren(...days.map((day,i)=>{
      const button=node("button",day===c.localDay(now)?"today":"");
      button.type="button";button.dataset.day=day;
      const bar=node("i"), clipped=scaled[i]<counts[i];
      if(clipped)bar.dataset.clipped="";
      bar.style.height=Math.max(3,Math.round(52*scaled[i]/max))+"px";
      button.title=day+" · "+fmt(counts[i])+" 项"+(clipped?"（柱高已截断）":"");
      button.setAttribute("aria-label",button.title);
      button.append(node("b",null,fmt(counts[i])),bar,node("small",null,"一二三四五六日"[i]));
      button.onclick=()=>view("最近修改",day);
      return button;
    }));
    const recent=data?.recent||[],list=$("[data-recent-list]");
    const old=new Map([...list.querySelectorAll(".changed-file")].map(row=>[row.dataset.item,row]));
    const focused=root.getRootNode().activeElement;
    const position=[...list.children].indexOf(focused);
    if(recent.length)list.querySelector(":scope > small")?.remove();
    recent.forEach((item,index)=>{
      let row=old.get(item.key);
      if(row){
        Object.assign(resultCards.get(row).item,item);
        updateChangedFile(row,item);
        old.delete(item.key);
      }else row=changedFile({...item},true);
      const before=list.children[index]||null;
      if(before!==row)list.insertBefore(row,before);
    });
    for(const removed of old.values())removed.remove();
    if(!list.childElementCount)list.append(node("small",null,"暂无最近修改的文件"));
    if(position>=0 && root.getRootNode().activeElement!==focused){
      const remaining=list.querySelectorAll(".changed-file");
      (focused.isConnected?focused:remaining[Math.min(position,remaining.length-1)]||$(".recent-changes [data-recent]")).focus({preventScroll:true});
    }
  }
  const pinKey=item=>item.link?linkKey(item.link,item.target):item.key;
  function launcherEntries(){
    const byKey=new Map([...(data?.pins||[]),...(data?.links||[])].map(item=>[pinKey(item),item]));
    return [...new Set([...(data?.pinOrder||[]),...byKey.keys()])].map(key=>byKey.get(key)).filter(Boolean);
  }
  function launcherGroups(){
    const seen=new Set();
    function collect(items,limit){
      const visible=[];
      for(const item of items){
        const key=item.link==="project"?pinKey(item):foldPath(item.path);
        if(seen.has(key) || item.available===false)continue;
        seen.add(key);visible.push(item);
        if(visible.length>=limit)break;
      }
      return visible;
    }
    return [["已固定",collect(launcherEntries(),Infinity)],["最近使用",collect(data?.recentApps||[],12)],
      ["桌面快捷方式",collect(data?.apps||[],18)]];
  }
  async function launchPinned(item){
    if(!item.link){await c.act("open_item",item);return;}
    if(!item.available){c.notify("固定项已移动或当前不可用",true);return;}
    if(item.link==="project"){view("项目",item.project);return;}
    if(hasLink("path",item.target))await c.api().open_pinned_path(item.target);
    else await c.api().disk_file_action(item.action,item.target,item.access);
    if(window.themeHost.summoned){
      window.themeHost.summoned=false;
      await c.api().window_action("minimize");
    }
  }
  async function changeLauncherPin(item){
    if(home && !homeLayout)homeLayout=launcherGroups();
    if(item.link)await toggleLink(item.link,item.target,item.access);
    else await pin(item);
  }
  let homeLayout=null;
  let expandedLauncher=false;
  const launcherEvents=new AbortController();
  const compactLauncher=matchMedia("(min-width:780px) and (max-height:720px)");
  const drawLauncher=renderAfterPointerRelease($("[data-apps]"),renderLauncher,()=>home,launcherEvents.signal);
  compactLauncher.addEventListener("change",drawLauncher,{signal:launcherEvents.signal});
  $("[data-expand-apps]").onclick=()=>{expandedLauncher=!expandedLauncher;drawLauncher();};
  function launchSubtitle(item,peers){
    if(peers.length<2)return "";
    const program=entry=>entry.target || entry.path;
    const basename=path=>path.split(/[\\/]/).pop();
    const label=basename(program(item));
    const others=peers.filter(peer=>peer!==item);
    if(!others.some(peer=>basename(program(peer)).toLowerCase()===label.toLowerCase()))return label;
    const path=others.some(peer=>program(peer)===program(item))?item.path:program(item);
    return label+" · "+path.slice(0,-basename(path).length);
  }
  function renderLauncher(){
    const grid=$("[data-apps]"), groups=homeLayout || launcherGroups();
    const entries=groups.flatMap(([,items])=>items);
    $("[data-home]").classList.toggle("apps-available",entries.length>0);
    const names=new Map();
    for(const item of entries){
      const name=item.name.toLocaleLowerCase();
      if(!names.has(name))names.set(name,[]);
      names.get(name).push(item);
    }
    const focused=grid.contains(root.getRootNode().activeElement)?root.getRootNode().activeElement:null;
    const focusKey=focused?.closest("[data-launch-entry]")?.dataset.launchEntry;
    const moreApps=$("[data-expand-apps]");
    const focusMore=root.getRootNode().activeElement===moreApps;
    const limit=compactLauncher.matches ? 5 : 9;
    moreApps.hidden=entries.length<=limit;
    if(moreApps.hidden)expandedLauncher=false;
    moreApps.setAttribute("aria-expanded",String(expandedLauncher));
    moreApps.textContent=expandedLauncher?"收起启动台":"展开其余 "+Math.max(0,entries.length-limit)+" 项";
    grid.classList.toggle("expanded",expandedLauncher);
    const tiles=entries.map((item,index)=>{
      const tile=node("div","app-tile");
      tile.hidden=!expandedLauncher && index>=limit;
      tile.dataset.launchEntry=pinKey(item);
      resultCards.set(tile,{item,source:item.link==="path"?"pinnedPath":item.link==="project"?"projectLink":"library"});
      const target=node("button","launch-tile-target");
      target.type="button";
      target.disabled=item.available===false;
      target.title=item.name+(item.path?" · "+item.path:"")+(item.available===false?" · 当前不可用":"");
      const cover=picture(node("i"),item.category==="项目"?"files":item.category==="文件夹"?"folder":c.iconFor(item));
      const palette=["#fff","#ffd9ee","#d9e6ff","#e0f9d1","#fff0ad","#ffe2c5"];
      cover.style.setProperty("--launcher-chip",item.category==="项目"?"#fff0ad":item.category==="文件夹"?"#d9e6ff":palette[index % palette.length]);
      target.append(cover,node("strong",null,item.name));
      const detail=launchSubtitle(item,names.get(item.name.toLocaleLowerCase()));
      if(detail){
        const subtitle=node("small","launch-subtitle",detail);
        subtitle.title=detail;target.append(subtitle);
      }
      if(item.link)target.onclick=()=>launchPinned(item).catch(c.report);
      else c.bindEntry(target,item,{singleClick:true});
      tile.append(target);
      tile.insertAdjacentHTML("beforeend",pinButton(item));
      tile.querySelector("[data-pin]").onclick=()=>changeLauncherPin(item).catch(c.report);
      if(!tile.hidden && !item.link)c.bindImage(cover,item,{natural:true});
      return tile;
    });
    const content=[];
    for(const [label,items] of groups){
      if(!items.length && label==="桌面快捷方式")continue;
      const heading=node("h4","launch-heading",label+" "+items.length);
      heading.hidden=!expandedLauncher || !items.length;
      content.push(heading,...tiles.splice(0,items.length));
    }
    if(!entries.length){
      const browse=node("button","btn launch-empty","浏览应用并固定");
      browse.onclick=()=>view("应用");content.push(browse);
    }
    grid.replaceChildren(...content);
    if(!expandedLauncher&&!moreApps.hidden){grid.append(moreApps);moreApps.classList.add("more-tile");}
    else{grid.after(moreApps);moreApps.classList.remove("more-tile");}
    if(focusMore)moreApps.focus({preventScroll:true});
    if(focusKey){
      const tile=grid.querySelector('[data-launch-entry="'+CSS.escape(focusKey)+'"]');
      const next=tile?.hidden?moreApps:tile?.querySelector(focused.hasAttribute("data-pin")?"[data-pin]":".launch-tile-target");
      next?.focus({preventScroll:true});
    }
  }
  let pinEditPending=false;
  function showPinned(){
    const list=$("[data-disk-items]"), items=launcherEntries();
    list.replaceChildren();
    $("[data-disk-status]").textContent=items.length+" 个固定项";
    const move=async(key,to)=>{
      const order=items.map(pinKey),from=order.indexOf(key);
      if(pinEditPending || from<0 || to<0 || to>=order.length || from===to)return;
      pinEditPending=true;
      try{
        order.splice(to,0,order.splice(from,1)[0]);
        const saved=await c.remember({pin_order:order});
        if(!saved)return;
        data.pinOrder=saved.pin_order;
        if(items[from].category==="文件夹")loadLocations().catch(c.report);
        if(searchScope==="pins"){
          showPinned();
          list.querySelector('[data-pin-key="'+CSS.escape(key)+'"] [data-pin-focus]')?.focus();
        }
      }finally{pinEditPending=false;}
    };
    let dragging=null;
    for(const [index,item] of items.entries()){
      const key=pinKey(item);
      const row=node("div","launch-list-row pin-manager-row");
      row.dataset.pinKey=key;
      row.draggable=true;
      row.ondragstart=event=>{dragging=key;event.dataTransfer.effectAllowed="move";event.dataTransfer.setData("text/plain",key);};
      row.ondragend=()=>{dragging=null;};
      row.ondragover=event=>{if(dragging){event.preventDefault();event.dataTransfer.dropEffect="move";}};
      row.ondrop=event=>{if(dragging){event.preventDefault();move(dragging,index).catch(c.report);dragging=null;}};
      const target=node("button","button project-picker-choice");
      target.type="button";
      target.dataset.pinFocus="";
      target.disabled=item.available===false;
      const info=node("span");
      info.append(node("strong",null,item.name),node("small",null,item.available===false?"当前不可用":item.path));
      target.append(info,node("small",null,item.category));
      target.onclick=()=>launchPinned(item).catch(c.report);
      row.append(target);
      for(const [label,delta] of [["上移",-1],["下移",1]]){
        const button=node("button","btn",label);
        button.type="button";button.disabled=!items[index+delta];button.setAttribute("aria-label",label+" "+item.name);
        button.onclick=()=>move(key,index+delta).catch(c.report);row.append(button);
      }
      const remove=node("button","button","取消固定");
      remove.type="button";
      remove.setAttribute("aria-label","取消固定 "+item.name);
      remove.onclick=async()=>{
        remove.disabled=true;
        try{
          await changeLauncherPin(item);
          if(searchScope==="pins"){
            showPinned();
            const rows=list.querySelectorAll("[data-pin-key]");
            (rows[Math.min(index,rows.length-1)]?.querySelector("button:enabled") || list.querySelector("[data-browse-apps]"))?.focus();
          }
        }
        catch(error){c.report(error);}
        finally{remove.disabled=false;}
      };
      row.append(remove);
      list.append(row);
    }
    if(!items.length)list.append(node("p","dialog-note","还没有固定项。可在文件、全盘结果或项目中固定到启动台。"));
    const browse=node("button","btn","浏览全部应用");
    browse.dataset.browseApps="";browse.onclick=()=>view("应用");list.append(browse);
  }
  let projectStatusVersion=0;
  async function updateProjectCount(){
    const ticket=++projectStatusVersion;
    clearTimeout(projectTimer);
    try {
      const status = await c.api().project_status();
      if(ticket!==projectStatusVersion || !root.isConnected)return;
      const running=status.state==="running",count=$("[data-project-count]");
      $("[data-project-scanning]").hidden=!running;
      if(!running || !count.textContent){
        const projects=await c.api().list_projects();
        if(ticket!==projectStatusVersion || !root.isConnected)return;
        if(s.data?.counts)s.data.counts.projects=projects.length;
        count.textContent=fmt(projects.length);
        $("[data-home-count=projects]").textContent=fmt(projects.length);
      }
      if(running && root.isConnected)projectTimer=setTimeout(updateProjectCount,900);
    }catch(error){if(root.isConnected)c.report(error);}
  }
  function fetchData(){
    if(!s.data?.ready && !s.data?.appsReady)return;
    const current=++version;
    return c.api().dashboard("bento").then(value=>{
      if(!root.isConnected||current!==version)return;
      data=value;
      if(home)draw();
      else if(searchScope==="pins")showPinned();
      c.stripe(root);
    }).catch(c.report);
  }
  function galleryContext(item){
    if(item.kind==="应用") return item.category;
    return c.friendlyPath(item.path.replace(/[\\/][^\\/]+$/,""));
  }
  function resultPinned(item,source){
    if(item.kind==="应用")return c.prefs().pinned.includes(item.key);
    const key=source==="disk"?"file:"+item.path.toLowerCase():item.key;
    return c.prefs().pinned.includes(key) || hasLink("path",item.path);
  }
  function toggleResultPin(item,source){
    if(item.kind==="应用")return pin(item);
    if(item.folder)return toggleLink("path",item.path,item.access);
    const write=linkWrites.then(async()=>{
      const enabled=!resultPinned(item,source),raw=source==="disk";
      const update=await c.api().pin_result_file(raw?item.path:item.key,enabled,raw?item.access:null);
      c.prefs().pinned=update.pinned;
      c.prefs().pin_order=update.pinOrder;
      data={...data,links:update.links,pinOrder:update.pinOrder};
      updateResultPin(item.path,enabled);
      updateResultPin("file:"+item.path.toLowerCase(),enabled);
      if(root.isConnected)await fetchData();
      c.notify(enabled?"已固定到启动台":"已取消固定");
    });
    linkWrites=write.catch(()=>{});
    return write;
  }
  function resultContents(item,source){
    const raw=source==="disk",kind=raw?item.category:c.kindOf(item);
    const art=item.folder?"folder":c.iconFor(item);
    const info=source==="content"?assetTime(item.seconds):item.sizeText;
    const pinned=resultPinned(item,source);
    return `<div class="tile-image theme-thumb bento-cover" data-cover-kind="${c.safe(kind)}">${coverContent(art)}<img class="gallery-art" alt="" draggable="false"></div>
      <div class="caption disk-result-name"><b class="theme-meta">${c.safe(item.workTitle || item.name)}</b><small><span class="gallery-context" title="${c.safe(item.path)}">${c.safe(galleryContext(item))}</span>${info?`<span class="gallery-size">${c.safe(info)}</span>`:""}</small></div>${pinButton(item,pinned)}`;
  }
  function setupResultCard(card,item,source){
    const raw=source==="disk";
    card.style.setProperty("--i",String((s.items||[]).indexOf(item)%8));
    bindResult(card,item,source);
    const kind=item.folder?"文件夹":c.kindOf(item);
    const label=[item.workTitle||item.name,kind];
    if(item.kind==="应用" && item.category!==kind)label.push(item.category);
    card.setAttribute("aria-label",label.filter(Boolean).join("，"));
    const details=[item.path,source==="content"?assetTime(item.seconds):item.sizeText,item.snippet];
    card.setAttribute("aria-description",details.filter(Boolean).join("，"));
    card.setAttribute("aria-pressed","false");
    const preview=raw?{key:"disk:"+item.path,preview:["图片","视频","音频"].includes(item.category),
      previewRequest:{path:item.path,access:item.access}}:item;
    c.bindImage(card.querySelector(".tile-image"),preview,{natural:true,iconFallback:item.kind==="应用",image:card.querySelector(".gallery-art")});
    const star=card.querySelector("[data-pin]");
    star.onclick=async event=>{
      event.stopPropagation();
      if(star.hasAttribute("aria-busy"))return;
      star.setAttribute("aria-busy","true");
      try{
        await toggleResultPin(item,source);
      }catch(error){c.report(error);}
      finally{star.removeAttribute("aria-busy");}
    };
  }
  function gallery(batch,backwards=false){
    const elements=$("[data-items]"), entries=batch || s.items || [];
    const grouped=extra.typeFirst && !s.view.category && s.view.kind!=="应用" && !isDrivePath(s.filters.text);
    const anchor=backwards?elements.querySelector("[data-item]"):null;
    const anchorTop=anchor?.getBoundingClientRect().top;
    if(backwards && grouped){
      const focused=root.getRootNode().activeElement;
      const focusKey=elements.contains(focused) && focused.closest("[data-item]")?.dataset.item;
      gallery();
      if(anchor){
        const replaced=elements.querySelector(`[data-item="${CSS.escape(anchor.dataset.item)}"]`);
        if(replaced)elements.scrollTop+=replaced.getBoundingClientRect().top-anchorTop;
      }
      if(focusKey){
        const card=elements.querySelector('[data-item="'+CSS.escape(focusKey)+'"]');
        const target=focused.hasAttribute("data-pin")?card?.querySelector("[data-pin]"):card;
        target?.focus({preventScroll:true});
      }
      return;
    }
    if(!batch){
      renderedResult=s.result;
      if(searchMatches.parentElement!==results)results.prepend(searchMatches);
      elements.replaceChildren();
    }
    const cards=document.createElement("template");
    cards.innerHTML=entries.map(i=>`<div class="bento-item ${s.selected?.key===i.key?"on":""}">${resultContents(i,"library")}</div>`).join("");
    let section=elements.querySelector(".bento-type-grid:last-of-type");
    for(const [i,el] of [...cards.content.children].entries()){
      const item=entries[i];
      if(grouped){
        const kind=c.kindOf(item);
        if(section?.dataset.resultType!==kind){
          section=node("section","bento-type-grid");
          section.dataset.resultType=kind;
          section.setAttribute("aria-label",kind);
          section.append(node("h3","bento-result-kind",kind));
          elements.append(section);
          if(kind==="应用")section.after(searchMatches);
        }
        section.append(el);
      }else elements.insertBefore(el,anchor);
      setupResultCard(el,item,"library");
      if(s.selected?.key===item.key)highlight(el);
    }
    if(anchor)elements.scrollTop+=anchor.getBoundingClientRect().top-anchorTop;
    if(!entries.length)elements.innerHTML=s.data?.ready===false?
      `<div class="theme-empty bento-empty">${s.data.appsReady?"没有匹配项 · 目前仅收录本机应用":"正在读取本机应用…"}<button type="button" data-action="settings">设置</button></div>`:
      `<div class="theme-empty bento-empty">文件库没有匹配项
      ${s.filters.text.length>=2 && s.data?.everythingConnected?'<button type="button" data-scope="disk">去全盘搜索</button>':""}</div>`;
    $("[data-browser] [data-progress]").dataset.idle=(s.filters.text?"文件库 · ":"")+fmt(s.result?.count)+" 项";
    markPrimary();
  }
  function resultActions(item,source){
    const raw=source==="disk",asset=source==="content";
    const locate=raw || item.locatable;
    const file=raw?!item.folder:item.kind==="文件" && locate;
    const pinned=resultPinned(item,source);
    const actions=[];
    if(!raw || item.openable)actions.push(["open","打开","external",()=>{
      if(raw && activeLocation && item.folder)return view("全盘",null,true,{...item,trail:$("[data-location-label]").textContent});
      return raw?actOnDisk(item,"open"):c.act("open_item",item);
    }]);
    if(locate)actions.push(["locate","在资源管理器中定位","folder",()=>raw?actOnDisk(item,"locate"):c.act("locate",item)]);
    if(item.path)actions.push(["copy","复制路径","copy",()=>raw?actOnDisk(item,"copy"):c.act("copy_path",item)]);
    actions.push(["pin",pinned?"取消固定":"固定到启动台","apps",()=>toggleResultPin(item,source)]);
    if(file){
      actions.push(["project","归入项目","folder",()=>attachFile(item,raw)],
        ["details","查看占用与用途","drive",()=>window.openStorageCleanup(c,item)]);
    }
    if(item.kind==="应用")actions.push(["category","调整应用分类","apps",()=>editCategory(item)]);
    if(asset)actions.push(["preview","看画面","image",()=>showAssetFrame(item)]);
    return actions;
  }
  function runResult(action,card,opener=card){
    if(!action)return;
    const dialog=["project","details","preview","category"].includes(action[0]);
    const origin=(dialog && opener?.isConnected)?opener:card?.isConnected?card:searchField;
    origin?.focus({preventScroll:true});
    const activeDialog=action[0]==="category"?id("category-dialog"):id("shared-dialog");
    try{
      const result=action[3]();
      if(dialog && activeDialog.open)activeDialog.addEventListener("close",()=>{
        if(document.activeElement===document.body && origin?.getClientRects().length && !document.querySelector("dialog[open]"))origin.focus({preventScroll:true});
      },{once:true});
      Promise.resolve(result).catch(c.report);
    }catch(error){c.report(error);}
  }
  function bindResult(card,item,source,singleClick=item.kind==="应用"){
    resultCards.set(card,{item,source});
    c.bindEntry(card,item,{
      singleClick,selectOnFocus:true,
      select:()=>{
        if(source==="recent" && searchScope==="recent" && recentFeed){
          if(recentFeed.selected!==card || dismissed){recentFeed.selected=card;dismissed=false;selection();}
        }else if(card.closest("[data-disk-items]") && diskQuery){
          diskQuery.selected=card;dismissed=false;selection();
        }else if(s.selected!==item || highlightedResult!==card || dismissed)c.select(item);
      },
      open:()=>runResult(resultActions(item,source)[0],card),
      menuOptions:()=>resultActions(item,source).map(action=>[action[1],action[2],()=>runResult(action,card)])
    });
  }
  function activeResult(){
    if(searchScope==="recent"){
      const card=recentFeed?.selected;
      return card?.isConnected?{...resultCards.get(card),card}:null;
    }
    if(scoped()){
      const card=diskQuery?.selected;
      return card?.isConnected && resultCards.has(card)?{...resultCards.get(card),card}:null;
    }
    if(!s.selected)return null;
    const container=home?"[data-recent-list]":"[data-items]";
    const card=$(container+' [data-item="'+CSS.escape(s.selected.key)+'"]');
    return {item:s.selected,source:"library",card};
  }
  function selection(){
    const selected=activeResult();enhance.sync(selected);
    const box=$("[data-selection]");
    box.hidden=projectsOpen || home || !selected || dismissed;
    if(!box.hidden){
      const {item,source,card}=selected;
      const label=node("strong","theme-meta",item.name);label.title=item.path;
      box.replaceChildren(label);
      for(const action of resultActions(item,source)){
        if(!["open","locate","copy","project","preview"].includes(action[0]))continue;
        const button=node("button",null,action[0]==="locate"?"定位":action[1]);
        button.type="button";button.dataset.resultAction=action[0];
        if(action[0]==="project")button.dataset.projectAdd="";
        button.setAttribute("aria-label",action[1]+" "+item.name);
        button.onclick=e=>{e.stopPropagation();runResult(action,card,button);};
        box.append(button);
      }
      const more=node("button",null,"更多");more.type="button";more.dataset.resultAction="more";more.setAttribute("aria-haspopup","menu");
      more.onclick=e=>{e.stopPropagation();const r=more.getBoundingClientRect();
        enhance.menu({item,source,card},r.x,r.y,more);};
      const close=node("button",null,"×");close.type="button";close.dataset.dismiss="";close.setAttribute("aria-label","收起");
      box.append(more,close);
    }
    highlight(selected?.card);
  }
  function highlight(card){
    if(highlightedResult && highlightedResult!==card){
      highlightedResult.classList.remove("on");highlightedResult.setAttribute("aria-pressed","false");
    }
    highlightedResult=card;
    if(highlightedResult){highlightedResult.classList.add("on");highlightedResult.setAttribute("aria-pressed","true");}
  }
  function attachFile(item,raw=false){
    return window.projectView.attachFile(root,c,item,raw,()=>{
      updateProjectCount();
      if(!scoped())showMatches(s.filters.text);
    });
  }
  async function actOnDisk(item,action){
    await c.api().disk_file_action(action,item.path,item.access);
    if(action==="copy")c.notify("已复制路径");
    if(action==="open"&&window.themeHost.summoned){
      window.themeHost.summoned=false;
      await c.api().window_action("minimize");
    }
  }

  function resetDisk(value,delay=150){
    clearTimeout(diskTimer);
    const text=value.trim();
    const query=diskQuery={text,next:0,busy:false,failed:false,paths:new Set()};
    selection();
    $("[data-disk-items]").replaceChildren();
    $("[data-disk-items]").scrollTop=0;
    const cue=searchScope==="content"?"输入画面里的文字 · 至少两个字符":"输入至少两个字符 · 搜索文件名或路径";
    $("[data-disk-status]").textContent=text.length<2?cue:"正在搜索…";
    if(activeLocation){
      $("[data-disk-status]").textContent="正在读取目录…";
      diskTimer=setTimeout(()=>loadDisk(query),delay);
      return;
    }
    if(!text){showSearchStart(query);return;}
    if(text.length<2){
      showSearchNotice("再输入一个字符", searchScope==="content"?"搜索截图或录屏中出现的文字。":"搜索文件名或路径。",query);
      return;
    }
    showSearchNotice("正在搜索…","",query);
    diskTimer=setTimeout(()=>loadDisk(query),delay);
  }
  function enterScopeQuery(value){
    const input=searchField;
    input.value=value;
    input.focus();
    resetDisk(value,0);
  }
  function showSearchNotice(title,note,query,action,callback){
    if(query!==diskQuery)return;
    const box=$("[data-disk-items]");
    box.querySelector(".scope-notice")?.remove();
    const panel=node("section","scope-notice");
    panel.setAttribute("role","status");
    panel.append(node("strong",null,title));
    if(note)panel.append(node("p",null,note));
    if(action){
      const button=node("button","btn",action);
      button.type="button";button.onclick=callback;panel.append(button);
    }
    box.append(panel);
  }
  async function showSearchStart(query){
    const content=searchScope==="content", box=$("[data-disk-items]");
    const hero=node("section","scope-start"+(content?" ocr":""));
    hero.innerHTML='<span class="scope-emblem" aria-hidden="true">'+c.icon(content?"image":"drive")+'</span><div><h2></h2><p></p></div>';
    hero.querySelector("h2").textContent=content?"搜索画面中的文字":"全盘搜索";
    hero.querySelector("p").textContent=content?"输入截图或录屏里记得的两个字，即可找到对应画面。":"输入至少两个字符，按文件名或完整路径查找。也可以从一个磁盘开始。";
    box.append(hero);
    if(!content){
      const drives=node("div","scope-drives");
      drives.setAttribute("role","group");
      drives.setAttribute("aria-label","可用磁盘");
      for(const place of knownLocations.filter(p=>p.id==="drive")){
        const button=node("button",null,place.name);
        button.type="button";button.dataset.locationPath=place.path;
        button.onclick=()=>view("全盘",null,true,place);drives.append(button);
      }
      hero.append(drives);
      c.api().storage_volumes().then(volumes=>{
        if(query!==diskQuery||!drives.isConnected)return;
        for(const b of drives.children){
          const v=volumes.find(d=>foldPath(b.dataset.locationPath).startsWith(d.drive.toLowerCase()));
          if(!v)continue;
          const used=v.total-v.free,pct=v.total?100*used/v.total:0;
          b.append(node("small",null,"已用 "+c.sizeText(used)+" · 可用 "+c.sizeText(v.free)));
          const bar=node("i","volume-fill");bar.style.setProperty("--used",pct+"%");b.append(bar);
        }
      }).catch(c.report);
    }
    const heading=node("h3","scope-heading",content?"已识别的画面":"最近修改的文件");
    box.append(heading);
    try{
      const result=content?await c.api().asset_search("",0,6,true):
        await c.api().page({kind:"文件",order:"最近修改"},0);
      if(query!==diskQuery||!root.isConnected)return;
      const items=result.items.slice(0,6);
      if(!items.length){
        heading.remove();
        showSearchNotice(content?"还没有可搜索的画面":"文件库还没有最近文件",
          content?"使用「识别素材」检查本机截图和视频。":"可以直接搜索磁盘中的文件。",query);
      }
      for(const item of items){
        box.append(diskCard(item,content?"content":"library"));
      }
    }catch(error){
      if(query!==diskQuery)return;
      heading.remove();
      showSearchNotice("暂时无法读取最近素材",error.message||String(error),query,"重试",()=>resetDisk(""));
    }
  }
  function diskCard(item,source=searchScope){
    const card=node("article","bento-item disk-result");
    card.innerHTML=resultContents(item,source);
    if(source==="content"){
      const snippet=document.createElement("p");
      snippet.className="asset-caption";
      snippet.textContent=item.snippet;
      snippet.title=item.snippet;
      card.append(snippet);
      for(const project of item.projects || (item.project?[item.project]:[])){
        const link=document.createElement("button");
        link.type="button";
        link.className="asset-project";
        link.textContent=(project.tentative?"画面线索":project.kind)+" · "+project.title;
        link.title=project.anchor;
        link.onclick=()=>view("项目",project);
        card.append(link);
      }
    }
    setupResultCard(card,item,source);
    return card;
  }
  function assetTime(seconds){
    if(seconds<0)return "图片";
    const tenths=Math.round(seconds*10);
    const whole=Math.floor(tenths/10);
    const fraction=tenths%10;
    return Math.floor(whole/60)+":"+String(whole%60).padStart(2,"0")+(fraction?"."+fraction:"")+" 画面";
  }
  async function showAssetFrame(item){
    const ticket=assetPreview={};
    const heading=item.name+" · "+assetTime(item.seconds);
    const note=`<p class="shared-path">${c.safe(item.snippet)}</p>`;
    c.dialog(heading,note+"<p>正在生成画面预览…</p>");
    const image=await c.api().asset_preview(item.key,item.seconds);
    if(assetPreview!==ticket||!id("shared-dialog").open||id("shared-heading").textContent!==heading)return;
    c.dialog(heading,note+(image?`<img src="${c.safe(image)}" alt="匹配到文字的画面">`:"<p>暂时无法预览原画面。</p>"));
  }
  async function pollAssets(){
    clearTimeout(assetTimer);
    if(searchScope!=="content"||!root.isConnected)return;
    try{
      const state=await c.api().asset_status();
      if(searchScope!=="content"||!root.isConnected)return;
      const running=state.state==="running";
      $("[data-asset-scan]").disabled=running;
      $("[data-asset-scan]").textContent=running?"正在识别":state.exhausted?"重新检查":"识别素材";
      $("[data-asset-status]").textContent=state.state==="error"?state.message:
        running?"识别中"+(state.total?" "+fmt(state.done)+" / "+fmt(state.total):""):
        state.exhausted?"当前素材已检查":"已检查 "+fmt(state.scanned)+" 个素材";
      if(assetRevision===undefined)assetRevision=state.revision;
      if(!running&&assetRevision!==state.revision){
        assetRevision=state.revision;
        if(diskQuery)resetDisk(diskQuery.text,0);
      }
      if(running||state.state==="idle")assetTimer=setTimeout(pollAssets,900);
    }catch(error){c.report(error);}
  }
  $("[data-asset-scan]").onclick=async()=>{
    try{await c.api().scan_assets();await pollAssets();}
    catch(error){c.report(error);}
  };
  async function loadDisk(query){
    if(!query||query!==diskQuery||!scoped()||projectsOpen||query.busy||
       query.next===null||!activeLocation && query.text.length<2)return;
    query.busy=true;
    query.failed=false;
    try{
      const search=searchScope==="content"?"asset_search":"disk_search";
      const result=activeLocation?await c.api().disk_search(query.text,query.next,60,false,activeLocation.path,activeLocation.access):await c.api()[search](query.text,query.next);
      if(query!==diskQuery||!root.isConnected||!scoped()||projectsOpen)return;
      const box=$("[data-disk-items]");
      box.querySelector(".scope-notice")?.remove();
      for(const item of result.items){
        const path=item.path.toLowerCase();
        if(query.paths.has(path))continue;
        query.paths.add(path);
        box.append(diskCard(item));
      }
      query.next=result.nextOffset;
      if(!query.selected && query.paths.size){
        query.selected=box.querySelector(".disk-result");
        dismissed=true;selection();
      }
      if(!query.paths.size&&query.next===null){
        if(activeLocation&&!query.text)showSearchNotice("此目录没有已索引的子项","可在资源管理器中查看当前位置。",query);
        else showSearchNotice(searchScope==="content"?"没有找到含这段文字的画面":"没有找到匹配的文件或文件夹",
          "可以缩短关键词后再试。",query,"清空搜索",()=>enterScopeQuery(""));
      }
      const engine=searchScope==="content"?"本地画面文字":s.data?.indexMode==="native" && (activeLocation || !s.data.everythingConnected)?"本地文件索引":"Everything";
      $("[data-disk-status]").textContent=fmt(query.paths.size)+" 项 · "+engine+(query.next!==null?" · 下滚继续":"");
      requestAnimationFrame(checkDiskEnd);
      if(query.openWhenReady){
        query.openWhenReady=false;
        if(root.getRootNode().activeElement===searchField && !document.querySelector("dialog[open]"))openScopedResult();
      }
    }catch(error){
      if(query===diskQuery&&scoped()){
        query.failed=true;
        showSearchNotice("搜索暂时不可用",error.message||String(error),query,"重试",()=>loadDisk(query));
        $("[data-disk-status]").textContent=(error.message||String(error))+" 按回车重试。";
      }
    }finally{query.busy=false;}
  }
  function checkDiskEnd(){
    const box=$("[data-disk-items]");
    const query=diskQuery;
    if(box.clientHeight&&query?.next>0&&!query.failed&&box.scrollHeight-box.scrollTop-box.clientHeight<160){
      loadDisk(query);
    }
  }
  $("[data-disk-items]").addEventListener("scroll",checkDiskEnd,{passive:true});
  function clearMatches(){
    projectSearchGeneration++;
    diskPeek=null;
    $("[data-project-matches]").hidden=true;
    $("[data-disk-peek]").hidden=true;
  }
  function currentScrollBox(){
    if(searchScope==="cleanup")return cleanupPanel?.querySelector(".clean-stage") || $("[data-clean-page]");
    return projectsOpen?$("[data-projects]"):home?$("[data-home]"):scoped()?$("[data-disk-items]"):$("[data-items]");
  }
  function saveLocation(reason,memberKey){
    const box=currentScrollBox();
    const bounds=box.getBoundingClientRect();
    const browsing=!home && !scoped() && !projectsOpen;
    const recent=searchScope==="recent";
    const cards=browsing?box.querySelectorAll("[data-item]"):recent?box.querySelectorAll(".changed-day > h3, .changed-file"):[];
    // Both lists are in row order. Remember what was visible even if an earlier date grows.
    function boundary(edge,value){
      let lo=0,hi=cards.length;
      while(lo<hi){
        const mid=Math.floor((lo+hi)/2);
        if(cards[mid].getBoundingClientRect()[edge]<=value)lo=mid+1;
        else hi=mid;
      }
      return lo;
    }
    const start=boundary("bottom",bounds.top),anchor=cards[start];
    const pageAt=index=>(window.themeHost.streamFirst||0)+Math.floor(Math.max(0,index)/(s.result?.pageSize||60));
    const page=pageAt(browsing?start:0),throughPage=browsing?pageAt(Math.max(start,boundary("top",bounds.bottom)-1)):page;
    const selected=browsing && s.selected;
    const selectedIndex=selected?s.items.findIndex(item=>item.key===selected.key):-1;
    const focus=cleanupPanel?.contains(document.activeElement)?document.activeElement:root.getRootNode().activeElement;
    const scopePage=scoped() && diskQuery && !diskQuery.busy && (diskQuery.next!==0 || diskQuery.selected)
      ? {nodes:[...box.childNodes],query:diskQuery,dismissed,status:$("[data-disk-status]").textContent}:null;
    history.push({reason,home,organizerHome,scope:searchScope,location:activeLocation,recent:recentFeed,project:projectsOpen?window.projectView.location(memberKey):null,
      view:{...s.view},filters:{...s.filters},extra:{...extra},page,throughPage,scroll:box.scrollTop,
      selectedKey:selected?.key,selectedPage:selectedIndex<0?offscreenPages.get(selected):pageAt(selectedIndex),dismissed,
      anchor:browsing?anchor?.dataset.item:null,recentAnchor:recent?anchor:null,offset:anchor?anchor.getBoundingClientRect().top-bounds.top:0,
      focus,focusDay:focus?.dataset.day,focusProject:focus?.dataset.resume,focusMatch:focus?.dataset.projectMatch,
      focusSystem:focus?.dataset.systemPage,focusLocation:focus?.dataset.locationPath,
      focusLaunch:focus?.closest("[data-launch-entry]")?.dataset.launchEntry,focusPin:focus?.closest("[data-pin-key]")?.dataset.pinKey,
      focusKey:focus?.closest("[data-item]")?.dataset.item,text:scoped()?diskQuery?.text||"":s.filters.text,scopePage});
    if(history.length>32)history.shift();
  }
  async function goBack(keepEditing=false){
    if(searchScope==="cleanup" && cleanupController?.back())return;
    if(projectsOpen && window.projectView.backFromDetail())return;
    const to=history.pop();
    if(!to){view("首页");searchField.focus();return;}
    const revision=++navigationRevision;
    recentFeed?.observer?.disconnect();recentFeed=null;
    clearTimeout(diskTimer);clearTimeout(assetTimer);clearMatches();launchRequest=null;diskQuery=null;
    if(projectsOpen)window.projectView.detach($("[data-projects]"));
    projectsOpen=Boolean(to.project);home=to.home;organizerHome=to.organizerHome;searchScope=to.scope;activeLocation=to.location;homeLayout=null;
    searchField.value=to.text;
    const current=JSON.stringify({...to.filters,kind:to.view.kind,category:to.view.category,...to.extra});
    if(s.querySignature!==current || JSON.stringify(c.currentFilter())!==current ||
        (to.anchor && !s.items.some(item=>item.key===to.anchor))){
      await c.restoreBrowse(to.view,to.filters,to.extra,to.page,to.throughPage);
      if(revision!==navigationRevision || !root.isConnected)return;
    }
    top();
    let memberFocus;
    if(projectsOpen){
      memberFocus=await window.projectView.attach($("[data-projects]"),to.project.project,bindProjectPin,to.project);
      if(revision!==navigationRevision || !root.isConnected)return;
    }
    else if(searchScope==="system")systemEntries();
    else if(searchScope==="pins")showPinned();
    else if(searchScope==="recent"){dismissed=to.dismissed;showChanges(to.recent?.day,to.recent);}
    else if(searchScope==="cleanup")showCleanup();
    else if(scoped()){
      if(to.scopePage){
        diskQuery=to.scopePage.query;
        $("[data-disk-items]").replaceChildren(...to.scopePage.nodes);
        $("[data-disk-status]").textContent=to.scopePage.status;
        dismissed=to.scopePage.dismissed;selection();
      }else resetDisk(to.text,0);
      if(searchScope==="content")pollAssets();
    }else if(home){
      if(s.selected)c.select(null);
      draw();
    }
    else {
      if(renderedResult!==s.result)gallery();
      let selected=to.selectedKey && s.items.find(item=>item.key===to.selectedKey);
      if(!selected && to.selectedPage!=null){
        const result=await c.api().page(c.currentFilter(),to.selectedPage);
        if(revision!==navigationRevision || !root.isConnected)return;
        selected=result.items.find(item=>item.key===to.selectedKey);
        if(selected)offscreenPages.set(selected,to.selectedPage);
      }
      if(s.selected!==selected)c.select(selected || null);
      dismissed=to.dismissed;
      selection();
      const matches=showMatches(to.text);
      if(to.focusMatch){
        await matches;
        if(revision!==navigationRevision || !root.isConnected)return;
      }
    }
    const box=currentScrollBox();
    const findItem=key=>key && box.querySelector('[data-item="'+CSS.escape(key)+'"]');
    const anchor=to.recentAnchor && box.contains(to.recentAnchor)?to.recentAnchor:findItem(to.anchor);
    if(anchor)box.scrollTop+=anchor.getBoundingClientRect().top-box.getBoundingClientRect().top-to.offset;
    else box.scrollTop=to.scroll;
    const focus=to.focus?.isConnected && to.focus.getClientRects().length?to.focus:
      findItem(to.focusKey) || (to.focusDay && box.querySelector('[data-day="'+CSS.escape(to.focusDay)+'"]')) ||
      (to.focusProject && box.querySelector('[data-resume="'+CSS.escape(to.focusProject)+'"]')) ||
      (to.focusSystem && box.querySelector('[data-system-page="'+CSS.escape(to.focusSystem)+'"]')) ||
      (to.focusLocation && box.querySelector('[data-location-path="'+CSS.escape(to.focusLocation)+'"]')) ||
      (to.focusMatch && $('[data-project-match="'+CSS.escape(to.focusMatch)+'"]')) ||
      (to.focusLaunch && box.querySelector('[data-launch-entry="'+CSS.escape(to.focusLaunch)+'"] .launch-tile-target')) ||
      (to.focusPin && box.querySelector('[data-pin-key="'+CSS.escape(to.focusPin)+'"] [data-pin-focus]'));
    let recentFocus;
    if(searchScope==="recent" && to.reason==="query" && !keepEditing && !dismissed){
      const row=recentFeed?.selected, rect=row?.getBoundingClientRect(), bounds=box.getBoundingClientRect();
      if(rect && rect.bottom>bounds.top && rect.top<bounds.bottom)recentFocus=row;
    }
    (memberFocus || recentFocus || focus || searchField).focus({preventScroll:true});
    to.restoreOverlay?.();
  }
  let timelineVersion=0;
  async function cleanTimeline(){
    const ticket=++timelineVersion,host=$("[data-clean-timeline]");
    const current=()=>root.isConnected&&ticket===timelineVersion&&searchScope==="cleanup";
    host.textContent="正在读取最近修改…";
    try{
      const {days}=await c.api().chronology({kind:"文件"});
      if(!current())return;
      const sections=await Promise.all(days.slice(0,3).map(async day=>{
        const section=node("section");
        section.append(node("h4",null,day.day+" · "+fmt(day.count)+" 项"));
        for(const item of await c.api().daily_entries({kind:"文件"},day.day,0,4))section.append(changedFile(item,false));
        return section;
      }));
      if(current())host.replaceChildren(...(sections.length?sections:[node("small",null,"暂无最近修改的文件")]));
    }catch(error){if(current())host.textContent="未能读取文件时间线："+(error.message||error);}
  }
  function showCleanup(){
    cleanTimeline();
    if(!cleanupPanel){
      cleanupPanel=document.createElement("section");
      cleanupPanel.slot="bento-cleanup";
      cleanupPanel.setAttribute("data-cleanup-panel","");
    }
    root.getRootNode().host.append(cleanupPanel);
    if(cleanupController)cleanupController.resume();
    else cleanupController=window.openStorageCleanup(c,null,null,cleanupPanel);
  }
  for(const button of root.querySelectorAll("[data-history-back]"))button.onclick=()=>goBack().catch(c.report);
  $("[data-projects]").addEventListener("project-back",()=>goBack().catch(c.report));
  $("[data-projects]").addEventListener("project-list",()=>saveLocation("page"));
  $("[data-projects]").addEventListener("project-folder",event=>{
    const {folder,memberKey,title}=event.detail;
    view("全盘",null,true,{...folder,trail:"项目 › "+title},memberKey);
  });
  function view(name,project,record=true,location=null,memberKey){
    if(organizer.busy()){c.notify("正在保存虚拟分组，请稍候。");return;}
    if(cleanupController?.busy()){c.notify("正在处理所选文件，完成后可离开清理页。");return;}
    const nativeDisk=name==="全盘" && !location?.member && s.data?.indexMode==="native" && !s.data.everythingConnected;
    if(name==="整理" || name==="首页"){
      organizerHome=name==="整理";
      window.themeHost.bentoHomeMode=organizerHome?"organizer":"overview";
      name="首页";
    }
    ++navigationRevision;
    if(record){
      if(name==="首页")history.length=0;
      else if(!(name==="项目" && projectsOpen))saveLocation("page",memberKey);
    }
    enhance.closeSurfaces();
    delete extra.fileType;
    delete extra.folder;
    if(nativeDisk){
      name="文件";
      if(location?.path){extra.folder=location.path;knownFolders.add(location.path);}
    }
    activeLocation=location;
    recentFeed?.observer?.disconnect();recentFeed=null;
    homeLayout=null;
    launchRequest=null;
    clearMatches();
    const surface=$("[data-projects]");
    if(name==="项目"){
      if(projectsOpen){window.projectView.focus();return;}
      clearTimeout(diskTimer);
      diskQuery=null;
      clearTimeout(assetTimer);
      searchScope="library";
      projectsOpen=true;
      top();
      window.projectView.attach(surface,project,bindProjectPin);
      window.themeHost.animatePage();
      return;
    }
    if(projectsOpen){
      window.projectView.detach(surface);
      projectsOpen=false;
      updateProjectCount();
    }
    clearTimeout(diskTimer);
    const previous=searchField.value;
    diskQuery=null;
    clearTimeout(assetTimer);
    searchScope=({"全盘":"disk","内容":"content","系统入口":"system","管理固定项":"pins","最近修改":"recent","空间清理":"cleanup"})[name] || "library";
    home=name==="首页";
    if(scoped()){
      if(searchMatches.parentElement!==results)results.prepend(searchMatches);
      c.select(null);
      top();
      const input=searchField;
      input.value=location?"":previous||s.filters.text;
      input.focus();
      if(searchScope==="system"){input.value="";systemEntries();return;}
      if(searchScope==="pins"){input.value="";showPinned();return;}
      if(searchScope==="recent"){input.value="";showChanges(project);return;}
      if(searchScope==="cleanup"){input.value="";showCleanup();$("[data-clean-page] [data-history-back]").focus();return;}
      resetDisk(input.value,0);
      if(location?.member){
        const file=location.member,card=diskCard(file);
        diskQuery.paths.add(file.path.toLowerCase());
        $("[data-disk-items]").append(card);
        focusResult(card);
      }
      if(searchScope==="content")pollAssets();
      return;
    }
    searchField.value=s.filters.text;
    Object.assign(extra,{dateFrom:"",dateUntil:"",range:""});
    s.filters.extension="";
    if(name==="桌面")extra.desktopOnly=true;
    else delete extra.desktopOnly;
    if(home){
      extra.typeFirst=false;
      extra.launcherRank=true;
      Object.assign(extra,{folder:"",dateFrom:"",dateUntil:"",range:""});s.filters.text="";s.filters.extension="";
      searchField.value="";
      c.search("",0);c.choose();draw();
    }else if(name==="桌面")c.choose("应用","","桌面快捷方式");
    else if(name==="应用") c.choose("应用");
    else if(name==="文件"){searchField.value="";s.filters.text="";c.choose("文件");}
    else if(types.includes(name))c.choose("文件",name);
    else c.choose();
    c.select(null);
    top();
  }
  function quickDisk(query){
    if(diskPeek?.query===query&&diskPeek.signature===s.querySignature)return diskPeek.results;
    const ticket={query,signature:s.querySignature};
    diskPeek=ticket;
    ticket.results=c.api().disk_search(query,0,8,isDrivePath(query)).catch(error=>{
      if(diskPeek===ticket)diskPeek=null;
      if(isDrivePath(query))throw error;
      return {items:[],nextOffset:null};
    });
    return ticket.results;
  }
  async function showDiskPeek(query,active){
    if(s.data?.indexMode==="native" || query.length<2||s.items.length>=5&&!foldPath(query).includes("/"))return;
    await new Promise(resolve=>setTimeout(resolve,150));
    if(!active())return;
    let items,exact=false;
    try{
      ({items}=await quickDisk(query));
      exact=isDrivePath(query) && items.length>0;
      if(!items.length && isDrivePath(query) && active()){
        ({items}=await c.api().disk_search(query,0,8));
      }
    }catch{return;}
    if(!active())return;
    const known=new Set((s.items||[]).map(item=>foldPath(item.path)));
    const matches=items.filter(item=>!known.has(foldPath(item.path))).slice(0,4);
    $("[data-disk-peek-items]").replaceChildren(...matches.map(item=>{
      const action=item.openable?"open":"locate";
      const label=item.openable?"打开":"定位";
      const button=node("button","bento-disk-peek-item");
      button.type="button";
      button.toggleAttribute("data-exact",exact);
      button.title=label+" "+item.path;
      button.setAttribute("aria-label",label+" "+item.name);
      const info=node("span","bento-disk-peek-name");
      const parent=item.path.slice(0,item.path.lastIndexOf("\\")+1);
      info.append(node("strong",null,item.name),node("small",null,parent));
      button.append(glyph(item.folder?"folder":c.iconFor(item)),info);
      button.onclick=async()=>{
        button.disabled=true;
        try{await actOnDisk(item,action);}
        catch(error){c.report(error);}
        finally{button.disabled=false;}
      };
      return button;
    }));
    $("[data-disk-peek]").hidden=!matches.length;
    markPrimary();
  }
  async function showMatches(query) {
    const generation=++projectSearchGeneration;
    const panel=$("[data-project-matches]");
    panel.hidden=$("[data-disk-peek]").hidden=true;
    if(!query || s.view.kind || projectsOpen || scoped()){markPrimary();return;}
    panel.replaceChildren();
    if(s.data?.indexMode!=="native" && isDrivePath(query) && !s.items.some(i=>foldPath(i.path)===foldPath(query))){
      const pathButton=node("button",null,"打开或定位此路径");
      pathButton.type="button";pathButton.dataset.pathAction="";
      pathButton.onclick=async()=>{
        pathButton.disabled=true;
        try{
          const result=await quickDisk(query);
          if(generation!==projectSearchGeneration || s.filters.text!==query)return;
          const match=result.items.find(i=>foldPath(i.path)===foldPath(query));
          if(match)await actOnDisk(match,match.openable?"open":"locate");
          else view("全盘");
        }catch(error){c.report(error);}finally{pathButton.disabled=false;}
      };
      panel.append(pathButton);
    }
    for(const {page,exact} of c.systemMatches(query)){
      const button=node("button",null,page.group+" · "+page.name);
      button.type="button";
      button.toggleAttribute("data-system-exact",exact);
      button.onclick=()=>c.openSystemPage(page);
      panel.append(button);
    }
    panel.hidden=!panel.childElementCount;
    markPrimary();
    if(s.data?.ready===false)return;
    const active=()=>root.isConnected && generation===projectSearchGeneration && s.filters.text===query &&
      s.querySignature===JSON.stringify(c.currentFilter());
    showDiskPeek(query,active).catch(c.report);
    try {
      const [matches,content]=await Promise.all([
        c.api().search_projects(query),
        c.api().asset_search(query,0,1).catch(()=>({items:[]})),
      ]);
      if(!active())return;
      panel.hidden=!panel.childElementCount&&!matches.length&&!content.items.length;
      for(const project of matches){
        const button=document.createElement("button");
        button.type="button";
        button.dataset.projectMatch=project.id;
        button.textContent=project.kind+" · "+project.title;
        if(project.locationLabel)button.textContent+=" · "+project.locationLabel;
        if(project.matchedFile)button.textContent+=" · "+[project.matchedFile.title,project.matchedFile.name].filter(Boolean).join(" · ");
        if(project.matchedFile?.visualClue)button.textContent+=project.matchedFile.videoClue?" · 视频待核对":" · 画面待核对";
        button.onclick=()=>view("项目",project);
        button.title=project.matchedFile?.key || project.anchor;
        panel.append(button);
      }
      if(content.items.length){
        const button=document.createElement("button");
        button.type="button";
        button.textContent="画面文字 · "+content.items[0].name+(content.nextOffset!==null?" 等":"");
        button.onclick=()=>view("内容");
        panel.append(button);
      }
      markPrimary();
    }catch(error){if(active())c.report(error);}
  }
  function primaryResult(){
    if(home || scoped() || projectsOpen || !s.filters.text)return null;
    const grid=$("[data-items]");
    const cardFor=key=>key && grid.querySelector(`[data-item="${CSS.escape(key)}"]`);
    const first=grid.querySelector("[data-item]");
    const selected=cardFor(s.selected?.key);
    const suggestions=$("[data-project-matches]");
    const exactSystem=!suggestions.hidden && suggestions.querySelector("[data-system-exact]");
    const exactPath=isDrivePath(s.filters.text) && s.items.find(i=>foldPath(i.path)===foldPath(s.filters.text.trim()));
    const pathAction=!suggestions.hidden && suggestions.querySelector("[data-path-action]");
    const focused=root.getRootNode().activeElement;
    const focusedResult=focused?.matches("[data-item], [data-project-matches] button, .bento-disk-peek-item, .bento-empty [data-scope]") && focused.getClientRects().length && focused;
    const next=focusedResult || selected || cardFor(exactPath?.key) || pathAction ||
      (s.items[0]?.kind==="应用" ? first : exactSystem) || first ||
      (!suggestions.hidden && suggestions.querySelector("button")) ||
      $("[data-disk-peek]:not([hidden]) .bento-disk-peek-item") || grid.querySelector(".bento-empty [data-scope]");
    return next || null;
  }
  function markPrimary(){
    const old=root.querySelector("[data-search-primary]"), current=primaryResult();
    if(old!==current){
      if(old){old.removeAttribute("data-search-primary");old.removeAttribute("aria-current");}
      if(current){current.setAttribute("data-search-primary","");current.setAttribute("aria-current","true");}
    }
    return current;
  }
  root.addEventListener("focusin",markPrimary);
  async function openSearch(input){
    const text=input.value.trim();
    if(!text || launchRequest?.text===text)return;
    const ticket=launchRequest={text};
    try{
      if(s.querySignature!==JSON.stringify(c.currentFilter()) || s.filters.text!==text)await c.search(text,0);
      if(launchRequest!==ticket || input.value.trim()!==text || s.querySignature!==JSON.stringify(c.currentFilter()))return;
      const result=markPrimary();
      if(result?.dataset.item){
        const item=s.items.find(i=>i.key===result.dataset.item);
        if(item)await c.act("open_item",item);
      }else result?.click();
    }finally{if(launchRequest===ticket)launchRequest=null;}
  }
  {
    const input=searchField;
    input.value=s.filters.text;
    function changed(){
      if(cleanupController?.busy()){input.value="";return;}
      ++navigationRevision;
      const value=input.value;
      if(!value.trim() && history.at(-1)?.reason==="query"){
        goBack(true).catch(c.report);
        return;
      }
      if(value.trim() && (!scoped()? !s.filters.text:!diskQuery?.text) && history.at(-1)?.reason!=="query")saveLocation("query");
      if(projectsOpen || ["system","pins","recent","cleanup"].includes(searchScope)){
        view("全部内容",null,false);
        extra.typeFirst=extra.launcherRank=true;
        input.value=value;
      }
      if(scoped()){
        if(diskQuery?.text!==value.trim())resetDisk(value);
        return;
      }
      if(home && value){
        extra.typeFirst=true;
        extra.launcherRank=true;
        home=false;top();
      }
      if(!value.trim()){extra.launcherRank=false;extra.typeFirst=false;}
      launchRequest=null;
      clearMatches();
      if(s.selected && value.trim()!==s.filters.text)c.select(null);
      c.search(value,75);
    }
    input.addEventListener("input",event=>{if(!event.isComposing)changed();});
    input.addEventListener("compositionend",changed);
  }
  $("[data-manage-pins]").onclick=()=>view("管理固定项");
  root.addEventListener("click",event=>{
    if(cleanupPanel?.contains(event.target))return;
    const hit=event.target.closest("[data-tab],[data-view],[data-suggest],[data-recent],[data-launch-all],[data-timeline],[data-dismiss],[data-scope],[data-project-add]");
    if(!hit)return;
    if(hit.hasAttribute("data-project-add")&&s.selected){attachFile(s.selected);return;}
    if(hit.dataset.scope){
      const input=searchField;
      if(hit.dataset.scope!=="library"){
        if(searchScope!==hit.dataset.scope || activeLocation)view(hit.dataset.scope==="disk"?"全盘":"内容");
      }else if(scoped()){
        const text=input.value;
        view("全部内容");
        input.value=text;
        input.focus();
        c.search(text,0);
      }
      return;
    }
    if(hit.hasAttribute("data-dismiss")){dismissed=true;selection();return;}
    if(hit.hasAttribute("data-timeline")||hit.hasAttribute("data-recent")){
      view("最近修改");
      return;
    }
    if(hit.hasAttribute("data-launch-all")){view("应用");return;}
    if(hit.dataset.tab||hit.dataset.view){view(hit.dataset.tab||hit.dataset.view);return;}
    const suggestion=hit.dataset.suggest;
    if(suggestion==="disk"||suggestion==="content"){view(suggestion==="disk"?"全盘":"内容");return;}
    if(suggestion==="week"){view("图片");c.range("week");}
    else if(suggestion==="documents"){view("文档");c.range("week");}
    else if(suggestion==="png"){view("图片");s.filters.extension="png";c.request();}
    else if(suggestion==="video"){
      extra.typeFirst=false;extra.launcherRank=false;s.filters.order="最近修改";view("视频");
    }else view("应用");
  });
  $("[data-category]").onchange=e=>{
    if(e.target.value==="desktop"){view("桌面");return;}
    home=false;delete extra.desktopOnly;
    Object.assign(extra,{dateFrom:"",dateUntil:"",range:""});
    s.filters.extension="";
    c.choose(...e.target.value.split("|"));
  };
  $("[data-file-type]").onchange=e=>{
    const value=e.target.value;
    extra.fileType=["screenshots","media"].includes(value)?value:"";
    s.filters.extension="";
    c.choose("文件",extra.fileType?"":value);
  };
  $("[data-file-directory]").onchange=async e=>{
    let path=e.target.value;
    if(path==="__choose"){
      const before=navigationRevision;
      try{path=await c.api().pick_index_root();}catch(error){c.report(error);path=null;}
      if(before!==navigationRevision||!root.isConnected)return;
      if(!path){top();return;}
      knownFolders.add(path);
    }
    extra.folder=path;
    activeLocation=null;
    c.request();
  };
  $("[data-format]").onchange=e=>{s.filters.extension=e.target.value;c.request();};
  $("[data-range]").onchange=e=>c.range(e.target.value);
  $("[data-order]").onchange=e=>{
    extra.typeFirst=e.target.value==="按类型";
    extra.launcherRank=extra.typeFirst || e.target.value==="相关度";
    if(!extra.launcherRank)s.filters.order=e.target.value;
    c.request();
  };
  function focusResult(element){
    if(!element)return;
    element.focus({preventScroll:true});
    element.scrollIntoView({block:"nearest",inline:"nearest"});
    if(!resultCards.has(element) && element.hasAttribute("data-item") && !element.hasAttribute("data-single-launch")){
      const item=s.items.find(entry=>entry.key===element.dataset.item);
      if(item)c.select(item);
    }
  }
  function openScopedResult(){
    const selected=activeResult();
    if(!selected)return false;
    runResult(resultActions(selected.item,selected.source)[0],selected.card);
    return true;
  }
  function gridColumns(grid){
    return Math.max(1,getComputedStyle(grid).gridTemplateColumns.split(" ").length);
  }
  function nextCard(cards,card,key,columns,above){
    const index=cards.indexOf(card);
    if(index<0)return null;
    if(key==="ArrowUp" && index<columns)return above;
    const step={ArrowUp:-columns,ArrowDown:columns,ArrowLeft:-1,ArrowRight:1}[key];
    return cards[Math.max(0,Math.min(cards.length-1,index+step))];
  }

  root.addEventListener("keydown",e=>{
    if(e.defaultPrevented || e.isComposing || e.keyCode===229 || e.ctrlKey || e.metaKey || e.altKey)return;
    if(root.querySelector("dialog[open]") || document.querySelector("dialog[open]"))return;
    if(e.key==="Escape"){
      e.preventDefault();e.stopPropagation();
      if(projectsOpen || !home || scoped() || history.length)goBack().catch(c.report);
      else if(window.themeHost.summoned){window.themeHost.summoned=false;c.api().window_action("minimize").catch(c.report);}
      return;
    }
    if(home && !projectsOpen && e.key.startsWith("Arrow")){
      if(e.target.matches("[data-recent-list] .changed-file") && ["ArrowUp","ArrowDown"].includes(e.key)){
        const files=[...root.querySelectorAll("[data-recent-list] .changed-file")];
        e.preventDefault();focusResult(nextCard(files,e.target,e.key,1,$(".recent-changes [data-recent]")));return;
      }
      const grid=$("[data-apps]"), buttons=[...grid.querySelectorAll(".app-tile:not([hidden]) .launch-tile-target:enabled")];
      const input=searchField;
      if(e.target===input && e.key==="ArrowDown" && buttons.length){e.preventDefault();focusResult(buttons[0]);return;}
      if(buttons.includes(e.target)){
        e.preventDefault();
        if(e.key==="ArrowLeft" || e.key==="ArrowRight")focusResult(nextCard(buttons,e.target,e.key,1,input));
        else{
          const center=element=>{const r=element.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};};
          const point=center(e.target), direction=e.key==="ArrowUp"?-1:1;
          const options=buttons.map(button=>({button,...center(button)})).filter(p=>direction*(p.y-point.y)>3);
          options.sort((a,b)=>Math.abs(a.y-b.y)>3?direction*(a.y-b.y):Math.abs(a.x-point.x)-Math.abs(b.x-point.x));
          focusResult(options[0]?.button || (direction<0?input:e.target));
        }
        return;
      }
    }
    if(projectsOpen || searchScope==="cleanup")return;
    if(searchScope==="recent"){
      const files=[...root.querySelectorAll(".changed-days .changed-file")];
      if(e.target===searchField && (e.key==="Enter" || e.key==="ArrowDown")){
        const first=recentFeed?.day?recentFeed.list.querySelector('[data-changed-day="'+CSS.escape(recentFeed.day)+'"] .changed-file'):files[0];
        e.preventDefault();focusResult(recentFeed?.selected || first);
      }else if(files.includes(e.target) && ["ArrowDown","ArrowUp"].includes(e.key)){
        e.preventDefault();focusResult(nextCard(files,e.target,e.key,1,searchField));
      }
      return;
    }
    if(scoped()){
      const input=searchField;
      if(e.target===input&&e.key==="Enter"&&!e.repeat){
        e.preventDefault();
        if(searchScope==="system" || searchScope==="pins"){
          focusResult($("[data-disk-items] button:enabled"));
          return;
        }
        clearTimeout(diskTimer);
        if(!diskQuery || diskQuery.text!==input.value.trim())resetDisk(input.value,0);
        if(!openScopedResult() && diskQuery && (activeLocation || diskQuery.text.length>=2)){
          diskQuery.openWhenReady=true;
          loadDisk(diskQuery);
        }
      }else if(e.key.startsWith("Arrow")){
        const box=$("[data-disk-items]");
        const cards=[...box.querySelectorAll(".disk-result,.scope-file")];
        const drives=[...box.querySelectorAll(".scope-drives button")];
        if(e.target===input && e.key==="ArrowDown"){
          e.preventDefault();
          focusResult(drives[0] || cards[0] || box.querySelector("button:enabled"));
        }else if(drives.includes(e.target)){
          e.preventDefault();
          if(e.key==="ArrowUp")focusResult(input);
          else if(e.key==="ArrowDown")focusResult(cards[0] || e.target);
          else focusResult(nextCard(drives,e.target,e.key,1,input));
        }else if(cards.length && e.target.closest(".disk-result,.scope-file")){
          const card=nextCard(cards,e.target.closest(".disk-result,.scope-file"),e.key,gridColumns(box),drives[0] || input);
          e.preventDefault();
          focusResult(card);
        }
      }
      return;
    }
    if(e.target.matches("[data-search]")){
      if(e.key==="Enter" && !e.repeat && !e.ctrlKey){
        e.preventDefault();
        openSearch(e.target).catch(c.report);
      }else if(e.key==="ArrowDown" && !home && s.querySignature===JSON.stringify(c.currentFilter())){
        e.preventDefault();
        focusResult(markPrimary());
      }
      return;
    }
    if(!e.key.startsWith("Arrow") || e.target.matches("input,select") || home)return;
    const input=searchField;
    const grid=$("[data-items]");
    const projectButtons=[...root.querySelectorAll("[data-project-matches]:not([hidden]) button:enabled")];
    const diskButtons=[...root.querySelectorAll("[data-disk-peek]:not([hidden]) .bento-disk-peek-item:enabled")];
    if(grid.querySelector(".bento-type-grid")){
      const rows=[];
      const addMatches=()=>{
        if(projectButtons.length)rows.push(projectButtons);
        if(diskButtons.length)rows.push(diskButtons);
      };
      if(searchMatches.parentElement===results)addMatches();
      for(const group of grid.children){
        if(group===searchMatches){addMatches();continue;}
        const items=[...group.querySelectorAll("[data-item]")], width=gridColumns(group);
        for(let i=0;i<items.length;i+=width)rows.push(items.slice(i,i+width));
      }
      const row=rows.findIndex(items=>items.includes(e.target));
      if(row>=0){
        e.preventDefault();
        const column=rows[row].indexOf(e.target);
        const vertical=e.key==="ArrowUp" || e.key==="ArrowDown";
        if(vertical){
          const adjacent=rows[row+(e.key==="ArrowUp"?-1:1)];
          focusResult(adjacent?.[Math.min(column,adjacent.length-1)] || (row===0 && e.key==="ArrowUp"?input:e.target));
        }else focusResult(nextCard(rows.flat(),e.target,e.key,1,input));
        return;
      }
    }
    const firstEntry=grid.querySelector("[data-item]");
    const strip=projectButtons.includes(e.target)?projectButtons:diskButtons.includes(e.target)?diskButtons:null;
    if(strip){
      const index=strip.indexOf(e.target);
      let next;
      if(e.key==="ArrowUp") next=strip===diskButtons?(projectButtons[0] || input):input;
      else if(e.key==="ArrowDown") next=(strip===projectButtons && diskButtons[0]) || firstEntry;
      else next=strip[Math.max(0,Math.min(strip.length-1,index+(e.key==="ArrowLeft"?-1:1)))];
      e.preventDefault();
      focusResult(next);
    }else if(e.target.matches("[data-item]") && grid.contains(e.target)){
      const cards=[...grid.querySelectorAll("[data-item]")];
      e.preventDefault();
      focusResult(nextCard(cards,e.target,e.key,gridColumns(grid),diskButtons[0] || projectButtons[0] || input));
    }
  });
  function event(name){
    if(name==="selection"){dismissed=false;selection();markPrimary();return;}
    if(name==="summary"){top();fetchData();updateProjectCount();storage.refresh();}
    if(name==="project-scan")updateProjectCount();
    if(name==="app-opened" && home)fetchData();
    if(name==="page"){
      top();
      if(!home && !projectsOpen && !scoped()){
        gallery();
        selection();
        $("[data-items]").scrollTop=0;
        showMatches(s.filters.text);
      }
    }
  }
  const enhance=mountBentoInteractions(root,c,{lookup:card=>resultCards.get(card),active:activeResult,actions:resultActions,
    run:runResult,view,pin,hasLink,toggleLink,refresh:()=>{homeLayout=null;fetchData();updateProjectCount();if(!home&&!scoped()&&!projectsOpen)c.request();else if(scoped()&&diskQuery)resetDisk(searchField.value,0);window.projectView.refresh();},
    openProject:project=>view("项目",project)});
  const storage=mountBentoStorage(root,c);
  const organizer=window.mountVirtualTree(root,c);
  const jumpMenus=[...root.querySelectorAll("[data-virtual-jump]")];
  const jumpRequests=new WeakMap();
  let jumpVersion=0, jumpSection="";
  function updateJumps(section){
    if(jumpSection===section)return;
    jumpSection=section;const ticket=++jumpVersion;
    if(!section)return;
    const menu=jumpMenus[section==="项目"?1:0];
    menu.innerHTML='<option value="">全盘分类…</option>';
    const projectsById=new Map();
    let offset=0, loading=false;
    async function loadProjects(){
      if(loading)return;
      loading=true;
      let result;
      try{
        const prior=jumpRequests.get(menu);
        if(prior)await prior.catch(()=>{});
        if(ticket!==jumpVersion)return;
        const request=virtualCall("projects",null,offset,30);
        jumpRequests.set(menu,request);
        try{result=await request;}finally{jumpRequests.delete(menu);}
      }
      finally{loading=false;}
      if(ticket!==jumpVersion)return;
      offset+=result.items.length;
      for(const p of result.items)projectsById.set(p.id,p);
      menu.innerHTML='<option value="">全盘分类…</option><optgroup label="大类">'+virtualCategories.map(v=>`<option>${v}</option>`).join("")+
        '</optgroup><optgroup label="虚拟项目">'+[...projectsById.values()].map(p=>`<option value="${c.safe(p.id)}">${c.safe(p.title)}</option>`).join("")+
        '</optgroup>'+(offset<result.total?'<option value="more">加载更多项目…</option>':'');
    }
    menu.onchange=()=>{
      const value=menu.value;menu.selectedIndex=0;
      if(value==="more"){loadProjects().catch(e=>{if(ticket===jumpVersion)c.report(e);});return;}
      const target=projectsById.get(value)||(virtualCategories.includes(value)?{category:value}:null);
      if(target){organizer.target(target);openOrganizer();}
    };
    loadProjects().catch(e=>{if(ticket===jumpVersion)c.report(e);});
  }
  function openOrganizer(){view("整理");}
  $("[data-open-organizer]").onclick=openOrganizer;
  $("[data-projects]").addEventListener("organize-project",event=>{
    organizer.forProject(event.detail);
    openOrganizer();
  });
  top();if(home)draw();else gallery();fetchData();updateProjectCount();
  return {event,openOrganizer,refreshWorkspace(){
    if($("[data-organizer]").hidden)return false;
    $("[data-v=refresh]")?.click();return true;
  },resultShortcut(action,event){
    if(!$("[data-organizer]").hidden){
      const row=event.composedPath().find(el=>el.hasAttribute?.("data-row"));
      row?.querySelector(action==="locate"?"[data-v=locate]":"[data-v=copy_path]")?.click();return true;
    }
    if(action==="locate" && event.ctrlKey && enhance.elevate(event))return true;
    if(!scoped() && !event.composedPath().some(el=>el?.dataset?.item || el?.hasAttribute?.("data-selection")))return false;
    const selected=activeResult();
    if(selected)runResult(resultActions(selected.item,selected.source).find(a=>a[0]===action),selected.card);
    return true;
  },openCleanup(restoreOverlay){
    if(searchScope==="cleanup")return true;
    view("空间清理");
    if(restoreOverlay && history.length)history.at(-1).restoreOverlay=restoreOverlay;
    return true;
  },preserveOnSummon:()=>searchScope==="cleanup" && cleanupPanel?.preserveOnSummon(),
    cleanupBusy:()=>organizer.busy()||cleanupController?.busy(),summon(){
    view("首页");
    fetchData();
    searchField.focus();
  },streamBox:()=>!scoped() && !projectsOpen && !home && $("[data-items]"),extend:gallery,
    focusSearch(){
      const input=organizerHome && home && !projectsOpen?$("[data-filter=keyword]"):searchField;
      input.focus();input.select();
    },
    unmount(){
      ++jumpVersion;root.getRootNode().host.removeAttribute("data-overview");
      stopAudio();enhance.dispose();launcherEvents.abort();organizer.dispose();
      if(settingsDialog.open && settingsDialog.slot)closeSettings("cancel",false);
      cleanupController?.release();cleanupPanel?.remove();
      recentFeed?.observer?.disconnect();recentFeed=null;
      storage.dispose();
      version++;
      launchRequest=null;
      clearMatches();
      window.themeHost.summoned=false;
      delete extra.launcherRank;
      delete extra.typeFirst;
      delete extra.desktopOnly;
      clearTimeout(projectTimer);
      clearTimeout(diskTimer);
      clearTimeout(assetTimer);
      diskQuery=null;
      if(projectsOpen)window.projectView.detach($("[data-projects]"));
    }};

});

function mountBentoStorage(root,c){
  const card=root.querySelector("[data-open-storage]");
  const area=root.querySelector(".storage-breakdown");
  const unknown="其他扩展名";
  const display=type=>type===unknown?"未识别格式":type;
  const fmt=n=>n ? c.sizeText(n) : "0 B";
  let volumes=[], groups=[], revision="", problem="", pending=null, lastRead=0;
  let panel=null, drive="", type=null, extension=null, minorOnly=false, job=0, observer=null, disposed=false;
  let parked=false;
  let legendState="",extensionCache=null;
  const listPositions=new Map();
  function totals(selected){
    const disks=volumes.filter(d=>!selected||d.drive===selected);
    const allowed=new Set(disks.map(d=>d.drive));
    const amounts=new Map();
    for(const group of groups){
      if(!allowed.has(group.drive))continue;
      const row=amounts.get(group.type)||{type:group.type,size:0,count:0};
      row.size+=group.size;row.count+=group.count;amounts.set(group.type,row);
    }
    const sum=key=>disks.reduce((n,d)=>n+d[key],0);
    return {total:sum("total"),used:sum("used"),free:sum("free"),
      types:[...amounts.values()].sort((a,b)=>b.size-a.size || a.type.localeCompare(b.type))};
  }
  function splitTypes(types){
    const logical=types.reduce((sum,r)=>sum+r.size,0);
    const major=[],minor=[];
    for(const row of types)(row.size*50<logical?minor:major).push(row);
    const segments=[...major];
    if(minor.length)segments.push({type:"minor",size:minor.reduce((sum,r)=>sum+r.size,0)});
    return {logical,minor,segments};
  }
  function drawBar(target,rows){
    target.replaceChildren(...rows.map(({label,size,fill})=>{
      const bar=node("i");
      bar.dataset.label=label;bar.dataset.bytes=String(size);bar.style.flexGrow=String(size);bar.style.background=fill;
      bar.title=label+" · "+fmt(size);
      return bar;
    }));
  }
  function paint(){
    const all=totals("");
    card.querySelector("[data-size]").textContent=volumes.length?fmt(all.used):"—";
    card.querySelector("[data-storage-free]").textContent=volumes.length?"可用 "+fmt(all.free)+" / 共 "+fmt(all.total):"暂未读取到本机磁盘容量";
    drawBar(card.querySelector("[data-storage]"),volumes.length?[
      {label:"已用",size:all.used,fill:c.colorOf("已用")},{label:"可用",size:all.free,fill:c.colorOf("可用")}]:[]);
    const {logical,segments}=splitTypes(all.types);
    const entries=segments.map(({type,size})=>{
      const label=type==="minor"?"其他小类":display(type);
      return {type,label,size,fill:c.colorOf(type==="minor"?label:type)};
    });
    area.querySelector("[data-indexed-size]").textContent=revision?"已索引文件大小 · "+fmt(logical):
      (problem?"分类统计读取失败":"暂无已索引文件统计");
    drawBar(area.querySelector("[data-storage-types]"),entries);
    const legend=area.querySelector("[data-legend]");
    const nextState=JSON.stringify(entries);
    const fraction=all.total?all.used/all.total:0;
    card.querySelector("[data-size]").title=all.total?(100*fraction).toFixed(1)+"% 已用":"";
    if(legendState===nextState)return;
    legendState=nextState;
    const focused=legend.getRootNode().activeElement?.dataset.storageCategory;
    legend.replaceChildren(...entries.map(({type,label,size,fill})=>{
      const item=node("button",null,label+" · "+fmt(size));item.type="button";item.title=item.textContent;
      item.dataset.storageCategory=type;item.dataset.bytes=String(size);item.dataset.label=label;
      item.style.setProperty("--c",fill);item.onclick=()=>openRanking(type);
      return item;
    }));
    if(focused)legend.querySelector('[data-storage-category="'+CSS.escape(focused)+'"]')?.focus({preventScroll:true});
  }
  function refresh(force=false){
    if(pending)return pending;
    if(!force && Date.now()-lastRead<30000)return Promise.resolve();
    const live=c.api();
    problem="";
    pending=Promise.allSettled([live.storage_volumes(),live.storage_groups()]).then(([disks,stats])=>{
      if(disposed)return;
      if(disks.status==="fulfilled")volumes=disks.value;
      else {volumes=[];problem=String(disks.reason);}
      if(stats.status==="fulfilled"){groups=stats.value.groups;revision=stats.value.revision;}
      else {groups=[];revision="";problem=String(stats.reason);}
      paint();
    }).finally(()=>{
      pending=null;lastRead=Date.now();
      if(!disposed && panel?.isConnected)render();
    });
    return pending;
  }
  function control(label,fn,active=false){
    const btn=node("button","button quiet",label);btn.type="button";
    btn.setAttribute("aria-pressed",String(active));btn.onclick=fn;return btn;
  }
  function inspect(item,opener){
    const saved=panel, list=panel.querySelector(".storage-ranking");
    const scroll=list?.scrollTop || 0;
    const restore=()=>{
      if(disposed || panel!==saved)return;
      parked=false;
      c.dialog("磁盘储存空间","");
      id("shared-content").replaceChildren(saved);
      if(list)list.scrollTop=scroll;
      opener.focus({preventScroll:true});
    };
    if(!item){
      parked=true;saved.remove();id("shared-dialog").close();
    }
    window.openStorageCleanup(c,item,restore);
  }
  function scrollKey(){return JSON.stringify([drive,minorOnly,type,extension]);}
  function rememberList(){
    const list=panel?.querySelector(".storage-ranking");
    if(list)listPositions.set(scrollKey(),list.scrollTop);
  }
  function chooseType(next){
    rememberList();type=next;extension=null;render(type===unknown?"[data-extension-heading]":".storage-switch summary");
  }
  function goUp(){
    if(type===null)return false;
    const priorType=type,priorExt=extension;
    if(type===unknown && extension!==null)extension=null;
    else {type=null;extension=null;}
    const focus=type===unknown?(priorExt?'[data-storage-extension="'+CSS.escape(priorExt)+'"]':"[data-all-unknown]"):
      (priorType?'[data-storage-type="'+CSS.escape(priorType)+'"]':"[data-all-files]");
    render(focus);
    return true;
  }
  function render(focus=""){
    const serial=++job;
    observer?.disconnect();
    if(!panel?.isConnected)return;
    if(drive&&!volumes.some(d=>d.drive===drive))drive="";
    const summary=totals(drive);
    const {minor,logical}=splitTypes(summary.types);
    const candidates=minorOnly?minor:summary.types;
    if(type && !candidates.some(item=>item.type===type)){type=null;extension=null;}
    const drives=node("div","storage-choices");
    drives.setAttribute("aria-label","选择磁盘");
    for(const d of ["",...volumes.map(entry=>entry.drive)]){
      const button=control(d||"全部磁盘",()=>{drive=d;minorOnly=false;render('[data-storage-drive="'+CSS.escape(d)+'"]');},drive===d);
      button.dataset.storageDrive=d;drives.append(button);
    }
    const usage=node("strong",null,summary.total?"已用 "+fmt(summary.used)+" · 可用 "+fmt(summary.free):"磁盘容量暂不可用");
    usage.dataset.used=String(summary.used);usage.dataset.free=String(summary.free);
    const detail=node("p","dialog-note",revision?"已索引文件大小 "+fmt(logical)+"，按路径累加，硬链接可能重复计数。系统已用空间尚未按类型核实，可在文件详情中查看单个文件的当前占用。":"暂未取得文件分类统计。");
    const list=node("div","storage-ranking");
    panel.replaceChildren(drives,usage,detail,control("空间清理",event=>inspect(null,event.currentTarget)));
    const restore=()=>{
      list.scrollTop=listPositions.get(scrollKey())||0;
      if(focus)panel.querySelector(focus)?.focus({preventScroll:true});
    };
    if(problem){panel.append(node("p","dialog-note","读取磁盘数据失败。"),control("重试",()=>refresh(true)));return;}
    if(!revision){
      panel.append(node("p","dialog-note",pending?"正在读取分类统计…":"建立文件索引后即可查看分类排行。"));return;
    }
    const nav=node("div","storage-choices");
    const allTypes=control("类型排行",()=>{minorOnly=false;type=null;extension=null;render("[data-all-types]");},type===null&&!minorOnly);
    allTypes.dataset.allTypes="";
    const allFiles=control("全部文件",()=>{minorOnly=false;chooseType("");},type==="");
    allFiles.dataset.allFiles="";nav.append(allTypes,allFiles);
    if(type!==null)nav.append(control(type===unknown && extension!==null?"返回扩展名":"返回类型",goUp));
    panel.append(nav);
    if(type===null){
      if(minorOnly)panel.append(node("strong",null,"其他小类 · 单类低于索引大小的 2%"));
      for(const row of candidates){
        const b=control(display(row.type),()=>chooseType(row.type));b.dataset.storageType=row.type;
        b.style.setProperty("--type-color",c.colorOf(row.type));
        b.append(node("small",null,row.count.toLocaleString()+" 个文件"),node("strong",null,fmt(row.size)));list.append(b);
      }
      if(!candidates.length)list.append(node("p","dialog-note","当前范围没有已索引的非空文件。"));
      panel.append(list);restore();return;
    }
    const chooser=node("details","storage-switch"), label=node("summary",null,"切换类型 · "+(display(type)||"全部文件"));
    const options=node("div","storage-choices");
    for(const row of summary.types)options.append(control(display(row.type),()=>{minorOnly=false;chooseType(row.type);},row.type===type));
    chooser.append(label,options);panel.append(chooser);
    if(type===unknown && extension===null){
      const heading=node("strong",null,"按扩展名排列");heading.dataset.extensionHeading="";heading.tabIndex=-1;
      const openExtension=value=>{rememberList();extension=value;render(".storage-switch summary");};
      const all=control("查看全部未识别文件",()=>openExtension(""));all.dataset.allUnknown="";
      panel.append(heading,all,list);
      const key=JSON.stringify([drive,revision,volumes.map(d=>d.drive)]);
      list.textContent="正在统计扩展名…";
      async function showExtensions(){
        try{
          const result=extensionCache?.key===key?extensionCache.result:await c.api().storage_extensions(drive,revision);
          if(serial!==job || disposed || !panel?.isConnected)return;
          if(result.changed){await refresh(true);return;}
          extensionCache={key,result};
          const rows=result.items;
          const marker=node("small","dialog-note","继续向下浏览");
          list.replaceChildren(marker);
          let pos=0;
          function append(end){
            const batch=document.createDocumentFragment();
            for(const row of rows.slice(pos,end)){
              const b=control("."+row.extension,()=>openExtension(row.extension));
              b.dataset.storageExtension=row.extension;b.dataset.bytes=String(row.size);
              b.append(node("small",null,row.count.toLocaleString()+" 个文件"),node("strong",null,fmt(row.size)));batch.append(b);
            }
            marker.before(batch);pos=end;
            if(pos>=rows.length){marker.remove();observer?.disconnect();}
          }
          const target=focus?rows.findIndex(r=>'[data-storage-extension="'+CSS.escape(r.extension)+'"]'===focus):-1;
          append(Math.min(rows.length,Math.max(60,target+1)));
          if(pos<rows.length){
            observer=new IntersectionObserver(hits=>{if(serial===job && hits.some(h=>h.isIntersecting))append(Math.min(rows.length,pos+60));},{root:list});
            observer.observe(marker);
          }
          if(!rows.length)list.append(node("p","dialog-note","没有匹配的扩展名。"));
          restore();
        }catch(error){if(serial===job&&!disposed)list.replaceChildren(control("重新读取扩展名",showExtensions));}
      }
      showExtensions();return;
    }
    if(type===unknown && extension)panel.append(node("strong",null,"."+extension+" · 按文件大小"));
    panel.append(list);restore();
    const marker=node("p","dialog-note","正在读取文件…");list.append(marker);
    const active=()=>serial===job && panel && !disposed;
    let cursor=null,busy=false;
    async function load(){
      if(!active()||busy)return;
      busy=true;observer?.disconnect();
      try{
        const result=await c.api().storage_files(drive,type,cursor,revision,extension||null);
        if(!active())return;
        if(result.changed){await refresh(true);return;}
        for(const item of result.items){
          const b=node("button","button quiet storage-file");b.type="button";b.title="查看文件用途与占用 · "+item.path;
          b.append(node("strong",null,item.name),node("b",null,fmt(item.size)),node("small",null,item.path));
          b.onclick=()=>inspect(item,b);
          list.insertBefore(b,marker);
        }
        cursor=result.next;
        if(cursor){
          marker.textContent="继续向下浏览";
          observer=new IntersectionObserver(hits=>{if(hits.some(hit=>hit.isIntersecting))load();},{root:list});
          observer.observe(marker);
        }else if(!list.querySelector("button"))marker.textContent="没有匹配的文件。";
        else marker.remove();
      }catch(error){if(active())marker.replaceChildren(control("重新读取",load));}
      finally{busy=false;}
    }
    load();
  }
  function openRanking(initial=null){
    parked=false;
    c.dialog("磁盘储存空间",'<section data-storage-panel></section>');
    const owned=panel=id("shared-content").querySelector("[data-storage-panel]");
    drive="";minorOnly=initial==="minor";type=minorOnly?null:initial;extension=null;listPositions.clear();
    panel.textContent="正在读取磁盘容量…";refresh(true);
    const dialog=id("shared-dialog");
    owned.addEventListener("keydown",event=>{
      if(event.key!=="Escape" || event.defaultPrevented || event.isComposing || event.keyCode===229 ||
          event.ctrlKey || event.altKey || event.metaKey || event.shiftKey || type===null)return;
      // Handle inner navigation before the WebView's default Escape closes the dialog.
      event.preventDefault();
      if(!event.repeat)goUp();
    });
    const cancel=event=>{
      if(owned!==panel || !owned.isConnected || type===null)return;
      event.preventDefault();
      goUp();
    };
    dialog.addEventListener("cancel",cancel);
    function closed(){
      if((dialog.open || parked) && panel===owned)return;
      dialog.removeEventListener("close",closed);dialog.removeEventListener("cancel",cancel);
      if(panel!==owned)return;
      job++;observer?.disconnect();panel=null;
      // Native dialogs restore their own opener. Only replace focus if a refresh removed it.
      const opener=initial && area.querySelector('[data-storage-category="'+CSS.escape(initial)+'"]');
      if(!disposed && opener && document.activeElement===document.body)opener.focus({preventScroll:true});
    }
    dialog.addEventListener("close",closed);
  }
  card.onclick=()=>openRanking();
  refresh();
  return {refresh,dispose(){disposed=true;job++;observer?.disconnect();}};
}

function mountBentoInteractions(root,c,h){
  const $=selector=>root.querySelector(selector),events=new AbortController(), opts={signal:events.signal};
  const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!=null)n.textContent=text;return n;};
  let anchor=null,popup=null,current=null,inspected="",returnFocus=null,slideTimer,frame;
  const drawer=el("aside","b31-drawer");drawer.hidden=true;drawer.setAttribute("aria-label","所选项目详情");
  const nav=$(".tabs"),pill=el("i","nav-pill");pill.setAttribute("aria-hidden","true");nav.prepend(pill);
  root.append(drawer);
  function navigation(){
    cancelAnimationFrame(frame);
    frame=requestAnimationFrame(()=>{
      const tab=nav.querySelector('[aria-current="page"]');
      pill.hidden=!tab;
      if(tab){pill.style.width=tab.offsetWidth+"px";pill.style.transform="translateX("+tab.offsetLeft+"px)";}
    });
  }
  const loading=el("div","b31-skeleton");loading.setAttribute("aria-hidden","true");
  for(let i=0;i<8;i++)loading.append(el("i"));
  $(".bento-results").prepend(loading);
  const busy=()=>{loading.hidden=!resultsGrid.inert||$("[data-browser]").hidden||!$("[data-disk-items]").hidden;};
  const loadObserver=new MutationObserver(busy);
  for(const [node,attribute] of [[resultsGrid,"inert"],[$("[data-browser]"),"hidden"],[$("[data-disk-items]"),"hidden"]])
    loadObserver.observe(node,{attributes:true,attributeFilter:[attribute]});
  busy();
  const ro=new ResizeObserver(navigation);ro.observe(nav);
  $("slot[name=bento-settings]").addEventListener("slotchange",()=>{navigation();setMode();},opts);
  const appPrefs=()=>c.prefs();
  function setMode(){
    root.dataset.layout=appPrefs().bento_layout||"grid";
    root.dataset.motion=appPrefs().bento_motion||"system";
    document.body.dataset.bentoMotion=root.dataset.motion;
    root.dataset.thumbs=String(appPrefs().bento_thumbs!==false);
    $("[data-thumbs]").setAttribute("aria-pressed",root.dataset.thumbs);
    root.querySelectorAll("[data-mode]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.mode===root.dataset.layout)));
  }
  async function preference(change){const saved=await c.remember(change);if(saved){setMode();return true;}return false;}
  for(const b of root.querySelectorAll("[data-mode]"))b.onclick=()=>preference({bento_layout:b.dataset.mode}).catch(c.report);
  $("[data-thumbs]").onclick=()=>preference({bento_thumbs:appPrefs().bento_thumbs===false}).catch(c.report);
  setMode();
  const safe=fn=>(...args)=>Promise.resolve().then(()=>fn(...args)).catch(c.report);
  function btn(label,fn,cls){
    const b=el("button",cls,label);b.type="button";b.onclick=safe(fn);return b;
  }
  function clearMenu(restore=false){
    popup?.remove();popup=null;
    if(restore && anchor?.isConnected)anchor.focus({preventScroll:true});
    anchor=null;
  }
  function closeDrawer(restore=false){
    if(drawer.hidden || drawer.classList.contains("closing"))return;
    drawer.classList.add("closing");inspected="";current=null;
    clearTimeout(slideTimer);
    slideTimer=setTimeout(()=>{drawer.hidden=true;drawer.classList.remove("closing");drawer.replaceChildren();},170);
    if(restore && returnFocus?.isConnected)returnFocus.focus({preventScroll:true});
  }
  function closeSurfaces(){clearMenu();closeDrawer();}
  function lookup(event){
    for(const n of event.composedPath()){
      if(n===root)break;
      if(!n?.dataset)continue;
      const found=h.lookup(n);
      if(found)return {...found,card:n};
      if(n.dataset.projectId||n.dataset.resume){
        const id=n.dataset.projectId||n.dataset.resume;
        return {source:"project",card:n,item:{id,name:n.querySelector("strong")?.textContent||n.textContent,path:n.title||""}};
      }
    }
    return null;
  }
  const project=r=>["project","projectLink"].includes(r.source);
  const app=r=>r.item.kind==="应用";
  const target=r=>project(r)?r.item.id||r.item.target:r.source==="pinnedPath"?r.item.target:r.source==="disk"?r.item.path:r.item.key;
  const src=r=>project(r)?"project":["disk","pinnedPath"].includes(r.source)?r.source:"library";
  const shell=(r,action,value,identity=r.item.mutationAccess)=>c.api().bento_shell_action(action,src(r),target(r),r.item.access||null,value||"",identity||null);
  const mutableFile=r=>!app(r)&&!r.item.folder&&(r.source==="disk"?Boolean(r.item.mutationAccess):r.item.kind==="文件");
  const mutationAccess=r=>r.source==="disk"?r.item.mutationAccess:c.api().bento_library_mutation_access(target(r));
  async function ask(title,body,accept,value){
    const d=el("dialog","b31-prompt"),label=el("h3",null,title),note=el("p",null,body),row=el("footer");
    const cancel=btn("取消",()=>finish(null)),ok=btn(accept,()=>finish(input?input.value:true),"primary");
    const input=value==null?null:el("input");
    if(input){input.value=value;input.setAttribute("aria-label",title);}
    row.append(cancel,ok);d.append(label,note);if(input)d.append(input);d.append(row);root.append(d);
    let finish;
    const response=new Promise(resolve=>{finish=v=>{if(v!==null&&input&&!input.value.trim()){input.focus();return;}d.close();resolve(v);};});
    d.oncancel=e=>{e.preventDefault();finish(null);};
    d.addEventListener("keydown",e=>{if(e.key==="Enter"&&e.target===input){e.preventDefault();ok.click();}});
    d.showModal();(input||cancel).focus();input?.select();
    try{return await response;}finally{d.remove();}
  }
  async function projectAction(r,action,value){
    await c.api().bento_project_action(target(r),action,value||"");closeSurfaces();h.refresh();
  }
  async function rename(r){
    const identity=project(r)?null:await mutationAccess(r);
    const name=await ask(project(r)?"重命名项目":"重命名文件",project(r)?"仅更改文件库中的项目名称。":r.item.path,"保存",r.item.name);
    if(!name||name===r.item.name)return;
    if(project(r))await projectAction(r,"rename",name);
    else{await shell(r,"rename",name,identity);closeSurfaces();h.refresh();}
  }
  async function recycle(r){
    const identity=await mutationAccess(r);
    if(!await ask("移入回收站",r.item.path,"移入回收站"))return;
    await shell(r,"recycle","",identity);closeSurfaces();h.refresh();c.notify("已移入 Windows 回收站。还原后可到空间清理的隔离区复位原名。");
  }
  async function hide(r){
    const keys=[...new Set([...(appPrefs().hidden_apps||[]),r.item.key])];
    if(await preference({hidden_apps:keys})){closeSurfaces();h.refresh();c.notify("已隐藏，可在应用页恢复");}
  }
  const canElevate=r=>app(r)&&/\.(exe|lnk)$/i.test(r.item.path||"");
  function actions(r,opener=r.card){
    const item=r.item,p=project(r),isApp=app(r);
    const entry=(id,label,icon,run)=>({id,label,icon,run});
    const inspect=entry("inspect","快速预览与详情","files",()=>inspectItem(r,true));
    const native=entry("native","只读系统菜单","settings",()=>shell(r,"readonlyMenu"));
    if(p){
      const id=target(r);
      const open=async()=>{if(r.card?.matches(".project-card,[data-resume]"))r.card.click();
        else{const found=(await c.api().list_projects()).find(p=>p.id===id);if(found)h.openProject(found);}};
      return [entry("open","打开","folder",open),entry("scan","重扫","refresh",async()=>{await c.api().scan_projects(true);h.refresh();}),
        entry("copy","路径","copy",()=>shell(r,"copy")),entry("archive","归档","archive",async()=>{
          if(await ask("归档项目",item.name+" 将移到已归档项目，原文件保留在原位置。","归档"))await projectAction(r,"archive");}),
        inspect,entry("rename","重命名项目","edit",()=>rename(r)),native];
    }
    if(r.source==="pinnedPath")return [entry("open","打开","external",()=>c.api().open_pinned_path(item.target)),
      entry("locate","定位","folder",()=>shell(r,"locate")),entry("copy","复制路径","copy",()=>shell(r,"copy")),
      entry("unpin","取消固定","apps",()=>h.toggleLink("path",item.target,null,false)),inspect,native];
    const existing=new Map(h.actions(item,r.source).map(a=>[a[0],entry(a[0],a[1],a[2],()=>h.run(a,r.card,opener))]));
    const get=(id,label)=>({...existing.get(id),id,label});
    const file=mutableFile(r);
    return isApp?[get("open","启动"),get("pin",existing.get("pin")?.label||"固定"),get("locate","目录"),entry("hide","隐藏","archive",()=>hide(r)),
      ...(canElevate(r)?[entry("elevate","以管理员身份运行","external",()=>shell(r,"elevate"))]:[]),inspect,existing.get("category"),native].filter(Boolean):
      [get("open","打开"),get("locate","定位"),get("copy","复制路径"),file?entry("recycle","回收站","archive",()=>recycle(r)):get("pin","固定"),
      inspect,...(file?[entry("rename","重命名文件","edit",()=>rename(r)),existing.get("pin")]:[]),
      existing.get("project"),existing.get("details"),existing.get("preview"),native].filter(Boolean);
  }
  function inspectItem(r,open=false){
    if(!r){if(!drawer.hidden)closeDrawer();return;}
    if(!open&&(drawer.hidden||drawer.classList.contains("closing")))return;
    const key=src(r)+":"+target(r);if(!open&&inspected===key)return;
    clearTimeout(slideTimer);drawer.classList.remove("closing");drawer.hidden=false;current=r;inspected=key;returnFocus=r.card;
    const item=r.item,head=el("header"),close=btn("×",()=>closeDrawer(true),"drawer-x");close.setAttribute("aria-label","关闭详情");
    head.append(el("strong",null,project(r)?"项目详情":app(r)?"应用详情":"文件详情"),close);
    const art=el("div","drawer-art bento-cover");art.dataset.coverKind=item.category||"文件";
    art.innerHTML=c.icon(project(r)?"folder":app(r)?"apps":c.iconFor(item));
    let picture=item;
    if(r.source==="disk")picture={key:"disk:"+item.path,preview:!item.folder,previewRequest:{path:item.path,access:item.access}};
    if(picture.preview)c.bindImage(art,picture,{natural:true,always:true});
    const dl=el("dl");
    for(const [label,value] of [["类型",item.category||item.kind],["位置",item.path],["大小",item.sizeText],["修改时间",item.dateText||item.modified],["关联项目",item.projectNames?.join("、")]]){
      if(value)dl.append(el("dt",null,label),el("dd",null,value));
    }
    const row=el("footer");for(const a of actions(r).filter(a=>a.run&&["open","locate","copy","project"].includes(a.id)))row.append(btn(a.label,a.run));
    drawer.replaceChildren(head,art,el("h2",null,item.workTitle||item.name),dl,row);
  }
  function menu(r,x,y,origin=r.card){
    clearMenu();anchor=origin;const panel=popup=el("div","b31-menu");
    panel.setAttribute("role","menu");
    panel.append(el("small",null,(project(r)?"项目":app(r)?"应用":r.item.folder?"文件夹":"文件")+" · "+r.item.name));
    const strip=el("div","menu-icons");panel.append(strip);
    actions(r,origin).forEach((a,index)=>{
      const b=btn("",async()=>{clearMenu(true);await a.run();});b.dataset.command=a.id;b.disabled=!a.run;
      b.setAttribute("role","menuitem");b.innerHTML=c.icon(a.icon||"files");b.append(el("span",null,a.label));
      if(index===3)b.classList.add("fourth");
      if(index>=4&&["native","inspect","rename","elevate"].includes(a.id))b.append(el("kbd",null,({native:"Shift + 右键",inspect:"Space",rename:"F2",elevate:"Ctrl + Enter"})[a.id]));
      (index<4?strip:panel).append(b);
    });
    root.append(panel);
    const bounds=panel.getBoundingClientRect();
    panel.style.left=Math.max(4,Math.min(x,innerWidth-bounds.width-6))+"px";
    panel.style.top=Math.max(4,Math.min(y,innerHeight-bounds.height-6))+"px";
    panel.querySelector("button:enabled")?.focus({preventScroll:true});
  }
  root.addEventListener("contextmenu",e=>{
    const r=lookup(e);if(!r)return;
    e.preventDefault();e.stopImmediatePropagation();
    r.card.focus?.({preventScroll:true});inspectItem(r);
    if(e.shiftKey){clearMenu();safe(()=>shell(r,"readonlyMenu"))();}else menu(r,e.clientX,e.clientY);
  },{...opts,capture:true});
  document.addEventListener("pointerdown",e=>{if(popup&&!e.composedPath().includes(popup))clearMenu();},{...opts,capture:true});
  root.addEventListener("focusin",e=>{const r=lookup(e);if(r)inspectItem(r);},opts);
  root.addEventListener("keydown",e=>{
    if(e.isComposing||e.keyCode===229||e.target.closest("dialog,input,textarea,select,[contenteditable=true]"))return;
    if(popup){
      if(e.key==="Escape"){e.preventDefault();e.stopImmediatePropagation();clearMenu(true);return;}
      if(e.key.startsWith("Arrow")||e.key==="Home"||e.key==="End"){
        const buttons=[...popup.querySelectorAll("button:enabled")],i=buttons.indexOf(e.target);
        const next=e.key==="Home"?0:e.key==="End"?buttons.length-1:(i+(/Left|Up/.test(e.key)?-1:1)+buttons.length)%buttons.length;
        buttons[next]?.focus();e.preventDefault();e.stopImmediatePropagation();
      }
      return;
    }
    if(e.key==="Escape"&&!drawer.hidden){e.preventDefault();e.stopImmediatePropagation();closeDrawer(true);return;}
    const r=lookup(e)||(!drawer.hidden&&current)||h.active();
    if(!r)return;
    if(e.code==="Space"&&!e.repeat&&(lookup(e)||e.target===drawer||e.target===root)){
      e.preventDefault();e.stopImmediatePropagation();if(drawer.hidden)inspectItem(r,true);else closeDrawer(true);
    }else if(e.key==="ContextMenu"||(e.key==="F10"&&e.shiftKey)){
      e.preventDefault();e.stopImmediatePropagation();const bounds=r.card?.getBoundingClientRect();menu(r,bounds?.left||30,bounds?.bottom||60);
    }else if(e.key==="F2"&&!e.repeat&&(project(r)||mutableFile(r))){e.preventDefault();e.stopImmediatePropagation();safe(()=>rename(r))();}
  },{...opts,capture:true});
  async function restoreList(isProject){
    const dialog=el("dialog","b31-prompt"),status=el("p",null,"正在读取…"),list=el("div");
    dialog.append(el("h3",null,isProject?"已归档项目":"已隐藏应用"),status,list,btn("关闭",()=>dialog.close()));
    root.append(dialog);dialog.onclose=()=>dialog.remove();dialog.showModal();
    let entries;
    try{entries=isProject?await c.api().bento_archived_projects():await c.api().bento_hidden_apps();}
    catch(error){status.textContent=error.message||String(error);return;}
    if(!dialog.open)return;
    status.hidden=entries.length>0;
    status.textContent=isProject?"暂无已归档项目":"暂无已隐藏应用";
    for(const row of entries){const line=el("div","restore-line");
      const restore=btn("恢复",async()=>{restore.disabled=true;try{
        if(isProject)await c.api().bento_project_action(row.id,"restore");
        else if(!await preference({hidden_apps:appPrefs().hidden_apps.filter(k=>k!==row.id)}))return;
        line.remove();status.hidden=list.childElementCount>0;h.refresh();
      }finally{restore.disabled=false;}});line.append(el("span",null,row.title),restore);list.append(line);}
  }
  $("[data-archived]").onclick=safe(()=>restoreList(true));$("[data-restore-apps]").onclick=safe(()=>restoreList(false));
  return {navigation,closeSurfaces,menu,sync:r=>inspectItem(r),elevate(e){const r=lookup(e)||h.active();if(!r||!canElevate(r))return false;safe(()=>shell(r,"elevate"))();return true;},
    dispose(){events.abort();loadObserver.disconnect();ro.disconnect();cancelAnimationFrame(frame);clearTimeout(slideTimer);clearMenu();drawer.remove();}};
}
