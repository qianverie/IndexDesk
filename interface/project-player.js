function mountProjectPlayer(body, project, item, isVideo, startAt=0) {
  const player=node("div","project-player");
  const media=node(isVideo?"video":"audio");
  media.preload="metadata";
  media.playsInline=true;
  const controls=node("div","project-player-controls");
  const play=node("button","button quiet","播放");
  play.type="button";
  const seek=node("input");
  seek.type="range";seek.min="0";seek.max="0";seek.step="any";
  seek.setAttribute("aria-label","预览时间");
  const clock=node("output");
  const note=node("p","dialog-note","正在读取媒体…");
  note.setAttribute("role","status");
  const locate=node("button","button quiet","定位原文件");
  locate.type="button";
  locate.hidden=true;
  locate.onclick=()=>api().locate_project_file(project.id,item.key).catch(report);
  controls.append(play,seek,clock);
  player.append(media,controls,note,locate);
  body.replaceChildren(player);
  let grant,disposed=false,fallback=false,dragging=false,version=0,offset=0,duration=0;
  if(!isVideo)api().project_image(project.id,item.key,true).then(src=>{
    if(!src || disposed)return;
    const art=node("img","project-audio-art");art.alt="";art.src=src;player.prepend(art);
  }).catch(()=>{});
  let frame;
  function stamp(value) {
    const t=Math.max(0,Math.floor(value || 0));
    return (t>=3600?Math.floor(t/3600)+":":"")+String(Math.floor(t/60)%60).padStart(t>=3600?2:1,"0")+":"+String(t%60).padStart(2,"0");
  }
  function display(seconds) {
    seek.value=String(seconds);
    seek.setAttribute("aria-valuetext",stamp(seconds)+"，共 "+stamp(duration));
    clock.textContent=stamp(seconds)+" / "+stamp(duration);
  }
  function setDuration(length) {
    duration=Number.isFinite(length)?length:0;
    seek.max=String(duration);seek.disabled=!duration;
  }
  function failure(text) {
    if(disposed)return;
    note.hidden=false;note.textContent=text;locate.hidden=false;
    play.disabled=true;
  }
  async function sample(seconds) {
    const request=++version;
    media.pause();
    play.disabled=true;
    const at=Math.min(seconds,Math.max(0,duration-.05));
    display(at);
    try {
      const src=await api().project_media_sample(grant.token,at);
      if(disposed || request!==version)return;
      if(!src)throw Error("这段内容无法解码，可以定位到原文件。");
      offset=at;
      if(isVideo)frame.src=src;
      else { media.src=src;media.load(); }
      locate.hidden=true;note.hidden=false;
      note.textContent=isVideo?"按时间查看画面":"从所选位置试听，最长 20 秒";
    } catch(err) { if(request===version)failure(err.message || String(err)); }
  }
  async function useFallback() {
    if(disposed || !grant)return;
    if(fallback){failure("这份素材无法在窗口中播放，可以定位到原文件。");return;}
    fallback=true;
    play.disabled=true;seek.disabled=true;
    try {
      const length=await api().project_media_sample(grant.token,null);
      if(disposed)return;
      if(!(length>0))throw Error("无法读取这份媒体的编码或时长，可以定位到原文件。");
      setDuration(length);
      if(isVideo) {
        frame=node("img","project-sampled-frame");
        frame.alt="所选时间的画面";
        media.hidden=true;play.hidden=true;
        player.prepend(frame);
      }
      await sample(startAt);
    } catch(err) { failure(err.message || String(err)); }
  }
  media.addEventListener("error",useFallback);
  media.addEventListener("loadedmetadata",()=>{
    if(!fallback){
      setDuration(media.duration);
      if(startAt>0)media.currentTime=Math.min(startAt,Math.max(0,duration-.05));
    }
    play.disabled=false;
    if(!fallback)note.hidden=true;
    display(offset+media.currentTime);
  });
  media.addEventListener("canplay",()=>{
    if(disposed)return;
    play.disabled=false;
    if(!fallback)note.hidden=true;
  });
  media.addEventListener("play",()=>{play.textContent="暂停";});
  media.addEventListener("pause",()=>{play.textContent="播放";});
  media.addEventListener("timeupdate",()=>{
    if(!dragging && !(fallback && isVideo))display(offset+media.currentTime);
  });
  play.onclick=async()=>{
    try {
      if(!media.paused){media.pause();return;}
      if(media.ended)media.currentTime=0;
      await media.play();
    } catch(err){ if(!disposed && err.name!=="AbortError")failure("播放失败，可以定位到原文件。"); }
  };
  seek.oninput=()=>{dragging=true;display(Number(seek.value));};
  seek.onchange=()=>{
    dragging=false;
    if(fallback)sample(Number(seek.value));
    else media.currentTime=Number(seek.value);
  };
  function pauseHidden(){if(document.hidden)media.pause();}
  document.addEventListener("visibilitychange",pauseHidden);
  play.disabled=true;setDuration(0);display(0);
  api().project_playback(project.id,item.key).then(result=>{
    if(disposed){api().release_project_playback(result.token).catch(report);return;}
    grant=result;media.src=grant.url;media.load();
  }).catch(err=>failure(err.message || String(err)));
  return ()=>{
    disposed=true;version++;
    document.removeEventListener("visibilitychange",pauseHidden);
    media.pause();media.removeAttribute("src");media.load();
    if(grant)api().release_project_playback(grant.token).catch(report);
  };
}
