window.themeHost.register("timeline",(root,c)=>{
  const s=c.state, f=c.viewFilters(), $=sel=>root.querySelector(sel);
  const palette=["#eeebe4","#c9d8ff","#8eb0ff","#4f82ff","#1f4fd6"];
  const types=["图片","视频","音频","文档","表格","演示","压缩文件","应用"];
  const fmt=value=>Number(value||0).toLocaleString("zh-CN");
  let version=0, signature="", model={days:[],heat:[]}, offset=0, observer, dayObserver, activeMonth="", showOlder=false;
  const built = new Map();
  root.innerHTML=`<header class="top"><div class="logo"><i></i>文件库</div><label class="search">${c.icon("search")}
    <input data-search type="search" class="soft-input" aria-label="搜索时间轴" placeholder="搜索文件名、路径或应用"></label>
    <div class="types" data-types></div><div class="theme-tools">
      <details class="filters"><summary title="排序与筛选" aria-label="排序与筛选">${c.icon("filter")}</summary>
      <div class="drop"><select data-category aria-label="分类"></select><select data-format aria-label="文件格式"></select>
      <select data-order aria-label="排序"></select><select data-range aria-label="时间范围"></select></div></details>
      ${[["download","export","导出"],["refresh","refresh","刷新"],["grid","theme","切换主题"],["settings","settings","索引设置"]].map(([icon,action,label])=>`<button data-action="${action}" title="${label}" aria-label="${label}">${c.icon(icon)}</button>`).join("")}
    </div></header>
    <section class="heat"><div><h2 data-total>0</h2><p data-summary></p></div>
      <div><div class="cal" data-heat></div><div class="months" data-months></div></div></section>
    <div class="wrap"><div class="river" data-river><div data-days></div><div class="sentinel" data-sentinel></div></div>
      <div class="scrub" data-scrub></div></div>
    <div class="pop" data-selection hidden></div>
    <div class="theme-status timeline-status" data-progress></div>`;
  const river=$("[data-river]"), dayBox=$("[data-days]");
  function controls(){
    const hidden=f.hidden || [];
    $("[data-types]").innerHTML=types.map(name=>`<button type="button" data-type="${name}" aria-pressed="${!hidden.includes(name)}">
      <span class="${hidden.includes(name)?"off":""}"><i style="background:${c.colorOf(name)}"></i>${name==="压缩文件"?"压缩":name}</span></button>`).join("");
    const groups={"":"全部内容","文件|":"所有文件","应用|":"所有应用"};
    for(const item of s.data?.groups||[])groups[item.kind+"|"+item.name]=item.name;
    c.opts(root,"[data-category]",groups,s.view.kind?s.view.kind+"|"+s.view.category:"");
    c.opts(root,"[data-format]",c.formatChoices(),s.filters.extension);
    c.opts(root,"[data-order]",{"最近修改":"最近修改","名称 A–Z":"名称 A–Z","从大到小":"从大到小"},s.filters.order);
    c.opts(root,"[data-range]",c.rangeOptions(),f.range||"");
  }
  function heat(){
    const now=c.localDay(), month=now.slice(0,7);
    $("[data-total]").textContent=fmt(s.result?.count ?? c.total());
    const recent=model.heat.filter(record=>record.day.startsWith(month));
    const summary=recent.reduce((tot, row)=>tot+row.count,0), names={};
    recent.forEach(row=>Object.entries(row.groups).forEach(([label,n])=>{names[label]=(names[label]||0)+n;}));
    const best=Object.entries(names).sort((a,b)=>b[1]-a[1])[0]?.[0];
    $("[data-summary]").innerHTML=`个项目 · 最近 52 周<br>本月修改 ${fmt(summary)} 项${best?"，以"+c.safe(best)+"为主。":"。"}`;
    const max=Math.max(1,...model.heat.map(row=>row.count));
    const dateCells=model.heat.length ? model.heat : Array.from({length:364},()=>({count:0,day:""}));
    $("[data-heat]").innerHTML=dateCells.map(row=>{
      const level=row.count?Math.max(1,Math.min(4,Math.ceil(4*Math.log1p(row.count)/Math.log1p(max)))):0;
      return `<i style="background:${palette[level]}" title="${c.safe(row.day)} · ${fmt(row.count)} 项"${row.day&&row.count?` data-day-jump="${row.day}"`:""}></i>`;
    }).join("");
    const months=[...new Set(model.heat.map(row=>row.day.slice(0,7)))];
    $("[data-months]").innerHTML=months.map(key=>`<span>${Number(key.slice(-2))}月</span>`).join("");
  }
  function nameDay(day){
    if(!day)return {heading:"日期未知",detail:""};
    return {heading:c.localDay()===day?"今天":c.localDay(c.moveDay(new Date(),-1))===day?"昨天":Number(day.slice(5,7))+"月"+Number(day.slice(8,10))+"日",
      detail:new Date(day+"T12:00:00").toLocaleDateString("zh-CN",{month:"numeric",day:"numeric",weekday:"short"})};
  }
  function dayNode(record,index){
    const element=document.createElement("section");
    element.className="day";
    element.dataset.day=record.day;
    const date=nameDay(record.day);
    const bars=Object.entries(record.groups).map(([name,n])=>`<i title="${c.safe(name)} · ${n}" style="width:${Math.max(n/record.count*72,3)}px;background:${c.colorOf(name)}"></i>`).join("");
    element.innerHTML=`<div class="dl"><b>${date.heading}</b><small>${date.detail?`${date.detail}<br>`:""}${fmt(record.count)} 项变动</small><div class="bars">${bars}</div></div>
      <div class="flow"><span class="theme-empty">加载中…</span></div>`;
    built.set(index,{element,record,items:[],loaded:false,busy:false,expanded:false});
    dayObserver.observe(element);
    return element;
  }
  function itemCard(item){
    const card=document.createElement("div");
    const media=item.preview&&["图片","视频"].includes(item.category), icon=c.icon(c.iconFor(item));
    if(media){
      card.className="ph";
      card.innerHTML=`<div class="photo theme-thumb">${icon}</div>${item.category==="视频"?`<span class="badge">${c.icon("play")}</span>`:""}
        <p><b>${c.safe(item.name)}</b><span class="tm">${c.safe(item.dateText?.slice(11)||"")}</span></p>`;
      c.bindImage(card.firstElementChild,item);
    }else{
      const color=c.colorOf(c.kindOf(item));
      card.className="chip";
      card.innerHTML=`<div class="ic" style="background:${color}26;color:${color}">${icon}</div><div><b>${c.safe(item.name)}</b>
        <small>${c.safe([item.dateText?.slice(11),item.sizeText||item.category].filter(Boolean).join(" · "))}</small></div>`;
    }
    c.bindEntry(card,item);
    card.classList.toggle("selected",s.selected?.key===item.key);
    return card;
  }
  function loadGroup(group,extend){
    if(!group||group.busy||(!extend&&group.loaded))return;
    group.busy=true;
    const serial=version, replacePreview=extend&&!group.expanded, from=replacePreview?0:group.items.length;
    c.api().daily_entries(c.currentFilter(),group.record.day,from,extend?60:7,!extend&&s.filters.order==="最近修改").then(items=>{
      if(!root.isConnected||!group.element.isConnected||serial!==version)return;
      const flow=group.element.querySelector(".flow");
      if(!group.loaded||replacePreview){flow.replaceChildren();group.items=[];}
      flow.querySelector(".more")?.remove();
      flow.append(...items.map(itemCard));
      group.items.push(...items);
      group.loaded=true;
      group.expanded||=extend;
      if(items.length&&group.items.length<group.record.count){
        const button=document.createElement("button");
        button.type="button";button.className="more clean";
        button.textContent="+"+fmt(group.record.count-group.items.length)+" 项 ›";
        button.onclick=()=>loadGroup(group,true);
        flow.append(button);
      }
      if(!s.selected && group.items.length)c.select(group.items.find(item=>["图片","视频"].includes(item.category)) || group.items[0]);
    }).catch(c.report).finally(()=>{group.busy=false;});
  }
  function append(){
    if(offset>=model.days.length)return;
    const start=offset;
    for(;offset<Math.min(start+6,model.days.length);offset++)dayBox.append(dayNode(model.days[offset],offset));
  }
  function jump(index){
    if(index<0)return;
    if(!built.has(index)){
      dayObserver.disconnect();
      built.clear();dayBox.replaceChildren();offset=index;append();river.scrollTop=0;
    }
    built.get(index)?.element.scrollIntoView({block:"start"});
  }
  function scrub(){
    const months=[...new Set(model.days.map(row=>row.day.slice(0,7)).filter(Boolean))];
    if(!activeMonth)activeMonth=months[0] || "";
    $("[data-scrub]").innerHTML=`<button data-jump-first>今天</button>`+(showOlder?months:months.slice(0,6)).map(key=>
      `<button data-month="${c.safe(key)}" title="${c.safe(key)}" class="${activeMonth===key?"on":""}">${Number(key.slice(-2))}月</button>`).join("")+
      (months.length>6?`<button data-older>${showOlder?"收起":"更早"}</button>`:"")+"<i></i>";
  }
  function update(reset=false){
    if(!s.data?.ready)return;
    const key=JSON.stringify(c.currentFilter());
    if(!reset&&signature===key)return;
    signature=key;
    const serial=++version;
    c.api().chronology(c.currentFilter()).then(value=>{
      if(!root.isConnected||version!==serial)return;
      model=value;offset=0;activeMonth="";built.clear();
      dayObserver.disconnect();
      dayBox.replaceChildren();
      river.scrollTop=0;
      heat();scrub();append();
      if(!model.days.length)dayBox.innerHTML='<p class="theme-empty">没有符合条件的项目</p>';
      $("[data-progress]").dataset.idle=fmt(s.result?.count)+" 项 · Everything";
      c.stripe(root);
    }).catch(c.report);
  }
  function selection(){
    const item=s.selected, pop=$("[data-selection]");
    pop.hidden=!item;
    for(const card of root.querySelectorAll("[data-item]"))card.classList.toggle("selected",card.dataset.item===item?.key);
    if(!item)return;
    pop.innerHTML=`<div class="float-image theme-thumb">${c.icon(c.iconFor(item))}</div><div class="label"><b class="theme-meta">${c.safe(item.name)}</b>
      <small class="theme-meta" style="display:block" title="${c.safe(item.path)}">${c.safe(item.sizeText || item.category)} · ${c.safe(item.target||item.path)}</small></div><div class="a">
      <button data-action="open" title="打开" aria-label="打开"><span>${c.icon("external")}</span></button>
      <button data-action="locate" title="定位" aria-label="定位" ${item.locatable?"":"disabled"}><span>${c.icon("folder")}</span></button>
      <button data-action="copy" title="复制路径" aria-label="复制路径"><span>${c.icon("copy")}</span></button></div>`;
    c.bindImage(pop.firstElementChild,item,{always:true});
  }
  observer=new IntersectionObserver(entries=>{if(entries.some(hit=>hit.isIntersecting))append();},{root:river,rootMargin:"120px"});
  observer.observe($("[data-sentinel]"));
  dayObserver=new IntersectionObserver(entries=>{
    for(const hit of entries){
      if(!hit.isIntersecting)continue;
      dayObserver.unobserve(hit.target);
      const group=[...built.values()].find(item=>item.element===hit.target);
      loadGroup(group,false);
    }
  },{root:river,rootMargin:"170px"});
  river.addEventListener("scroll",()=>{if(river.scrollHeight-river.scrollTop-river.clientHeight<180)append();},{passive:true});
  root.addEventListener("click",event=>{
    const button=event.target.closest("[data-type],[data-month],[data-jump-first],[data-day-jump],[data-older]");
    if(!button)return;
    if(button.dataset.type){
      const hidden=new Set(f.hidden||[]);
      const name=button.dataset.type;
      if(hidden.has(name))hidden.delete(name);else hidden.add(name);
      f.hidden=[...hidden];controls();c.request();
    }else if(button.hasAttribute("data-older")){showOlder=!showOlder;scrub();}
    else if(button.dataset.month){
      activeMonth=button.dataset.month;scrub();
      jump(model.days.findIndex(row=>row.day.startsWith(activeMonth)));
    }else if(button.dataset.dayJump)jump(model.days.findIndex(row=>row.day===button.dataset.dayJump));
    else jump(0);
  });
  $("[data-category]").onchange=e=>c.choose(...e.target.value.split("|"));
  $("[data-format]").onchange=e=>{s.filters.extension=e.target.value;c.request();};
  $("[data-order]").onchange=e=>{s.filters.order=e.target.value;c.request();};
  $("[data-range]").onchange=e=>c.range(e.target.value);
  const input=$("[data-search]");
  input.value=s.filters.text;input.oninput=()=>c.search(input.value);
  root.addEventListener("keydown",e=>{
    if(!e.target.matches("input,select") && ["ArrowUp","ArrowDown","ArrowLeft","ArrowRight"].includes(e.key)){
      e.preventDefault();c.focusEntry(e.key==="ArrowUp"||e.key==="ArrowLeft"?-1:1,river);
    }
  });
  function event(name){
    if(name==="selection"){selection();return;}
    if(name==="summary"||name==="page"){controls();update(name==="summary");}
  }
  controls();heat();selection();update();
  return {event,unmount(){version++;observer.disconnect();dayObserver.disconnect();}};
});
