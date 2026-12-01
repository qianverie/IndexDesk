import assert from "node:assert/strict";

export async function audit({run,until,click,send}) {
  await until(()=>window.themeHost?.core.state.data?.ready);
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  await click('[data-tab="项目"]');
  const button=name=>"#projects-review-"+name;
  const ready=(name,text)=>until((id,value)=>{
    const root=document.querySelector("#alternate-theme").shadowRoot;
    const el=root.querySelector(id);
    return el?.offsetHeight && !el.disabled && el.textContent.includes(value);
  },button(name),text);
  const hit=async(name,text="")=>{
    await ready(name,text);
    const coords=await run(id=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      const b=root.querySelector(id);
      b.scrollIntoView({block:"nearest"});
      const r=b.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
      if(!b.contains(root.elementFromPoint(x,y)))throw Error("Covered button "+id);
      return {x,y};
    },button(name));
    for(const type of ["mousePressed","mouseReleased"])
      await send("Input.dispatchMouseEvent",{type,...coords,button:"left",clickCount:1});
  };
  const name=file=>ready("name",file);
  if(process.env.INDEXDESK_REVIEW_STEP==="first"){
    await hit("open","待确认 · 3");await name("001.png");
    await hit("defer","稍后再看");await name("002.png");
    await hit("undo");await name("001.png");
    await hit("defer");await name("002.png");
    await hit("switch","查看暂缓项（1）");await name("001.png");
    assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#projects-review-defer").hidden),true);
    await hit("switch","继续待确认（2）");await name("002.png");
    await hit("confirm");await name("003.png");
    await hit("defer");await ready("status","2 项已暂缓");
    await hit("switch","查看暂缓项（2）");await name("001.png");
    await hit("defer","看下一项");await name("003.png");
    await hit("defer");await name("001.png");
    await hit("exclude");await name("003.png");
    await hit("undo");await name("001.png");
  } else {
    await hit("open","稍后再看 · 2");await name("001.png");
    await hit("back");
    await click("#projects-scan");
    await until(()=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      return !root.querySelector("#projects-scan").disabled && root.querySelector("#projects-status").textContent.includes("个项目");
    });
    await hit("open","稍后再看 · 2");await name("001.png");
    await hit("defer","看下一项");await name("003.png");
    for(const type of ["rawKeyDown","keyUp"])
      await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.id==="projects-review-open");
  }
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#projects-review-open").textContent),"稍后再看 · 2");
  console.log("PASS 840x600 native review queue, "+process.env.INDEXDESK_REVIEW_STEP);
}
