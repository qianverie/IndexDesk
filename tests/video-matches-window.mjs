import assert from "node:assert/strict";

export async function audit({run,until,type,send}){
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  async function click(selector,caption=""){
    await until((s,t)=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(s)]
      .some(el=>el.offsetHeight && !el.disabled && el.textContent.includes(t)),selector,caption);
    const pos=await run((s,t)=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      const el=[...root.querySelectorAll(s)].find(e=>e.offsetHeight && !e.disabled && e.textContent.includes(t));
      el.scrollIntoView({block:"nearest"});
      const rect=el.getBoundingClientRect(),x=rect.x+rect.width/2,y=rect.y+rect.height/2;
      if(!el.contains(root.elementFromPoint(x,y)))throw Error("Covered "+s);
      return {x,y};
    },selector,caption);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...pos,button:"left",clickCount:1});
  }
  async function compare(origin){
    await click(origin,"分段对照视频");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-video-step="2"][aria-pressed="true"]'));
    const values=new Set();
    for(const [index,time] of [[2,"2.00"],[0,"0.32"],[1,"1.08"],[3,"2.88"],[4,"3.68"]]){
      await click('[data-video-step="'+index+'"]');
      await until(t=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".project-picture-pair figure")]
        .filter(f=>f.textContent.includes("播放位置 "+t+" 秒") && f.querySelector("img")?.naturalWidth>=160).length===2,time);
      const state=await run(()=>{
        const root=document.querySelector("#alternate-theme").shadowRoot;
        const figures=[...root.querySelectorAll(".project-picture-pair figure")];
        const rects=figures.map(f=>f.getBoundingClientRect());
        return {names:figures.map(f=>f.querySelector("figcaption").textContent),
          frames:figures.map(f=>f.querySelector("img").src),
          visible:rects[0].right<=rects[1].x+1 && rects[1].right<=840 && Math.abs(rects[0].y-rects[1].y)<2,
          pressed:root.querySelectorAll('[data-video-step][aria-pressed="true"]').length};
      });
      assert.ok(state.names[0].includes("待归类视频") && state.names[1].includes("项目原片"));
      assert.ok(state.names[1].includes("river-walk.mp4") && state.visible);
      assert.equal(state.pressed,1);
      assert.ok(state.frames.every(s=>s.startsWith("data:image/jpeg;base64,")));
      values.add(state.frames[0]);
    }
    assert.equal(values.size,5);
    await click(".project-picture-pair figure:nth-child(2) summary");
    assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-picture-pair figure:nth-child(2) details[open] small").textContent.endsWith("river-walk.mp4")));
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.textContent==="分段对照视频");
  }
  await until(()=>window.themeHost?.core.state.data?.ready);
  await type("[data-search]","0001.mp4");
  await until(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-project-match]")]
    .filter(el=>el.textContent.includes("视频待核对")).length===2);
  await click("[data-project-match]","河畔影片");
  await compare(".project-search-hit button");
  await click(".project-search-hit button","确认");
  await click(".project-search-hit button","移除手动关联");
  await click("#projects-all");
  await click("#projects-review-open");
  await compare("#projects-review-evidence button");
  await click("#projects-review-defer");
  await click("#projects-review-undo");
  await click('.tabs [data-tab="首页"]');
  await type("[data-search]","0006.mp4");
  await click("[data-project-match]","河畔影片");
  await click(".project-search-hit button","分段对照视频");
  await click('[data-video-step="3"]');
  const at=await run(()=>{
    const root=document.querySelector("#alternate-theme").shadowRoot;
    const figures=[...root.querySelectorAll(".project-picture-pair figure")];
    return figures.map(f=>Number(f.textContent.match(/播放位置 ([\d.]+) 秒/)[1]));
  });
  assert.ok(Math.abs(at[1]-at[0]-1.08)<.22);
  await click("[data-play-original]");
  await until(sec=>{
    const root=document.querySelector("#alternate-theme").shadowRoot;
    const media=root.querySelector(".project-player video");
    const seek=root.querySelector(".project-player input[type=range]");
    return media && !media.hidden && !media.seeking && media.readyState>=2 &&
      Math.abs(media.currentTime-sec)<.04 && Math.abs(Number(seek.value)-sec)<.04;
  },at[1]);
  await click("[data-back-to-comparison]");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.hasAttribute("data-play-original"));
  await click("[data-play-original]");
  for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-video-step="3"][aria-pressed="true"]'));
  console.log("PASS video search, two project clues, five timestamped paired frames, paths, focus, confirm/remove, queue and undo");
  console.log("PASS trimmed, subtitled video opens the original at its matching time and returns to the same comparison frame");
  for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await click('.tabs [data-tab="首页"]');
  await type("[data-search]","0070.mp4");
  await click("[data-project-match]","城市剪辑");
  await click(".project-search-hit button","分段对照视频");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview-body .dialog-note")?.textContent.includes("不同位置"));
  for(const [index,time] of [[0,7.48],[2,2],[4,11.52]]){
    await click('[data-video-step="'+index+'"]');
    await click("[data-play-original]");
    await until(t=>{
      const media=document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-player video");
      return media && !media.hidden && media.readyState>=2 && !media.seeking && Math.abs(media.currentTime-t)<.22;
    },time);
    await click("[data-back-to-comparison]");
  }
  console.log("PASS reordered shots seek forward and backward in the original from the selected comparison frames");
}
