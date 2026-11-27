window.themeHost.register("bento",(root,c)=>{
  const s=c.state, extra=c.viewFilters(), $=sel=>root.querySelector(sel);
  const types=["图片","视频","音频","文档","表格","演示","压缩文件","应用"];
  const colors=["#8fb3ff","#ff8fd8","#c6a8ff","#ffd84d","#a8f07a","#ff9a5c","#d9d3c3","#fff"];
  const fmt=n=>Number(n||0).toLocaleString("zh-CN");
  const color=name=>colors[types.indexOf(name)] || "#fff";
  const icon=name=>c.icon(typeStyle[name]?.[0] || (name==="应用"?"apps":"grid"));
  let home=!s.view.kind&&!s.filters.text, data=null, version=0, dismissed=false;
  const more=(label,attr)=>`<button class="clean more" ${attr}>${label}</button>`;
  const title=(ic,label,tail="")=>`<h3>${c.icon(ic)}${label}${tail}</h3>`;
  root.innerHTML=`<header class="top"><div class="logo"><i>${c.icon("grid")}</i>文件库!</div>
    <div class="tabs">${["首页","图片","视频","文档","应用","…"].map(x=>`<button data-tab="${x}"><span>${x}</span></button>`).join("")}</div><div class="sp"></div>
    <button class="btn" data-action="export">${c.icon("download")}导出</button><button class="btn y" data-action="refresh">${c.icon("refresh")}刷新</button>
    <button class="btn icon-only" data-action="theme" title="切换主题" aria-label="切换主题">${c.icon("grid")}</button>
    <button class="btn icon-only" data-action="settings" title="索引设置" aria-label="索引设置">${c.icon("settings")}</button></header>
    <main class="grid" data-home>
      <section class="t search"><div class="hi" data-greeting></div><div><div class="q">${c.icon("search")}<input type="search" class="soft-input" data-hsearch aria-label="搜索文件" placeholder="文件名、路径、扩展名…"><kbd>Ctrl F</kbd></div>
      <div class="sug" style="margin-top:12px">${[["week","本周的图片"],["png","*.png"],["video","最近的视频"],["apps","应用"]].map(([key,label])=>`<button data-suggest="${key}"><span>${label}</span></button>`).join("")}</div></div></section>
      <section class="t recent">${title("image","最近修改",more("全部","data-recent"))}<div class="rc" data-recents></div></section>
      <section class="t disk">${title("drive","<span data-drive>本机</span>")}<div class="v" data-size>—</div><div class="bar" data-storage></div><div class="lg" data-legend></div></section>
      <section class="t types" data-tiles></section>
      <section class="t apps">${title("apps","应用启动台",more("全部","data-apps-all"))}<div class="ag" data-apps></div></section>
      <section class="t clean">${title("tool","可以清理一下")}<div class="cl" data-insights></div></section>
      <section class="t week">${title("sort","本周修改",more("时间线","data-timeline"))}<div class="chart" data-week></div></section>
      <section class="t music" data-audio></section>
    </main><main class="bento-browser" data-browser hidden><div class="bento-controls">
      <label>${c.icon("search")}<input type="search" class="soft-input" data-bsearch aria-label="搜索文件" placeholder="文件名、路径、扩展名…"></label>
      <select data-category aria-label="分类"></select><select data-format aria-label="格式"></select><select data-order aria-label="排序"></select></div>
      <div class="bento-items" data-items></div><div class="bento-foot"><span class="theme-status" data-progress></span>
      <button class="btn" data-action="prev" aria-label="上一页">‹</button><span data-pages></span><button class="btn" data-action="next" aria-label="下一页">›</button></div></main>
    <div class="bento-selection" data-selection hidden></div>`;
  const pinButton=item=>{
    const pinned=c.prefs().pinned.includes(item.key);
    return `<button class="pin" data-pin ${pinned?"data-pinned":""} aria-label="${pinned?"取消固定":"固定应用"}">${pinned?"★":"☆"}</button>`;
  };
  function pin(item){
    const existing=c.prefs().pinned;
    const keys=existing.includes(item.key)?existing.filter(key=>key!==item.key):[...existing,item.key];
    c.remember({pinned:keys}).then(fetchData);
    c.notify(keys.includes(item.key)?"已固定应用":"已取消固定");
    if(!home) gallery();
  }
  function top(){
    for(const button of root.querySelectorAll("[data-tab]")){
      button.firstElementChild.classList.toggle("on",button.dataset.tab===(home?"首页":s.view.category||s.view.kind));
    }
    $("[data-home]").hidden=!home;$("[data-browser]").hidden=home;
    $("[data-hsearch]").toggleAttribute("data-search",home);
    $("[data-bsearch]").toggleAttribute("data-search",!home);
    const hour=new Date().getHours(), greet=hour<6?"夜深了":hour<12?"上午好":hour<18?"下午好":"晚上好";
    $("[data-greeting]").innerHTML=`${greet}，<br>今天想找点什么？<small class="theme-status" data-progress data-idle="${fmt(c.total())} 项已索引 · Everything"></small>`;
    const cats={"":"全部内容","文件|":"所有文件","应用|":"所有应用"};
    for(const group of s.data?.groups || []) cats[group.kind+"|"+group.name]=group.name;
    c.opts(root,"[data-category]",cats,s.view.kind?s.view.kind+"|"+s.view.category:"");
    c.opts(root,"[data-format]",c.formatChoices(),s.filters.extension);
    $("[data-format]").hidden=Object.keys(c.formatChoices()).length<2;
    c.opts(root,"[data-order]",{"最近修改":"最近修改","名称 A–Z":"名称 A–Z","从大到小":"从大到小"},s.filters.order);
  }
  function tiles(){
    const totals=new Map((data?.totals || []).map(i=>[i.name,i]));
    const count=name=>name==="应用"?c.programs().reduce((n,i)=>n+i.count,0):(c.files().find(i=>i.name===name)?.count||0);
    $("[data-tiles]").innerHTML=types.map(name=>`<button class="ty" data-view="${name}" style="--c:${color(name)}"><span>${icon(name)}${name}</span><b>${fmt(totals.get(name)?.count ?? count(name))}</b></button>`).join("");
    $("[data-drive]").textContent=(s.data?.roots||"本机")+" 盘";
    const amounts=(data?.totals||[]).filter(i=>i.size);
    const size=c.sizeText(amounts.reduce((n,i)=>n+i.size,0)).split(" ");
    $("[data-size]").innerHTML=`${size[0]}<small> ${size[1]} 被文件库占用</small>`;
    $("[data-storage]").innerHTML=amounts.map(i=>`<i style="flex:${i.size};background:${c.colorOf(i.name)}" title="${c.safe(i.name)} · ${c.sizeText(i.size)}"></i>`).join("");
    $("[data-legend]").innerHTML=amounts.map(i=>`<span style="--c:${c.colorOf(i.name)}">${c.safe(i.name)}</span>`).join("");
  }
  function draw(){
    tiles();
    const recents=data?.recent||[], apps=data?.apps||[], insights=data?.insights||{}, audio=data?.audio;
    const recent=$("[data-recents]");
    recent.innerHTML=recents.map(item=>`<div class="theme-thumb">${c.icon(c.iconFor(item))}<span>${c.safe(item.name)}</span></div>`).join("");
    [...recent.children].forEach((el,i)=>{c.bindEntry(el,recents[i]);c.bindImage(el,recents[i]);});
    const appGrid=$("[data-apps]");
    appGrid.innerHTML=apps.map((item,i)=>`<div class="app-tile"><i style="background:${["#fff","#ff8fd8","#8fb3ff","#a8f07a","#ffd84d","#ff9a5c"][i]}">${c.safe(item.name[0])}</i><strong>${c.safe(item.name)}</strong>${pinButton(item)}</div>`).join("");
    [...appGrid.children].forEach((el,i)=>{
      const item=apps[i];
      c.bindEntry(el,item);
      const thumbnail=el.querySelector("i");
      el.querySelector("[data-pin]").addEventListener("click",e=>{e.stopPropagation();pin(item);});
      thumbnail.addEventListener("click",e=>{e.stopPropagation();c.act("open_item",item);});
    });
    const rows=[...(insights.largest||[]).slice(0,2).map(item=>[item,"大文件"]),
      ...(insights.duplicates||[]).slice(0,2).map(g=>[g.items[0],"疑似重复 · "+g.count+" 个同名同大小文件"]),
      ...(insights.older||[]).slice(0,1).map(item=>[item,"超过 180 天未修改"])].filter(([item])=>item);
    const hints=$("[data-insights]");
    hints.innerHTML=rows.map(([i,reason])=>`<div tabindex="0" role="button"><span class="ic">${c.icon(c.iconFor(i))}</span>
      <span><b>${c.safe(i.name)}</b><small>${c.safe(reason)}</small></span><em>${c.safe(i.sizeText)}</em></div>`).join("");
    [...hints.children].forEach((el,i)=>{
      const item=rows[i][0];el.title="定位 "+item.path;
      const locate=()=>c.act("locate",item);
      el.addEventListener("click",locate);
      el.addEventListener("keydown",event=>{if(event.key==="Enter"){event.preventDefault();locate();}});
    });
    const now=new Date(), mon=c.moveDay(now,-(now.getDay()+6)%7), byDay=new Map((data?.activity||[]).map(i=>[i.day,i.count]));
    const days=Array.from({length:7},(_,i)=>c.localDay(c.moveDay(mon,i)));
    const max=Math.max(1,...days.map(day=>byDay.get(day)||0));
    $("[data-week]").innerHTML=days.map((day,i)=>`<div class="${day===c.localDay(now)?"today":""}">
      <i title="${day} · ${fmt(byDay.get(day))} 项" style="height:${Math.max(3,90*(byDay.get(day)||0)/max)}%"></i>${"一二三四五六日"[i]}</div>`).join("");
    const player=$("[data-audio]");
    player.innerHTML=audio?`<div class="cv theme-thumb">${c.icon("music")}</div><div class="audio-title"><b>${c.safe(audio.name)}</b><small>最近的音频 · ${c.shortDate(audio.dateText)}</small></div><button class="pl" aria-label="打开音频">${c.icon("play")}</button>`
      :'<div class="audio-title"><b>最近的音频</b><small>暂无音频</small></div>';
    if(audio){c.bindImage(player.querySelector(".cv"),audio);player.querySelector(".pl").onclick=()=>c.act("open_item",audio);}
  }
  function fetchData(){
    if(!s.data?.ready)return;
    const current=++version;
    c.api().dashboard().then(value=>{
      if(!root.isConnected||current!==version)return;
      data=value;
      if(home)draw();
      c.stripe(root);
    }).catch(c.report);
  }
  function gallery(){
    const elements=$("[data-items]"), entries=s.items||[];
    elements.innerHTML=entries.map(i=>`<div class="bento-item ${s.selected?.key===i.key?"on":""}" style="--tile-color:${color(c.kindOf(i))}">
      <div class="tile-image theme-thumb">${c.icon(c.iconFor(i))}</div><div class="caption"><b class="theme-meta" style="display:block">${c.safe(i.name)}</b>
      <small>${c.safe(i.extension?i.extension.toUpperCase():i.category)}${i.sizeText?" · "+c.safe(i.sizeText):""}</small></div>${i.kind==="应用"?pinButton(i):""}</div>`).join("");
    [...elements.children].forEach((el,i)=>{
      c.bindEntry(el,entries[i]);c.bindImage(el.querySelector(".tile-image"),entries[i]);
      el.querySelector("[data-pin]")?.addEventListener("click",e=>{e.stopPropagation();pin(entries[i]);});
    });
    if(!entries.length)elements.innerHTML='<p class="theme-empty">没有符合条件的项目</p>';
    $("[data-browser] [data-progress]").dataset.idle=fmt(s.result?.count)+" 项";
  }
  function selection(){
    const i=s.selected, box=$("[data-selection]");
    box.hidden=!i||dismissed;
    if(!box.hidden)box.innerHTML=`<strong class="theme-meta" title="${c.safe(i.path)}">${c.safe(i.name)}</strong>
      <button data-action="open">打开</button><button data-action="locate" ${i.locatable?"":"disabled"}>定位</button>
      <button data-action="copy">复制路径</button><button data-dismiss aria-label="收起">×</button>`;
    for(const el of root.querySelectorAll(".bento-item"))el.classList.toggle("on",el.dataset.item===i?.key);
  }
  function view(name){
    home=name==="首页";
    if(home){
      Object.assign(extra,{folder:"",dateFrom:"",dateUntil:"",range:""});s.filters.text="";s.filters.extension="";
      $("[data-hsearch]").value="";$("[data-bsearch]").value="";
      c.choose();draw();
    }else if(name==="应用") c.choose("应用");
    else if(name==="文件")c.choose("文件");
    else if(types.includes(name))c.choose("文件",name);
    else c.choose();
    top();if(!home)gallery();
  }
  for(const input of root.querySelectorAll("input[type=search]")){
    input.value=s.filters.text;
    input.addEventListener("input",()=>{
      const value=input.value;
      if(home){home=false;top();$("[data-bsearch]").value=value;$("[data-bsearch]").focus();}
      c.search(value);
    });
  }
  root.addEventListener("click",event=>{
    const hit=event.target.closest("[data-tab],[data-view],[data-suggest],[data-recent],[data-apps-all],[data-timeline],[data-dismiss]");
    if(!hit)return;
    if(hit.hasAttribute("data-dismiss")){dismissed=true;selection();return;}
    if(hit.hasAttribute("data-timeline")){window.themeHost.switchTo("timeline");return;}
    if(hit.hasAttribute("data-apps-all")){view("应用");return;}
    if(hit.hasAttribute("data-recent")){view("文件");return;}
    if(hit.dataset.tab==="…"){view("全部内容");$("[data-category]").focus();return;}
    if(hit.dataset.tab||hit.dataset.view){view(hit.dataset.tab||hit.dataset.view);return;}
    const suggestion=hit.dataset.suggest;
    if(suggestion==="week"){view("图片");c.range("week");}
    else if(suggestion==="png"){view("图片");s.filters.extension="png";c.request();}
    else view(suggestion==="video"?"视频":"应用");
  });
  $("[data-category]").onchange=e=>{home=false;c.choose(...e.target.value.split("|"));};
  $("[data-format]").onchange=e=>{s.filters.extension=e.target.value;c.request();};
  $("[data-order]").onchange=e=>{s.filters.order=e.target.value;c.request();};
  root.addEventListener("keydown",e=>{
    if(e.target.matches("input,select"))return;
    const cols=getComputedStyle($("[data-items]")).gridTemplateColumns.split(" ").length;
    const step=({ArrowUp:-cols,ArrowDown:cols,ArrowLeft:-1,ArrowRight:1})[e.key];
    if(step){e.preventDefault();c.focusEntry(step,root);}
  });
  function event(name){
    if(name==="selection"){dismissed=false;selection();return;}
    if(name==="summary"){top();fetchData();}
    if(name==="page"){top();if(!home)gallery();}
  }
  top();if(home)draw();else gallery();fetchData();
  return {event,unmount(){version++;}};
});
