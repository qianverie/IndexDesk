window.themeHost.register("atlas",(root,c)=>{
  const s=c.state, f=c.viewFilters(), $=selector=>root.querySelector(selector);
  const fmt=n=>Number(n||0).toLocaleString("zh-CN");
  const labels={type:"类型",folder:"文件夹",files:"文件"};
  let level=f.folder||s.filters.text?"files":(s.view.kind?"folder":"type"), metric="size", zoom=1;
  let ranked=true;
  f.typeFirst=Boolean(s.filters.text);
  let version=0, signature="", data=[], overview=[], insights=null, hovered=null, schedule=0;
  const folderCount=100;
  const weight=item=>metric==="size"?(item.size||0):item.count;
  root.innerHTML=`<header class="top"><div class="logo">${c.icon("grid")}</div><div class="crumb" data-crumbs></div>
    <div class="seg"><button data-metric="size"><span>按大小</span></button><button data-metric="count"><span>按数量</span></button></div><div class="sp"></div>
    <label class="search">${c.icon("search")}<input data-search type="search" class="soft-input" aria-label="搜索版图" placeholder="在版图中定位…"></label>
    <details class="atlas-filters"><summary class="ib tool" title="分类、格式和排序" aria-label="分类、格式和排序">${c.icon("filter")}</summary>
      <div class="drop"><select data-category aria-label="分类"></select><select data-format aria-label="格式"></select><select data-order aria-label="排序"></select></div></details>
    <button class="ib" data-action="refresh">${c.icon("refresh")}<span>重新扫描</span></button>
    <button class="ib tool" data-action="export" title="导出" aria-label="导出">${c.icon("download")}</button>
    <button class="ib tool" data-action="theme" title="切换主题" aria-label="切换主题">${c.icon("grid")}</button>
    <button class="ib tool" data-action="settings" title="设置" aria-label="设置">${c.icon("settings")}</button></header>
    <section class="stage"><div class="map-viewport"><div class="map"></div></div><aside class="side">
      <h4>文件库总量</h4><div class="big" data-total></div><div class="stack" data-stack></div><div class="leg" data-legend></div>
      <h4 style="margin-top:6px">悬停 / 选中</h4><div class="card" data-detail></div><div class="ins" data-insights></div></aside></section>
    <footer class="foot"><span class="help">Ctrl + 滚轮缩放 · 单击下钻 · 双击打开 · 右键更多</span>
      <span data-progress class="theme-status"></span><div class="sp"></div><button class="clean" data-nonzero hidden>查看未知大小项目</button>
      <div class="lvl">${Object.entries(labels).map(([key,label])=>`<button data-level="${key}"><span>${label}</span></button>`).join("")}</div>
      <label class="zoom">缩放<input type="range" min="1" max="2.5" step=".1" value="1" aria-label="缩放"></label></footer>`;
  const viewport=$(".map-viewport"), map=$(".map");
  const searching=()=>level==="files" && Boolean(s.filters.text);
  const pathTail=path=>path==="__virtual__"?"Windows 管理的应用":path.split("\\").filter(Boolean).slice(-2).join("\\");
  const groupColor=item=>c.colorOf(item.category || (level==="type"?item.name:s.view.category||s.view.kind) || "图片");
  function controls(){
    const categories={"":"全部内容","文件|":"所有文件","应用|":"所有应用"};
    for(const group of s.data?.groups||[])categories[group.kind+"|"+group.name]=group.name;
    c.opts(root,"[data-category]",categories,s.view.kind?s.view.kind+"|"+s.view.category:"");
    c.opts(root,"[data-format]",c.formatChoices(),s.filters.extension);
    const orders={"最近修改":"最近修改","名称 A–Z":"名称 A–Z","从大到小":"从大到小"};
    c.opts(root,"[data-order]",searching()?{"相关度":"相关度",...orders}:orders,searching()&&ranked?"相关度":s.filters.order);
    $(".seg").hidden=searching();
    $("[data-crumbs]").innerHTML=`<button class="clean crumb-item" data-level="type"><b>本机磁盘 ${c.safe(s.data?.roots||"")}</b></button>
      <span class="sep">›</span><button class="clean crumb-item" data-level="type">全部内容</button>`+
      (s.view.kind?`<span class="sep">›</span><button class="clean crumb-item" data-level="folder" style="color:#4cc2ff">${c.safe(s.view.category||s.view.kind)}</button>`:"")+
      (f.folder?`<span class="sep">›</span><span class="crumb-item" title="${c.safe(f.folder)}">${c.safe(pathTail(f.folder))}</span>`:"");
    root.querySelectorAll(".seg [data-metric]").forEach(el=>el.firstElementChild.classList.toggle("on",el.dataset.metric===metric));
    root.querySelectorAll(".lvl [data-level]").forEach(el=>el.firstElementChild.classList.toggle("on",el.dataset.level===level));
    $("[data-nonzero]").hidden=searching() || metric!=="size" || !data.some(item=>!item.size);
    $("[data-progress]").dataset.idle=fmt(s.result?.count ?? c.total())+" 项 · Everything";
  }
  function squarify(items,width,height){
    const sorted=items.map(item=>({item,value:weight(item)})).filter(cell=>cell.value>0).sort((a,b)=>b.value-a.value);
    const total=sorted.reduce((sum,cell)=>sum+cell.value,0);
    for(const cell of sorted)cell.area=width*height*cell.value/total;
    const output=[];
    let x=0,y=0,w=width,h=height,row=[],index=0;
    const worst=(cells,side)=>{
      if(!cells.length||side<=0)return Infinity;
      const sizes=cells.map(cell=>cell.area), sum=sizes.reduce((a,b)=>a+b,0), square=side*side;
      return Math.max(square*Math.max(...sizes)/(sum*sum),sum*sum/(square*Math.min(...sizes)));
    };
    function place(){
      const area=row.reduce((sum,cell)=>sum+cell.area,0);
      if(w>=h){
        const span=area/h;
        let top=y;
        for(const cell of row){const tall=cell.area/span;output.push({item:cell.item,x,y:top,w:span,h:tall});top+=tall;}
        x+=span;w-=span;
      }else{
        const span=area/w;
        let left=x;
        for(const cell of row){const wide=cell.area/span;output.push({item:cell.item,x:left,y,w:wide,h:span});left+=wide;}
        y+=span;h-=span;
      }
      row=[];
    }
    while(index<sorted.length && w>0 && h>0){
      const next=sorted[index], side=Math.min(w,h);
      if(!row.length || worst([...row,next],side)<=worst(row,side)){row.push(next);index++;}
      else place();
    }
    if(row.length)place();
    return output;
  }
  function geometry(element,rect,margin=2,left=0,top=0){
    Object.assign(element.style,{left:(rect.x+margin+left)+"px",top:(rect.y+margin+top)+"px",
      width:Math.max(1,rect.w-2*margin)+"px",height:Math.max(1,rect.h-2*margin)+"px"});
  }
  function mosaic(samples,limit=4){
    const atlas=document.createElement("div");
    atlas.className="mosaic";
    for(const item of samples.slice(0,limit)){
      const tile=document.createElement("i");
      atlas.append(tile);
      c.bindImage(tile,item,{coverOnly:true});
    }
    if(atlas.children.length===1)atlas.style.gridTemplateColumns="1fr";
    return atlas;
  }
  function folderCells(parent,item){
    if(!item.folders?.length)return;
    for(const cell of squarify(item.folders,parent.clientWidth,parent.clientHeight)){
      const button=document.createElement("button");
      button.type="button";button.className="folder-cell";
      geometry(button,cell,1.5);
      const item=cell.item;
      button.title=pathTail(item.name)+" · "+fmt(item.count)+" 项 · "+c.sizeText(item.size);
      if(item.samples?.length)button.append(mosaic(item.samples));
      if(cell.w>75&&cell.h>38)button.insertAdjacentHTML("beforeend",`<span class="label"><b>${c.safe(pathTail(item.name))}</b><small>${c.sizeText(item.size)} · ${fmt(item.count)}</small></span>`);
      button.addEventListener("click",event=>{event.stopPropagation();drillFolder(item,"图片");});
      button.addEventListener("mouseenter",()=>{hovered={...item,folderNode:true};detail();});
      parent.append(button);
    }
  }
  function tile(rect){
    const item=rect.item, file=item.entry, nested=level==="type"&&item.name==="图片"&&item.folders?.length&&rect.w>170&&rect.h>180;
    const element=document.createElement(nested?"div":"button");
    if(!nested)element.type="button";
    const media=Boolean((item.samples?.length || file?.preview) && (rect.w>85&&rect.h>65));
    const color=groupColor(item);
    element.dataset.node="true";
    element.dataset.type=item.category||item.name;
    element.className="b"+(media||nested?" media-tile":"")+(nested?" nested":"")+
      (rect.w<67||rect.h<26?" tiny":rect.h<66||rect.w<115?" short":"");
    element.style.setProperty("--c",color);
    geometry(element,rect,2,12,12);
    const label=level==="folder"?pathTail(item.name):item.name;
    const value=metric==="size"?c.sizeText(item.size):fmt(item.count)+" 项";
    const [amount,unit]=value.split(" ");
    const metricText=amount+(unit?`<small>${unit}</small>`:"");
    element.title=label+" · "+fmt(item.count)+" 项 · "+c.sizeText(item.size);
    const icon=c.icon(file?c.iconFor(file):level==="folder"?"folder":typeStyle[item.name]?.[0]||"apps");
    if(nested){
      element.innerHTML=`<button class="h clean" type="button">${icon}<span>${c.safe(label)} · ${value}</span><small>${fmt(item.count)} 项</small></button><div class="nested-map"></div>`;
      element.firstElementChild.onclick=()=>drillType(item);
    }else{
      const heading=`<div class="h">${icon}<span>${c.safe(label)}</span></div>`;
      const footer=`<div><div class="v">${metricText}</div><div class="n">${fmt(item.count)} 项</div></div>`;
      const list=item.highlights?.length&&rect.w>170&&rect.h>145?`<div class="list">${item.highlights.map(i=>`<div class="theme-meta">${c.safe(i.name)} · ${c.safe(i.sizeText)}</div>`).join("")}
        <div>+${fmt(Math.max(0,item.count-item.highlights.length))} 项</div></div>`:"";
      element.innerHTML=media&&item.name==="视频"?`<div class="video-label">${heading}${footer}</div>`:heading+list+footer;
      if(media)element.prepend(mosaic(file?[file]:item.samples));
    }
    if(file)c.bindEntry(element,file,{singleClick:file.kind==="应用",selectOnFocus:true});
    else if(!nested)element.addEventListener("click",()=>level==="type"?drillType(item):drillFolder(item));
    element.addEventListener("mouseenter",()=>{hovered=item;detail();});
    element.addEventListener("focusin",()=>{hovered=item;detail();});
    return [element, nested?item:null];
  }
  function resultTile(item){
    const entry=item.entry,button=document.createElement("button");
    button.type="button";button.className="map-result";
    button.innerHTML=`<span class="result-icon">${c.icon(c.iconFor(entry))}</span><span class="h"><span>${c.safe(entry.name)}</span></span><small>${c.safe(entry.kind==="应用"?"应用":c.kindOf(entry))}</small>`;
    c.bindImage(button.firstElementChild,entry,{natural:true});
    c.bindEntry(button,entry,{singleClick:entry.kind==="应用",selectOnFocus:true});
    button.classList.toggle("active",s.selected?.key===entry.key);
    button.onmouseenter=()=>{hovered=item;detail();};
    return button;
  }
  function draw(){
    if(!viewport.clientWidth||!viewport.clientHeight)return;
    const grid=searching();
    map.classList.toggle("search-map",grid);
    if(grid){
      map.style.width="";map.style.height="";
      map.style.setProperty("--result-width",Math.round(112*zoom)+"px");
      const cards=map.children;
      if(!cards.length || !cards[0].matches(".map-result") || cards.length>data.length ||
         Array.from(cards).some((card,i)=>card.dataset.item!==data[i].entry.key))map.replaceChildren();
      if(!data.length)map.innerHTML='<p class="theme-empty">没有符合条件的项目</p>';
      else for(let i=cards.length;i<data.length;i++)map.append(resultTile(data[i]));
      controls();c.stripe(root);return;
    }
    const width=viewport.clientWidth*zoom,height=viewport.clientHeight*zoom;
    const entries=data, size=level==="files"?60:folderCount;
    const bands=Math.max(1,Math.ceil(entries.length/size));
    map.style.width=width+"px";map.style.height=(height*bands)+"px";
    map.replaceChildren();
    const rects=[];
    for(let i=0;i<bands;i++) {
      for(const rect of squarify(entries.slice(i*size,(i+1)*size),Math.max(1,width-24),Math.max(1,height-24))) {
        rect.y+=i*height;rects.push(rect);
      }
    }
    if(!rects.length){
      map.innerHTML=`<p class="theme-empty">${entries.length?"这些项目没有已知大小，可切换到按数量。":"没有符合条件的项目"}</p>`;
    }
    for(const rect of rects){
      const [element,nested]=tile(rect);map.append(element);
      if(nested)folderCells(element.querySelector(".nested-map"),nested);
      if(s.selected&&element.dataset.item===s.selected.key)element.classList.add("active");
    }
    controls();c.stripe(root);
  }
  function settle(){
    cancelAnimationFrame(schedule);
    schedule=requestAnimationFrame(draw);
  }
  function totals(){
    const n=overview.reduce((sum,item)=>sum+item.count,0), byte=overview.reduce((sum,item)=>sum+(item.size||0),0);
    const [value,unit]=c.sizeText(byte).split(" ");
    $("[data-total]").innerHTML=`${value}<small>${unit} · ${fmt(n)} 项</small>`;
    $("[data-stack]").innerHTML=overview.filter(i=>weight(i)).map(i=>`<i style="flex:${weight(i)};background:${c.colorOf(i.name)}"></i>`).join("");
    $("[data-legend]").innerHTML=overview.map((item,i)=>`<div><button type="button" class="legend-line" data-legend-node="${i}">
      <i style="background:${c.colorOf(item.name)}"></i>${c.safe(item.name)}<span>${item.size?c.sizeText(item.size)+" · ":""}${fmt(item.count)} 项</span></button></div>`).join("");
  }
  function detail(){
    const target=hovered || data[0];
    const item=target?.entry || (!hovered&&s.selected) || null;
    const panel=$("[data-detail]");
    if(!target&&!item){panel.textContent="选择文件或文件夹";return;}
    const sample=item||target?.samples?.[0];
    const name=item?.name || (level==="folder"||target.folderNode?pathTail(target.name):target.name);
    const description=item?[item.sizeText,item.dateText,item.path].filter(Boolean).join(" · "):
      [fmt(target.count)+" 项",c.sizeText(target.size),target.modified].filter(Boolean).join(" · ");
    panel.innerHTML=`<div class="t theme-thumb">${c.icon(sample?c.iconFor(sample):"folder")}</div>
      <b class="theme-meta" title="${c.safe(name)}">${c.safe(name)}</b><small class="theme-meta" style="display:block" title="${c.safe(description)}">${c.safe(description)}</small>`+
      (item?`<div class="acts">
        <button data-selected-action="open_item"><span>${c.icon("external")}打开</span></button>
        <button data-selected-action="locate" ${item.locatable?"":"disabled"}><span>${c.icon("folder")}定位</span></button>
        ${item.kind==="文件" ? '<button data-owners><span>'+c.icon("grid")+"关联项目</span></button>" : ""}
        ${item.kind==="文件" && item.locatable ? '<button data-assign-file><span>归入项目</span></button>' : ""}
        <button data-selected-action="copy_path"><span>${c.icon("copy")}复制</span></button></div>`:
      '<div class="acts"><button data-drill><span>展开分布 ›</span></button></div>');
    if(sample)c.bindImage(panel.firstElementChild,sample,{always:true});
    panel.querySelector("[data-owners]")?.addEventListener("click",()=>window.openProjects(null,item.path));
    panel.querySelector("[data-assign-file]")?.addEventListener("click",()=>window.projectView.attachFile(root,c,item));
    panel.querySelectorAll("[data-selected-action]").forEach(button=>button.onclick=()=>c.act(button.dataset.selectedAction,item));
    panel.querySelector("[data-drill]")?.addEventListener("click",()=>
      target.folderNode?drillFolder(target,"图片"):level==="type"?drillType(target):drillFolder(target));
  }
  function hints(){
    const box=$("[data-insights]");
    if(!insights)return;
    const largest=insights.largest?.[0], old=insights.older?.[0], duplicate=insights.duplicates?.[0];
    const rows=[largest&&[largest,"较大的文件 · "+largest.sizeText],
      old&&[old,"超过 180 天未修改的大文件"],duplicate&&duplicate.items[0]&&
      [duplicate.items[0],"疑似重复 · "+duplicate.count+" 个同名同大小文件"]].filter(Boolean);
    box.innerHTML=rows.map(([item,label],index)=>`<div>${c.safe(label)} <button data-insight="${index}" title="定位 ${c.safe(item.path)}">${c.safe(item.name)}</button></div>`).join("");
    box.querySelectorAll("[data-insight]").forEach((button,i)=>button.onclick=()=>c.act("locate",rows[i][0]));
  }
  function refresh(force=false){
    if(!s.data?.ready)return;
    const values=c.currentFilter(), key=JSON.stringify([level,values]);
    if(!force&&key===signature){if(level==="files")files();return;}
    signature=key;viewport.scrollTop=0;
    const serial=++version;
    if(level==="files") files();
    const tasks=[level==="files"?Promise.resolve(null):c.api().breakdown(level,values)];
    if(level!=="type"){
      const {folder,...rest}=values;
      tasks.push(c.api().breakdown("type",rest));
    }
    Promise.all(tasks).then(([records,summary])=>{
      if(!root.isConnected||serial!==version)return;
      if(records){
        data=records;
        hovered=null;

      }
      overview=summary || records || overview;
      totals();detail();settle();
    }).catch(c.report);
  }
  function files(){
    data=(s.items||[]).map(item=>({name:item.name,count:1,size:item.size,modified:item.dateText,entry:item,category:c.kindOf(item)}));
    hovered=null;detail();settle();
  }
  function prepareLevel(next){
    level=next;
    signature="";
    version++;
    hovered=null;
    data=[];
    map.replaceChildren();
    controls();
  }
  function drillType(item){
    f.folder="";
    prepareLevel("folder");
    if(item.name==="应用")c.choose("应用");else c.choose("文件",item.name);
  }
  function drillFolder(item,category){
    f.folder=item.name;
    prepareLevel("files");
    if(category && s.view.category!==category)c.choose("文件",category);else c.request();
  }
  function levelTo(next){
    prepareLevel(next);
    if(next==="type"){f.folder="";c.choose();}
    else if(next==="folder"){f.folder="";c.request();}
    else c.request();
  }
  const resize=new ResizeObserver(settle);resize.observe(viewport);
  root.addEventListener("click",event=>{
    const hit=event.target.closest("[data-level],[data-metric],[data-legend-node],[data-nonzero]");
    if(!hit)return;
    if(hit.dataset.level)levelTo(hit.dataset.level);
    else if(hit.dataset.metric||hit.hasAttribute("data-nonzero")){
      metric=hit.dataset.metric||"count";totals();settle();
    }
    else if(hit.hasAttribute("data-legend-node"))drillType(overview[Number(hit.dataset.legendNode)]);
  });
  $("[data-category]").onchange=e=>{const next=f.folder?"files":"folder";f.folder="";prepareLevel(next);c.choose(...e.target.value.split("|"));};
  $("[data-format]").onchange=e=>{s.filters.extension=e.target.value;prepareLevel("files");c.request();};
  $("[data-order]").onchange=e=>{
    ranked=e.target.value==="相关度";f.typeFirst=ranked && Boolean(s.filters.text);
    s.filters.order=ranked?"最近修改":e.target.value;prepareLevel("files");c.request();
  };
  const zoomer=$("input[type=range]");
  zoomer.oninput=()=>{zoom=Number(zoomer.value);settle();};
  viewport.addEventListener("wheel",e=>{
    if(!e.ctrlKey)return;
    e.preventDefault();
    zoom=Math.min(2.5,Math.max(1,Math.round((zoom+(e.deltaY<0?.1:-.1))*10)/10));
    zoomer.value=zoom;settle();
  },{passive:false});
  const input=$("[data-search]");
  input.value=s.filters.text;input.oninput=()=>{
    if(level!=="files")prepareLevel("files");
    f.typeFirst=ranked && Boolean(input.value.trim());c.search(input.value);
  };
  root.addEventListener("keydown",e=>{
    if(e.defaultPrevented || e.isComposing || e.keyCode===229 || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey)return;
    if(e.target===input && e.key==="Enter"){
      e.preventDefault();
      if(!e.repeat)c.firstSearchMatch(input).then(item=>item && c.act("open_item",item)).catch(c.report);
      return;
    }
    if(e.target===input && e.key==="ArrowDown" && s.querySignature===JSON.stringify(c.currentFilter())){
      const item=map.querySelector(".map-result");if(item){e.preventDefault();item.focus();}return;
    }
    if(e.target.matches("input,select")||!["ArrowUp","ArrowDown","ArrowRight","ArrowLeft"].includes(e.key))return;
    e.preventDefault();
    if(level==="files"){c.focusEntry(["ArrowLeft","ArrowUp"].includes(e.key)?-1:1,map);return;}
    const nodes=[...map.querySelectorAll("button[data-node],.nested>.h,.folder-cell")];
    const index=nodes.indexOf(root.getRootNode().activeElement), delta=["ArrowLeft","ArrowUp"].includes(e.key)?-1:1;
    nodes[Math.max(0,Math.min(nodes.length-1,index+delta))]?.focus();
  });
  function event(name){
    if(name==="selection"){
      if(s.selected)hovered=data.find(item=>item.entry?.key===s.selected.key)||{entry:s.selected};
      for(const item of map.querySelectorAll("[data-item]"))item.classList.toggle("active",item.dataset.item===s.selected?.key);
      detail();return;
    }
    if(name==="summary"||name==="page"){controls();refresh(name==="summary");}
    if(name==="summary")c.api().insights().then(value=>{if(root.isConnected){insights=value;hints();}}).catch(c.report);
  }
  controls();detail();refresh();
  if(s.data?.ready)c.api().insights().then(value=>{if(root.isConnected){insights=value;hints();}}).catch(c.report);
  return {event,streamBox:()=>level==="files" && viewport,extend:files,unmount(){delete f.typeFirst;version++;resize.disconnect();cancelAnimationFrame(schedule);}};
});
