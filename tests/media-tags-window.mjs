import assert from "node:assert/strict";

export async function audit({run,until,click,type,send}){
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  const visible=(selector,text)=>until((sel,phrase)=>{
    const root=document.querySelector("#alternate-theme").shadowRoot;
    return [...root.querySelectorAll(sel)].some(b=>b.offsetHeight && !b.disabled && b.textContent.includes(phrase));
  },selector,text);
  async function press(selector,text=""){
    await visible(selector,text);
    const pos=await run((sel,phrase)=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      const el=[...root.querySelectorAll(sel)].find(b=>b.offsetHeight && !b.disabled && b.textContent.includes(phrase));
      el.scrollIntoView({block:"nearest"});
      const r=el.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2;
      if(!el.contains(root.elementFromPoint(x,y)))throw Error("Unreachable: "+sel);
      return {x,y};
    },selector,text);
    for(const t of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type:t,...pos,button:"left",clickCount:1});
  }
  await until(()=>window.themeHost?.core.state.data?.ready);
  await type("[data-search]","VID_303.mp4");
  for(const project of ["North & Glass","海岸测绘"]){
    await press("[data-project-match]",project);
    await visible(".project-search-hit","文件内嵌项目字段");
    await visible(".project-search-hit","VID_303.mp4");
    await visible("#projects-description","待确认");
    await press("#projects-back");
  }
  await click('.tabs [data-tab="项目"]');
  const b=n=>"#projects-review-"+n;
  await press(b("open"),"待确认 · 5");
  await visible(b("name"),"IMG_301.png");await visible(b("evidence"),"文件内嵌标题「North & Glass」");
  await press(b("confirm"));await visible(b("name"),"VID_303.mp4");
  await press(b("defer"));await visible(b("name"),"IMG_302.png");
  await press(b("switch"),"查看暂缓项（1）");
  await visible(b("name"),"VID_303.mp4");await visible(b("target"),"North & Glass");
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#projects-review-evidence").textContent.includes("海岸测绘")),true);
  console.log("PASS 840x600 homepage lookup of both project suggestions, per-file field evidence, confirm, defer and reopen deferred media");
}
