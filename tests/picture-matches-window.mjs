import assert from "node:assert/strict";

export async function audit({run,until,type,send}){
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  async function click(selector,text=""){
    await until((s,t)=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(s)]
      .some(el=>el.offsetHeight && !el.disabled && el.textContent.includes(t)),selector,text);
    const point=await run((s,t)=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      const el=[...root.querySelectorAll(s)].find(e=>e.offsetHeight && !e.disabled && e.textContent.includes(t));
      el.scrollIntoView({block:"nearest"});
      const rect=el.getBoundingClientRect(),x=rect.x+rect.width/2,y=rect.y+rect.height/2;
      if(!el.contains(root.elementFromPoint(x,y)))throw Error("Covered "+s);
      return {x,y};
    },selector,text);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount:1});
  }
  async function compare(selector,expectedOriginal,exact=false){
    await click(selector,"对照两张图");
    await until(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".project-picture-pair img")]
      .filter(i=>i.complete && i.naturalWidth>100).length===2);
    const figures=await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".project-picture-pair figure")]
      .map(f=>({caption:f.querySelector("figcaption").textContent,x:f.getBoundingClientRect().x,
        y:f.getBoundingClientRect().y,right:f.getBoundingClientRect().right})));
    assert.ok(figures[0].caption.includes("待归类图片") && figures[1].caption.includes("项目原图"));
    if(expectedOriginal)assert.ok(figures[1].caption.includes(expectedOriginal));
    assert.ok(Math.abs(figures[0].y-figures[1].y)<3 && figures[0].right<=figures[1].x+1 && figures[1].right<=840);
    if(expectedOriginal){
      assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview-body").textContent.includes("完整像素一致")),exact);
      await click(".project-picture-pair figure:nth-child(2) summary");
      const path=await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-picture-pair figure:nth-child(2) details[open] small")?.textContent);
      assert.ok(path?.endsWith("\\Originals\\"+expectedOriginal));
    }
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.textContent==="对照两张图");
  }
  await until(()=>window.themeHost?.core.state.data?.ready);
  await type("[data-search]","0002.jpg");
  await until(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-project-match]")]
    .filter(el=>el.textContent.includes("画面待核对")).length===2);
  await click("[data-project-match]","北岸影集");
  await compare(".project-search-hit button","harbour.png");
  await click(".project-search-hit button","确认");
  await click(".project-search-hit button","移除手动关联");
  await click("#projects-back");
  await type("[data-search]","0010.png");
  await click("[data-project-match]","0010.png");
  await compare(".project-search-hit button","pier.png",true);
  await click("#projects-all");
  await click("#projects-review-open");
  await compare("#projects-review-evidence button");
  await click("#projects-review-defer");
  await click("#projects-review-undo");
  console.log("PASS two tentative search matches, 840x600 original and variant side by side, focus return, confirm/remove, queue compare, defer/undo");
}
