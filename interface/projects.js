(() => {
  const dialog = id("projects-dialog");
  const content = dialog.querySelector(".project-content");
  const controls = new Map(Array.from(content.querySelectorAll("[id]"),el => [el.id,el]));
  const get = key => controls.get(key);
  const grid = get("projects-grid");
  const search = get("projects-search");
  const details = get("projects-details");
  const tools = get("projects-tools");
  const statusLabel = get("projects-status");
  const scan = get("projects-scan");
  const kinds = get("projects-kinds");
  const review = get("projects-review");
  const reviewButton = name => get("projects-review-"+name);
  let pending = null, receipt = null, reviewing = false, reviewBusy = false, updateTicket = 0;
  let readyCount=0, deferredCount=0, inDeferred=false, afterPosition=0;
  let scope="auto", queueInfo=null, undoContext=null;
  const preview = get("project-preview");
  const previewBody = get("project-preview-body");
  const video = /\.(?:mp4|mov|mkv|webm|wmv|avi|flv|m4v|mpe?g|m2ts|3gp|rmvb|vob)$/i;
  const audio = /\.(?:mp3|amr|wav|flac|m4a|aac|ogg|opus|wma|aiff?|ape|midi?)$/i;
  const previewable = path => video.test(path) || audio.test(path) || /\.(?:png|jpe?g|webp|gif|bmp|tiff?|svg|heic|avif|psd)$/i.test(path);
  const explanations = {
    "手动项目":"这里收集了你归入的素材。",
    "资料包":"一份本地文档和它引用的资料。",
    "模型资源包":"一份模型和它声明的材质、贴图等依赖。",
    "交付包":"按本地 SHA-256 清单核对交付文件，内容有变化的文件会单独提示。",
    "候选项目":"根据工程文件或跨目录的文件线索发现。",
    "代码项目":"根据仓库元数据或构建清单识别。",
    "创作项目":"根据作品版本、配套记录或素材内容识别。展开文件可查看依据。",
  };
  let kind = "", previewGeneration = 0;
  const justExcluded = new Map();
  let undoNotice;
  function clearMemberUndo(){
    justExcluded.clear();
    undoNotice?.remove();
    undoNotice=null;
  }
  let projects = [], current = null, revision = -1, session = 0, poll, inline, bindLaunchPin;
  let listOrigin = null, returningCard = null;
  const visible = () => Boolean(inline?.isConnected || dialog.open);
  function coverSymbol(cover, kind, icon) {
    if (!inline?.classList.contains("bento-projects")) {
      cover.append(glyph(icon));
      return;
    }
    cover.classList.add("bento-cover");
    cover.dataset.coverKind = kind;
    const symbol = picture(node("span","bento-cover-symbol"),icon);
    symbol.setAttribute("aria-hidden","true");
    cover.append(symbol);
  }
  const scrollTop = () => { (inline || dialog).scrollTop = 0; };
  const format = new Intl.NumberFormat("zh-CN");
  const basename = path => path.split("\\").at(-1);
  const projectCovers = new WeakMap();
  const coverObserver = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      const project = projectCovers.get(entry.target);
      coverObserver.unobserve(entry.target);
      if (!project) continue;
      api().project_cover(project.id, project.cover.toLowerCase()).then(source => {
        if (!source || !entry.target.isConnected) return;
        const image = node("img");
        image.alt = "";
        image.src = source;
        entry.target.replaceChildren(image);
        entry.target.classList.add("has-image");
      }).catch(() => {});
    }
  }, {rootMargin: "60px"});

  const thumbnails = new WeakMap();
  const imageObserver = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      imageObserver.unobserve(entry.target);
      const asset = thumbnails.get(entry.target);
      api().project_image(asset.project.id,asset.item.key,false).then(source => {
        if (!source || !entry.target.isConnected) return;
        const image = node("img");
        image.alt = "";
        image.src = source;
        entry.target.replaceChildren(image);
        entry.target.classList.add("has-image");
      }).catch(() => {});
    }
  }, {rootMargin:"120px"});

  let saveVisit=Promise.resolve();
  function remember(project,key="") {
    saveVisit=saveVisit.then(()=>api().remember_project(project.id,key)).catch(error=>report(error));
  }

  let disposePlayer, previewOrigin, backToComparison, refreshPreviewMembers=false;
  function compareButton(project,item){
    const movie=video.test(item.path);
    const button=node("button","button quiet",movie?"分段对照视频":"对照两张图");
    button.type="button";
    button.dataset.comparePicture="";
    button.addEventListener("click",async()=>{
      disposePlayer?.();disposePlayer=null;
      previewOrigin=button;
      const generation=++previewGeneration;
      get("project-preview-title").textContent=movie?"对照项目原片":"对照项目原图";
      previewBody.replaceChildren(node("p",null,movie?"正在读取两段视频的对照画面…":"正在读取两份图片…"));
      preview.showModal();
      try{
        const result=await api().compare_project_pictures(project.id,item.key);
        if(!preview.open || generation!==previewGeneration)return;
        const pair=node("div","project-picture-pair");
        const cuts=[];
        let openOriginal,selected=2;
        for(const [i,image] of (result.videos || result.images).entries()){
          const card=node("figure");
          const caption=node("figcaption");
          const label=movie?(i===0?"待归类视频":"项目原片"):(i===0?"待归类图片":"项目原图");
          caption.append(node("strong",null,label),node("span",null,image.name+" · "+image.size));
          const location=node("details","project-evidence");
          location.append(node("summary",null,"文件位置"),node("small",null,image.path));
          caption.append(location);
          const img=node("img");
          img.alt=label+" "+image.name;
          if(movie){
            const stamp=node("small");
            caption.append(stamp);
            cuts.push(index=>{
              const frame=image.frames[index];
              img.src=frame.src;
              stamp.textContent="播放位置 "+frame.time.toFixed(2)+" 秒";
            });
            if(i===1){
              openOriginal=node("button","button quiet","查看此处原片");
              openOriginal.type="button";
              openOriginal.dataset.playOriginal="";
              caption.append(openOriginal);
              openOriginal.onclick=()=>{
                const saved=[...previewBody.childNodes];
                const at=image.frames[selected].time;
                get("project-preview-title").textContent=image.name;
                disposePlayer=mountProjectPlayer(previewBody,project,{key:image.key},true,at);
                const back=node("button","button quiet","返回画面对照");
                back.type="button";back.dataset.backToComparison="";
                backToComparison=()=>{
                  disposePlayer?.();disposePlayer=null;backToComparison=null;
                  get("project-preview-title").textContent="对照项目原片";
                  previewBody.replaceChildren(...saved);
                  openOriginal.focus({preventScroll:true});
                };
                back.onclick=backToComparison;previewBody.prepend(back);back.focus({preventScroll:true});
              };
            }
          }else img.src=image.src;
          card.append(caption,img);
          pair.append(card);
        }
        previewBody.replaceChildren(pair);
        if(movie){
          const positions=node("div","project-video-positions");
          positions.setAttribute("role","group");
          positions.setAttribute("aria-label","对照位置");
          const select=index=>{
            selected=index;
            for(const render of cuts)render(index);
            [...positions.children].forEach((el,i)=>el.setAttribute("aria-pressed",String(index===i)));
          };
          ["片头","前段","中段","后段","片尾"].forEach((label,index)=>{
            const control=node("button","button quiet",label);
            control.type="button";control.dataset.videoStep=String(index);
            control.onclick=()=>select(index);positions.append(control);
          });
          previewBody.prepend(positions);
          if(result.edit){
            const start=result.edit.start.toFixed(2);
            const region=result.edit.mask==="完整画面"?"":"，比对时避开"+result.edit.mask+"区域";
            const detail=result.edit.rate===null?"这些片段在原片中分布于不同位置，可逐段查看对应画面":"从原片约 "+start+" 秒处开始";
            const speed=result.edit.rate && Math.abs(result.edit.rate-1)>.04?"，约为原片的 "+Number(result.edit.rate.toFixed(2))+" 倍速":"";
            const crop=result.edit.cropped?"，按剪辑保留的画面区域比对":"";
            previewBody.prepend(node("p","dialog-note",detail+speed+crop+region+"。"));
          }
          select(2);
        }
        if(result.samePixels)previewBody.prepend(node("p","dialog-note","两张图的尺寸和完整像素一致。"));
      }catch(error){if(preview.open && generation===previewGeneration)previewBody.textContent=error.message || String(error);}
    });
    return button;
  }
  async function showImage(project,item,origin) {
    remember(project,item.key);
    disposePlayer?.();disposePlayer=null;
    previewOrigin=origin;
    const generation = ++previewGeneration;
    get("project-preview-title").textContent = basename(item.path);
    previewBody.replaceChildren(node("p",null,"正在加载预览…"));
    preview.showModal();
    if(video.test(item.path) || audio.test(item.path)){
      disposePlayer=mountProjectPlayer(previewBody,project,item,video.test(item.path));
      return;
    }
    try {
      const source = await api().project_image(project.id,item.key,true);
      if (!preview.open || generation !== previewGeneration) return;
      if (!source) {
        previewBody.replaceChildren(node("p",null,"暂时无法预览，可以定位原文件。"));
        return;
      }
      const image = node("img");
      image.alt = basename(item.path);
      image.src = source;
      previewBody.replaceChildren(image);
    } catch (error) {
      if (preview.open && generation === previewGeneration) previewBody.textContent = error.message || String(error);
    }
  }
  get("project-preview-close").onclick = () => preview.close();
  preview.addEventListener("cancel",event=>{
    if(backToComparison){event.preventDefault();backToComparison();}
  });
  preview.addEventListener("close",() => {
    if(preview.open)return;
    previewGeneration++;
    disposePlayer?.();disposePlayer=null;backToComparison=null;
    previewBody.replaceChildren();
    if(visible() && previewOrigin?.isConnected)previewOrigin.focus({preventScroll:true});
    previewOrigin=null;
    if(refreshPreviewMembers && visible() && current)loadMembers();
    refreshPreviewMembers=false;
  });

  function renderKinds() {
    const entries = [["","全部"],["候选项目","项目候选"],["代码项目","代码项目"],["资料包","资料包"],["模型资源包","模型资源包"]];
    for (const name of ["创作项目","交付包","手动项目"]) {
      if (projects.some(project=>project.kind===name)) entries.push([name,name]);
    }
    kinds.replaceChildren(...entries.map(([value,label]) => {
      const count = value ? projects.filter(project => project.kind === value).length : projects.length;
      const button = node("button","project-filter",label+" "+format.format(count));
      button.type = "button";
      button.setAttribute("aria-pressed",String(kind===value));
      button.onclick = () => {
        if (kind===value) return;
        returningCard=null;
        kind=value;
        renderGrid();
        kinds.querySelector('[aria-pressed="true"]').focus();
      };
      return button;
    }));
  }

  let memberHits = [], searchTimer, searchRevision = 0;
  function findMembers() {
    clearTimeout(searchTimer);
    const ticket = ++searchRevision;
    const query = search.value.trim();
    memberHits = [];
    renderGrid();
    if (!query) return;
    searchTimer = setTimeout(async () => {
      try {
        const hits = await api().search_projects(query,true);
        if (ticket !== searchRevision || !visible()) return;
        memberHits = hits;
        renderGrid();
      } catch(error) { if (ticket === searchRevision && visible()) report(error); }
    },120);
  }
  const renderGrid=renderAfterPointerRelease(grid,drawGrid,()=>visible() && !current && !reviewing);
  function drawGrid() {
    const scroller=inline || dialog;
    const focused=grid.getRootNode().activeElement?.closest(".project-card");
    const restore=returningCard || (focused && {id:focused.dataset.projectId,scroll:scroller.scrollTop});
    coverObserver.disconnect();
    const query = search.value.trim().toLowerCase();
    renderKinds();
    const known = new Map(projects.map(project => [project.id,project]));
    const ranked = new Map(memberHits.map(hit => [hit.id,{...known.get(hit.id),...hit}]));
    const local = projects.filter(project => !ranked.has(project.id) &&
      `${project.title} ${project.anchor} ${project.kind}`.toLowerCase().includes(query));
    const matches = [...ranked.values(),...local].filter(project => !kind || project.kind === kind);
    grid.replaceChildren(...matches.map(project => {
      const card = node("button", "project-card");
      card.type = "button";
      card.dataset.projectId = project.id;
      card.title = project.anchor;
      const cover = node("span", "project-cover");
      coverSymbol(cover,"项目","folder");
      const count = format.format(project.files) + " 项" + (project.missing ? " · " + project.missing + " 缺失" : "");
      const meta = node("small","project-meta",project.kind + " · " + count);
      if (project.modified) meta.append(node("time",null,project.modified.slice(0,10)));
      card.append(cover,node("strong","project-name",project.title),meta);
      if(project.anchor){
        const path=node("small","project-path",window.themeHost.core.friendlyPath(project.anchor));
        path.title=project.anchor;
        card.append(path);
      }
      if (project.matchedFile) {
        const matched = node("small","project-meta",project.matchedFile.name);
        matched.title = project.matchedFile.key;
        card.append(matched);
      }
      card.onclick = () => {
        listOrigin={id:project.id,scroll:scroller.scrollTop};
        showProject(project);
      };
      if (project.cover) {
        projectCovers.set(cover,project);
        coverObserver.observe(cover);
      }
      if(!inline)return card;
      const container=node("article","project-entry");
      const actions=node("div","project-entry-actions");
      const open=node("button","btn","打开目录");
      open.type="button";open.dataset.openProjectRoot=project.id;open.disabled=!project.anchor;
      open.onclick=()=>api().open_project_root(project.id).catch(report);
      const organize=node("button","btn","整理关联文件");
      organize.type="button";organize.dataset.organizeProject=project.id;
      organize.onclick=()=>inline.dispatchEvent(new CustomEvent("organize-project",{detail:project}));
      actions.append(open,organize);container.append(card,actions);
      return container;
    }));
    if (!matches.length) grid.append(node("p","dialog-note",
      query || kind ? "没有匹配的项目或资源包" : scan.disabled ? "正在识别本机项目…" : "没有已识别的项目"));
    if(restore && !current && !reviewing){
      const target=grid.querySelector('[data-project-id="'+CSS.escape(restore.id)+'"]');
      if(target){
        scroller.scrollTop=restore.scroll;
        target.focus({preventScroll:true});
        returningCard=null;
      }
    }
  }

  function renderCopyGroup(item,family){
    reviewButton("family").hidden=!family;
    if(!family)return;
    reviewButton("originals").replaceChildren(...family.originals.map(path=>node("p",null,path)));
    const list=reviewButton("files");
    reviewButton("files-label").hidden=family.files.length<2;
    if(list.dataset.project!==item.project_id){
      list.replaceChildren();
      list.dataset.project=item.project_id;
    }
    const existing=new Map([...list.children].map(button=>[button.dataset.copyKey,button]));
    const choices=family.files.length>1?family.files:[];
    for(const [index,file] of choices.entries()){
      let button=existing.get(file.key);
      if(!button){
        button=node("button","button quiet");
        button.type="button";
        button.dataset.copyKey=file.key;
        button.onclick=()=>reviewAction("select",file.key);
      }
      existing.delete(file.key);
      button.disabled=reviewBusy;
      button.setAttribute("aria-pressed",String(file.key===item.key));
      if(button.textContent!==file.path)button.textContent=file.path;
      const at=list.children[index] || null;
      if(at!==button)list.insertBefore(button,at);
    }
    for(const obsolete of existing.values())obsolete.remove();
  }

  function renderReview(message = "") {
    const open = reviewButton("open");
    open.hidden = !readyCount && !deferredCount && !receipt;
    open.textContent = readyCount ? "待确认 · "+format.format(readyCount) :
      deferredCount ? "稍后再看 · "+format.format(deferredCount) : "上次核对";
    if (!reviewing) return;
    reviewButton("title").textContent=inDeferred?"稍后再看的素材":"核对素材归属";
    const switcher=reviewButton("switch");
    switcher.hidden=inDeferred?!readyCount:!deferredCount;
    switcher.textContent=inDeferred?"继续待确认（"+format.format(readyCount)+"）":"查看暂缓项（"+format.format(deferredCount)+"）";
    reviewButton("undo").hidden = !receipt;
    const family=queueInfo?.copyGroup;
    reviewButton("scopes").hidden=!queueInfo || (!queueInfo.clues && !queueInfo.copies);
    for(const lane of ["clues","copies"]){
      const button=reviewButton(lane);
      button.setAttribute("aria-pressed",String(queueInfo?.scope===lane));
      button.textContent=lane==="clues"?"归属线索 · "+format.format(queueInfo?.clues || 0):
        "同内容副本 · "+format.format(queueInfo?.groups || 0)+" 组 / "+format.format(queueInfo?.copies || 0)+" 份";
    }
    const progress=pending ? (inDeferred?"暂缓 ":"剩余 ")+format.format(pending.remaining)+(inDeferred?" 项":" 项待核对") :
      (inDeferred?deferredCount:readyCount) && scope!=="auto" ? "此类建议已看完，可切换类型" :
      deferredCount?"还有 "+format.format(deferredCount)+" 项已暂缓":readyCount?"还有 "+format.format(readyCount)+" 项待核对":"已核对完所有建议";
    reviewButton("status").textContent = [message,progress].filter(Boolean).join(" · ");
    reviewButton("defer").hidden=inDeferred && (pending?.remaining || 0)<2;
    reviewButton("defer").textContent=inDeferred?"看下一项":"稍后再看";
    reviewButton("defer-group").hidden=inDeferred || !family || family.files.length<2;
    reviewButton("defer-group").textContent="暂缓这组 "+format.format(family?.files.length || 0)+" 份副本";
    disableReviewActions(reviewBusy);
    reviewButton("card").hidden = !pending;
    if (!pending) return;
    const item = pending, project = {id:item.project_id};
    reviewButton("name").textContent = basename(item.path);
    reviewButton("path").textContent = item.path;
    reviewButton("target").textContent = item.title;
    if (item.anchor) reviewButton("target").append(node("small",null,item.anchor));
    const evidence=reviewButton("evidence");
    const signature=JSON.stringify([project.id,item.key,item.evidence,item.source,item.role,Boolean(family)]);
    if(evidence.dataset.version!==signature){
      evidence.dataset.version=signature;
      evidence.textContent=item.evidence;
      if(item.source && !family)evidence.append(node("small",null,item.source));
      if(item.role==="visual")evidence.append(compareButton(project,item));
    }
    renderCopyGroup(item,family);
    reviewButton("confirm").textContent=family?"确认这份副本":"确认归属";
    reviewButton("exclude").textContent=family?"排除这份副本":"排除";
    const media = previewable(item.path);
    const previous=reviewButton("thumb").firstElementChild;
    if(previous?.dataset.project===project.id && previous.dataset.key===item.key)return;
    const thumb = node(media ? "button" : "div","project-image-tile");
    thumb.dataset.project=project.id;
    thumb.dataset.key=item.key;
    const type = video.test(item.path) ? "视频" : audio.test(item.path) ? "音频" : media ? "图片" : "文档";
    coverSymbol(thumb,type,typeStyle[type][0]);
    if (media) {
      thumb.type = "button";
      thumb.setAttribute("aria-label","预览 "+basename(item.path));
      thumb.onclick = () => showImage(project,item,thumb);
      thumbnails.set(thumb,{project,item});
      imageObserver.observe(thumb);
    }
    reviewButton("thumb").replaceChildren(thumb);
  }

  function disableReviewActions(value) {
    for (const name of ["confirm","exclude","defer","defer-group","switch","undo","locate"]) reviewButton(name).disabled=value;
    for(const name of ["clues","copies"])reviewButton(name).disabled=value || !queueInfo?.[name];
    for(const button of reviewButton("files").children)button.disabled=value;
  }

  async function reviewAction(action, selectedKey="") {
    if (reviewBusy || !reviewing) return;
    const item = pending, openSession = session;
    reviewBusy = true;
    disableReviewActions(true);
    let message, preferred;
    try {
      if (action==="switch") {
        inDeferred=!inDeferred;
        afterPosition=0;scope="auto";
      } else if(action==="clues" || action==="copies"){
        scope=action;
        afterPosition=0;
      } else if(action==="select"){
        preferred={project_id:item.project_id,key:selectedKey};
      } else if (action==="next") {
        afterPosition=item.position;
      } else if (action==="undo") {
        await api().undo_project_review(receipt);
        message = "已撤销上一步";
        if (openSession===session){
          receipt=null;
          if(undoContext){
            ({inDeferred,scope}=undoContext);
            preferred=undoContext;
            undoContext=null;
          }
        }
      } else {
        const family=queueInfo?.copyGroup;
        const groupAction=action==="defer-group";
        const token=groupAction?await api().defer_project_copies(item.project_id,family.digest,family.files.map(f=>f.key)):
          await api().review_project_file(item.project_id,item.key,action,family?.digest || null);
        if (openSession===session){
          receipt=token;
          undoContext={inDeferred,scope,project_id:item.project_id,key:item.key};
        }
        message=groupAction?"已暂缓本项目的 "+family.files.length+" 份副本":
          ({confirmed:"已确认 ",excluded:"已排除 ",deferred:"已暂缓 "}[action])+basename(item.path);
      }
    } catch(error) {
      message = error.message || String(error);
    }
    if (openSession!==session) return;
    revision=-1;
    await update(openSession,message,preferred);
    if (openSession===session) {
      reviewBusy = false;
      disableReviewActions(false);
      if (reviewing){
        const selected=action==="select" && reviewButton("files").querySelector('[aria-pressed="true"]');
        (selected || reviewButton("title")).focus();
      }
    }
  }

  reviewButton("open").onclick = () => {
    if(reviewBusy)return;
    reviewing = true;
    tools.hidden = grid.hidden = kinds.hidden = statusLabel.hidden = true;
    review.hidden = false;
    if(inDeferred!==(!readyCount && deferredCount>0)) reviewAction("switch");
    else renderReview();
    scrollTop();
    reviewButton("title").focus();
  };
  reviewButton("back").onclick = () => {back();if (!reviewButton("open").hidden) reviewButton("open").focus();};
  reviewButton("switch").onclick = () => reviewAction("switch");
  for(const name of ["clues","copies","defer-group"])reviewButton(name).onclick=()=>reviewAction(name);
  reviewButton("defer").onclick = () => reviewAction(inDeferred?"next":"deferred");
  reviewButton("confirm").onclick = () => reviewAction("confirmed");
  reviewButton("exclude").onclick = () => reviewAction("excluded");
  reviewButton("undo").onclick = () => reviewAction("undo");
  reviewButton("locate").onclick = async () => {
    try { await api().locate_project_file(pending.project_id,pending.key); }
    catch(error) {reviewButton("status").textContent = error.message || String(error);}
  };

  function projectExplanation(project) {
    if (project.kind==="资料包" && project.anchor.toLowerCase().includes("\\.gemini\\antigravity\\brain\\")) {
      return "来自 Antigravity 的本地记录，包含原始文档和文档引用的素材。";
    }
    return explanations[project.kind] || "";
  }

  async function showProject(project,visitedKey) {
    clearMemberUndo();
    current = project;
    const direct=inline && !listOrigin;
    get("projects-back").textContent=direct?"返回":"返回项目列表";
    get("projects-all").hidden=!direct;
    remember(project,visitedKey || project.matchedFile?.key);
    tools.hidden = grid.hidden = kinds.hidden = statusLabel.hidden = true;
    details.hidden = false;
    scrollTop();
    const pin = get("projects-launch-pin");
    pin.hidden = !bindLaunchPin;
    if(bindLaunchPin)bindLaunchPin(pin,project);
    get("projects-title").textContent = project.title;
    get("projects-kind").textContent = project.kind;
    get("projects-description").textContent = projectExplanation(project);
    const directory=get("projects-manual-directory");
    directory.hidden=!project.anchor;
    directory.title=project.anchor;
    directory.onclick=async()=>{
      try{await api().open_project_root(project.id);}
      catch(error){if(current===project)get("projects-description").textContent=error.message || String(error);}
    };
    get("projects-members").replaceChildren(node("p","dialog-note","正在读取关联…"));
    get("projects-back").focus();
    await loadMembers(true);
  }

  async function loadMembers(focusMatch = false) {
    const project = current;
    if (!project) return;
    try {
      const items = await api().project_details(project.id);
      if (!visible() || current !== project) return;
      if(preview.open){refreshPreviewMembers=true;return;}
      const sections = new Map();
      let matchedCard;
      imageObserver.disconnect();
      const workflow=project.kind==="制作工作流";
      const labels = {
        root:"项目目录",manifest:"构建清单",documentation:"项目文档",
        anchor:project.kind==="资料包"?"来源文档":project.kind==="交付包"?"交付清单":project.kind==="模型资源包"?(project.anchor.toLowerCase().endsWith(".model3.json")?"模型清单":"模型文件"):"工程和文档",
        reference:project.kind==="交付包"?"已核对的交付文件":project.kind==="创作项目"?"创作素材与记录":project.kind==="代码项目"?"README 引用的文件":project.kind==="资料包"?"文档引用的素材":"直接引用的素材",
        dependency:"项目依赖",recovered:"与缺失素材内容相同的文件",manual:"手动归入",duplicate:"同内容副本",ocr:"画面线索",metadata:"文件内的项目线索",folder:"目录与时间",suggested:"可能相关",otherCopy:"其他项目中的同内容副本",missing:"缺失项",excluded:"已排除"
      };
      labels.visual="画面相似，待核对";
      if(workflow) Object.assign(labels,{anchor:"已保存的工作流",reference:"输入素材与生成结果",suggested:"待核对的制作来源"});
      const active = items.filter(item => item.decision!=="excluded"&&item.role!=="root");
      const present = active.filter(item => item.present);
      const reviewRoles = ["suggested","duplicate","ocr","folder","recovered","metadata","visual"];
      const suggested = present.filter(item => !item.manual && !item.decision && !item.otherProject && reviewRoles.includes(item.role)).length;
      const cardsByKey = new Map(), matchesByOrigin = new Map();
      for (const target of present) {
        for (const origin of target.matchedOrigins || []) {
          const key = origin.toLowerCase();
          if (!matchesByOrigin.has(key)) matchesByOrigin.set(key,[]);
          matchesByOrigin.get(key).push(target);
        }
      }
      const missing = active.length-present.length;
      const otherCopies = present.filter(item => item.otherProject).length;
      get("projects-description").textContent = projectExplanation(project) +
        (active.length?" 已关联 "+(present.length-suggested-otherCopies)+" 个文件":"")+(suggested ? " · "+suggested+" 项待确认" : "")+
        (missing ? " · "+missing+" 项缺失" : "")+(otherCopies ? " · "+otherCopies+" 个其他项目副本" : "");
      for (const item of items) {
        const group = item.decision === "excluded" ? (justExcluded.get(item.key) || "excluded") : !item.present ? "missing" : item.otherProject ? "otherCopy" : item.dependency ? "dependency" : item.role;
        if (group === "excluded" && !get("projects-excluded").checked) continue;
        if (!sections.has(group)) sections.set(group,[]);
        const isImage = item.present && previewable(item.path) && group!=="excluded";
        const row = node("article",isImage?"project-member project-media":"project-member");
        row.dataset.memberKey = item.key;
        cardsByKey.set(item.key,row);
        if (item.key === project.matchedFile?.key && group !== "excluded") {
          matchedCard = row;
          row.tabIndex = -1;
          row.classList.add("project-search-hit");
          row.setAttribute("aria-label", "搜索命中 · " + basename(item.path));
        }
        if (isImage) {
          const tile = node("button","project-image-tile");
          tile.type = "button";
          tile.setAttribute("aria-label","预览 "+basename(item.path));
          const type=video.test(item.path)?"视频":audio.test(item.path)?"音频":"图片";
          coverSymbol(tile,type,typeStyle[type][0]);
          tile.onclick = () => showImage(project,item,tile);
          thumbnails.set(tile,{project,item});
          imageObserver.observe(tile);
          row.append(tile);
        }
        const info = node("div","project-member-info");
        const heading = node("strong",null,item.role==="root"?item.path:basename(item.path));
        heading.title = item.path;
        info.append(heading);
        if (project.kind==="创作项目" && item.role!=="root" && item.path.toLowerCase().startsWith(project.anchor.toLowerCase()+"\\")) {
          const folder = item.path.slice(project.anchor.length+1).split("\\").slice(0,-1).join(" / ");
          if (folder) info.append(node("small","dialog-note",folder));
        }
        if (item.role==="metadata" || (project.kind==="交付包" && item.role==="suggested") || workflow)
          info.append(node("p","dialog-note",item.present?item.evidence:"工作流记录了这份输入，原位置缺少文件。"));
        if (item.otherProject) info.append(node("p","dialog-note","所属项目 · "+item.otherProject));
        if (item.manual && item.role!=="manual") info.append(node("small","project-confirmed"," · 手动归入"));
        else if (item.decision === "confirmed") info.append(node("small","project-confirmed"," · 已确认"));
        const evidence = node("details","project-evidence");
        evidence.dataset.disclosure = "evidence:"+item.key;
        evidence.append(node("summary",null,"查看关联依据"));
        if(item.role!=="root")evidence.append(node("p","dialog-note",item.path));
        for(const owner of item.sharedWith || []) {
          const shared=node("p","dialog-note","这份原件也用于「"+owner.title+"」");
          shared.title=owner.anchor;
          evidence.append(shared);
        }
        for (const reason of item.reasons) {
          const line = node("p","dialog-note",reason.label + (reason.source ? " · " + basename(reason.source) : ""));
          if (reason.source) line.title = reason.source;
          evidence.append(line);
        }
        info.append(evidence);
        if(item.visualSource)info.append(compareButton(project,item));
        if(item.workflowSources?.length){
          const sources=node("details","project-evidence");
          sources.dataset.disclosure="workflow:"+item.key;
          sources.append(node("summary",null,item.workflowSources.some(s=>s.established)?"查看制作工作流":"核对可能的制作工作流"));
          for(const source of item.workflowSources){
            const locate=node("button","button quiet project-match-path","定位 "+source.title+".json");
            locate.type="button";
            locate.dataset.workflowSource=source.id;
            locate.onclick=async()=>{
              const originalSession=session;
              locate.disabled=true;
              try {
                if(inline){
                  const folder=await api().project_file_location(source.id,source.key);
                  if(session!==originalSession || current!==project || !inline)return;
                  remember(project,item.key);
                  inline.dispatchEvent(new CustomEvent("project-folder",{detail:{folder,
                    memberKey:{key:item.key,workflowSource:source.id},title:project.title}}));
                } else await api().locate_project_file(source.id,source.key);
              } catch(error){statusLabel.hidden=false;statusLabel.textContent=error.message || String(error);}
              finally{locate.disabled=false;}
            };
            sources.append(locate);
          }
          info.append(sources);
        }
        const matches = !item.present && matchesByOrigin.get(item.path.toLowerCase());
        if (matches?.length) {
          const choices = node("details","project-evidence");
          choices.dataset.disclosure = "matches:"+item.key;
          choices.append(node("summary",null,"查看 "+matches.length+" 个内容匹配文件"));
          choices.ontoggle = () => {
            if (!choices.open || choices.children.length>1) return;
            for (const target of matches) {
              const choice = node("button","button quiet project-match-path",target.path);
              choice.type = "button";
              choice.onclick = () => {
                const card = cardsByKey.get(target.key);
                card.tabIndex = -1;
                card.focus({preventScroll:true});
                card.scrollIntoView({block:"nearest"});
              };
              choices.append(choice);
            }
          };
          info.append(choices);
        }
        row.append(info);
        const actions = node("div","project-member-actions");
        function button(label,action) {
          const control = node("button","button quiet",label);
          control.type = "button";
          control.onclick = async () => {
            control.disabled = true;
            try { await action(); }
            catch (error) { statusLabel.hidden=false;statusLabel.textContent=error.message || String(error); }
            finally { control.disabled = false; }
          };
          actions.append(control);
          return control;
        }
        if (item.role==="root") button("打开项目目录",() => api().open_project_root(project.id));
        if (item.openable) button("打开",async () => {await api().open_project_source(project.id,item.key);remember(project,item.key);});
        if (item.present && item.role!=="root") {
          if (inline && /^[a-z]:\\/i.test(item.path)) {
            const openFolder=button("所在文件夹",async () => {
              const originalSession=session;
              const folder=await api().project_file_location(project.id,item.key);
              if(session!==originalSession || current!==project || !inline)return;
              remember(project,item.key);
              inline.dispatchEvent(new CustomEvent("project-folder",{detail:{folder,memberKey:item.key,title:project.title}}));
            });
            openFolder.dataset.memberFolder="";
          } else button("定位",async () => {await api().locate_project_file(project.id,item.key);remember(project,item.key);});
        }
        if (item.manual) {
          button("移除手动关联",async()=>{await api().project_detach(project.id,item.key);await update(session);});
        } else if (!["anchor","root","manifest","documentation"].includes(item.role)) {
          const decide = async value => {
            await api().project_decision(project.id,item.key,value);
            if(current!==project || !visible())return;
            undoNotice?.remove();
            if(value==="excluded"){
              justExcluded.set(item.key,group);
              const notice=node("div","project-undo-notice");
              const undo=node("button","button quiet","撤销");
              undo.type="button";
              undo.onclick=async()=>{
                undo.disabled=true;
                try{await decide("");}catch(error){undo.disabled=false;caught(error);}
              };
              notice.setAttribute("role","status");
              notice.append(node("span",null,"已排除 "+basename(item.path)),undo);
              get("projects-members").before(notice);
              undoNotice=notice;
              setTimeout(()=>notice.remove(),5000);
            }else justExcluded.delete(item.key);
            await loadMembers();
          };
          const caught=error=>{statusLabel.hidden=false;statusLabel.textContent=error.message || String(error);};
          if(item.decision==="excluded")info.append(node("small","dialog-note","已排除"));
          if (item.decision) button("撤销",() => decide(""));
          else {
            if (item.present && reviewRoles.includes(item.role)) button("确认",() => decide("confirmed"));
            button("排除",() => decide("excluded"));
          }
        }
        row.append(actions);
        sections.get(group).push(row);
      }
      const ordered = [];
      for (const [name,label] of Object.entries(labels)) if (sections.has(name)) {
        const cards = sections.get(name);
        const gallery = node("div","project-media-grid");
        gallery.append(...cards.filter(row => row.classList.contains("project-media")));
        const block = document.createDocumentFragment();
        if (gallery.childElementCount) block.append(gallery);
        block.append(...cards.filter(row => !row.classList.contains("project-media")));
        if (name==="otherCopy" || name==="dependency") {
          const cls=name==="otherCopy"?"project-other-copies":"project-dependencies";
          const collection = node("details","project-collection "+cls);
          collection.dataset.disclosure = name;
          collection.open = (focusMatch && cards.includes(matchedCard)) || Boolean(get("projects-members").querySelector("."+cls+"[open]"));
          collection.append(node("summary",null,label+" · "+cards.length),block);
          ordered.push(collection);
        } else {
          ordered.push(node("h4","project-section",label),block);
        }
      }
      const members = get("projects-members");
      const focusedMember=members.getRootNode().activeElement;
      const restoreFocus = focusedMember?.classList.contains("project-search-hit");
      const focusControl=focusedMember?.matches("[data-compare-picture]")?"[data-compare-picture]":".project-image-tile";
      const focusKey=focusedMember?.matches(focusControl) && members.contains(focusedMember) ?
        focusedMember.closest("[data-member-key]")?.dataset.memberKey : null;
      members.replaceChildren(...(ordered.length ? ordered : [node("p","dialog-note","没有可显示的关联")]));
      if(focusKey)cardsByKey.get(focusKey)?.querySelector(focusControl)?.focus({preventScroll:true});
      if (matchedCard && (focusMatch === true || restoreFocus)) {
        matchedCard.focus({preventScroll:true});
        matchedCard.scrollIntoView({block:"nearest"});
      }
    } catch(error) {
      if (visible() && current === project) {statusLabel.hidden=false;statusLabel.textContent=error.message || String(error);}
    }
  }

  async function update(openSession, reviewMessage = "", preferred=null) {
    const ticket = ++updateTicket;
    clearTimeout(poll);
    try {
      const state = await api().project_status();
      if (openSession !== session || !visible()) return;
      scan.disabled = state.state === "running";
      if (ticket !== updateTicket) return;
      if (state.revision !== revision || reviewMessage) {
        const held=preferred || (reviewing && !reviewBusy ? pending : null);
        const [rows, queue] = await Promise.all([api().list_projects(),
          api().project_review_queue(inDeferred,afterPosition,held?.project_id || "",held?.key || "",scope)]);
        if (openSession !== session || ticket !== updateTicket || !visible()) return;
        projects = rows;
        pending = queue.item;
        queueInfo=queue;
        readyCount = queue.ready;
        deferredCount = queue.deferred;
        renderReview(reviewMessage);
        revision = state.revision;
        findMembers();
        if (current) await loadMembers();
      }
      statusLabel.textContent = state.state === "error" ? state.message :
        scan.disabled ? state.message || "正在识别本机项目…" : format.format(projects.length) + " 个项目和资源包";
      if (scan.disabled || state.readingFrames) poll = setTimeout(() => update(openSession),500);
    } catch(error) {
      if (visible() && openSession === session && ticket === updateTicket) {
        const label = reviewing ? reviewButton("status") : statusLabel;
        label.textContent = error.message || String(error);
        if (reviewing) {
          reviewButton("card").hidden = true;
          reviewButton("undo").hidden = !receipt;
          reviewButton("undo").disabled = reviewBusy;
        }
        revision = -1;
      }
    }
  }

  function back() {
    clearMemberUndo();
    reviewing = false;
    review.hidden = true;
    current = null;
    details.hidden = true;
    tools.hidden = grid.hidden = kinds.hidden = statusLabel.hidden = false;
    returningCard=listOrigin;
    listOrigin=null;
    scrollTop();
    search.focus({preventScroll:true});
    renderGrid();
  }
  id("projects-close").onclick = () => dialog.close();
  get("projects-back").onclick = () => {
    if (inline) inline.dispatchEvent(new Event("project-back"));
    else {back();update(session);}
  };
  get("projects-all").onclick = () => {
    if (!inline || !current || listOrigin) return;
    inline.dispatchEvent(new Event("project-list"));
    back();
    update(session);
  };
  get("projects-excluded").onchange = loadMembers;
  search.oninput = () => {returningCard=null;findMembers();};
  scan.onclick = async () => {
    clearTimeout(poll);
    scan.disabled = true;
    try { await api().scan_projects(true); await update(session); }
    catch(error) { scan.disabled = false; statusLabel.textContent = error.message || String(error); }
  };
  function leave() {
    clearMemberUndo();
    listOrigin=returningCard=null;
    clearTimeout(searchTimer);
    searchRevision++;
    reviewing = false;
    reviewBusy = false;
    receipt = null;
    pending = null;
    scope="auto";queueInfo=undoContext=null;
    inDeferred=false;
    readyCount=deferredCount=afterPosition=0;
    renderReview();
    session++;
    clearTimeout(poll);
    coverObserver.disconnect();
    imageObserver.disconnect();
    if (preview.open) preview.close();
    current = null;
  }
  function enter(project,query = "",visitedKey,origin) {
    revision = -1;
    search.value = query;
    kind = "";
    memberHits = [];
    searchRevision++;
    clearTimeout(searchTimer);
    listOrigin=null;
    back();
    listOrigin=origin || null;
    const opening = project && showProject(project,visitedKey);
    return Promise.all([opening,update(++session)]);
  }
  dialog.addEventListener("close",() => { if (!inline) leave(); });
  async function attachFile(root,c,item,raw=false,onAssigned){
    c.dialog("归入项目",`<div class="shared-path" id="assign-file-path">${c.safe(item.path)}</div>
      <div data-pick-project><button type="button" class="button quiet" data-new-project>新建项目</button>
      <input type="search" class="project-picker-search" aria-label="筛选项目" placeholder="输入项目名称或路径" disabled>
      <div class="project-picker-results"></div></div>
      <div data-create-project hidden><label>项目名称<input data-project-name class="project-picker-search" maxlength="120" placeholder="例如：秋季宣传片"></label>
      <label>项目目录（选填）<input data-project-directory class="project-picker-search" placeholder="选择目录或粘贴本机路径"></label>
      <small class="dialog-note">选定目录内的文件受清理保护。也可以单独归入其他位置的素材。</small>
      <div class="project-create-actions"><button type="button" class="button quiet" data-pick-directory>选择目录</button>
      <button type="button" class="button quiet" data-source-directory>使用素材所在目录</button></div>
      <div class="project-create-actions"><button type="button" class="button quiet" data-cancel-new>返回选择</button>
      <button type="button" class="button primary" data-save-new>创建并归入</button></div></div>
      <p class="dialog-note" role="status" data-assign-notice></p>`,"assign-file-path");
    const dialog=id("shared-dialog"), panel=id("shared-content");
    const find=sel=>panel.querySelector(sel);
    const filter=find("input[type=search]"),list=find(".project-picker-results"),notice=find("[data-assign-notice]");
    const choose=find("[data-pick-project]"),create=find("[data-create-project]"),name=find("[data-project-name]"),
      directory=find("[data-project-directory]"),save=find("[data-save-new]"),newButton=find("[data-new-project]");
    const active=()=>dialog.open && filter.isConnected && root.isConnected;
    let projects=[],busy=false;
    const preserve=()=>active() && (busy || (!create.hidden && Boolean(name.value || directory.value)) || Boolean(filter.value));
    dialog.preserveOnSummon=preserve;
    let changedMode=false;
    function mode(creating){
      changedMode=true;
      choose.hidden=creating;create.hidden=!creating;notice.textContent="";
      if(creating){
        name.value=filter.value.trim();directory.value="";save.disabled=!name.value;name.focus();name.select();
      }else newButton.focus();
    }
    newButton.onclick=()=>mode(true);
    find("[data-cancel-new]").onclick=()=>mode(false);
    function cancel(e){
      if(!active())return;
      if(busy){e.preventDefault();return;}
      if(!create.hidden){e.preventDefault();mode(false);}
    }
    dialog.addEventListener("cancel",cancel);
    dialog.addEventListener("close",function release(){
      if(active())return;
      dialog.removeEventListener("cancel",cancel);dialog.removeEventListener("close",release);
      if(dialog.preserveOnSummon===preserve)delete dialog.preserveOnSummon;
    });
    const args=raw?[item.path,item.access]:[item.key,null];
    async function assign(project){
      if(busy)return;
      const title=project?project.title:name.value.trim();
      if(!title){name.focus();return;}
      busy=true;
      const enabled=[...panel.querySelectorAll("input:enabled,button:enabled")];
      for(const control of enabled)control.disabled=true;
      notice.textContent="正在保存关联…";
      try{
        let added=true;
        if(project)added=await c.api().project_attach(project.id,...args);
        else await c.api().project_create_and_attach(title,directory.value,...args);
        if(active())dialog.close();
        c.notify((added?"已归入「":"已在「")+title+"」");
        if(root.isConnected)onAssigned?.();
      }catch(error){
        if(active()){
          notice.textContent=error.message || String(error);
          for(const control of enabled)control.disabled=false;
          (project?filter:name).focus();
        }else c.report(error);
      }finally{busy=false;}
    }
    save.onclick=()=>assign(null);
    name.oninput=()=>{save.disabled=!name.value.trim();};
    create.onkeydown=event=>{
      if(event.key==="Enter" && !event.isComposing && event.keyCode!==229 && event.target.matches("input")){
        event.preventDefault();if(!save.disabled)save.click();
      }
    };
    find("[data-source-directory]").onclick=()=>{
      directory.value=item.path.replace(/[^\\/]+$/,"").replace(/([^:])\\$/,"$1");
      directory.focus();
    };
    find("[data-pick-directory]").onclick=async()=>{
      try{const picked=await c.api().pick_project_directory(...args);if(active() && !create.hidden && picked)directory.value=picked;}
      catch(error){if(active())notice.textContent=error.message || String(error);}
    };
    function render(){
      const query=filter.value.trim().toLowerCase();
      list.replaceChildren(...projects.filter(project=>
        (project.title+" "+project.anchor).toLowerCase().includes(query)).map(project=>{
        const button=node("button","button project-picker-choice");
        button.type="button";
        button.title=project.anchor;
        const info=node("span");
        info.append(node("strong",null,project.title),node("small",null,project.anchor));
        button.append(info,node("small",null,project.kind));
        button.onclick=()=>assign(project);
        return button;
      }));
      if(!list.childElementCount)list.append(node("p","dialog-note",projects.length?"没有匹配的项目":"还没有项目，可以新建一个。"));
    }
    filter.oninput=render;
    filter.onkeydown=event=>{
      if(event.key!=="Enter"||event.isComposing)return;
      event.preventDefault();
      if(list.querySelectorAll("button").length===1)list.querySelector("button").click();
      else list.querySelector("button")?.focus();
    };
    notice.textContent="正在读取项目…";
    try{projects=await c.api().list_projects();}
    catch(error){if(active())notice.textContent=error.message || String(error);return;}
    if(!active())return;
    if(!busy){notice.textContent="";filter.disabled=false;}
    render();
    if(create.hidden && !changedMode)filter.focus();
  }
  window.projectView = {
    attachFile,
    async lastVisit() {await saveVisit;return api().last_project_visit();},
    async recentVisits() {await saveVisit;return api().recent_project_visits();},
    location(memberKey){
      const state={project:current,query:search.value,kind,listOrigin};
      if(current){
        state.memberKey=memberKey?.key || memberKey;
        state.workflowSource=memberKey?.workflowSource;
        state.excluded=get("projects-excluded").checked;
        state.openDetails=[...get("projects-members").querySelectorAll("details[open][data-disclosure]")].map(el=>el.dataset.disclosure);
      }
      return state;
    },
    backFromDetail() {
      if (!reviewing && (!current || !listOrigin)) return false;
      if (reviewing) {reviewButton("back").click();return true;}
      back();
      update(session);
      return true;
    },
    refresh() {
      if (visible()) update(session);
    },
    async attach(target,project,pin,location) {
      inline = target;
      bindLaunchPin = pin;
      target.append(content);
      if(location?.project)get("projects-excluded").checked=location.excluded;
      const ready=enter(project,location?.query,location?.memberKey,location?.listOrigin);
      if(location?.kind){kind=location.kind;renderGrid();}
      if(!location?.project)return;
      const opened=session;
      await ready;
      if(session!==opened || current!==project || target!==inline)return;
      const members=get("projects-members"),open=new Set(location.openDetails);
      for(const el of members.querySelectorAll("details[data-disclosure]"))el.open=open.has(el.dataset.disclosure);
      if(location.memberKey){
        const row=members.querySelector('[data-member-key="'+CSS.escape(location.memberKey)+'"]');
        const source=location.workflowSource && row?.querySelector('[data-workflow-source="'+CSS.escape(location.workflowSource)+'"]');
        return source || row?.querySelector("[data-member-folder]") || get("projects-back");
      }
    },
    detach(target) {
      if (inline !== target) return;
      leave();
      inline = null;
      bindLaunchPin = null;
      dialog.append(content);
    },
    focus() {
      (reviewing ? reviewButton("title") : current ? get("projects-back") : search).focus();
    },
  };
  window.openProjects = (project,query) => {
    if (dialog.open) return;
    dialog.showModal();
    enter(project,query);
  };
})();
