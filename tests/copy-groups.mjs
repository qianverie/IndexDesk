import assert from "node:assert/strict";

export async function audit({run,until,click,send}){
  const id=name=>"#projects-review-"+name;
  const root="#alternate-theme";
  const visibleText=(selector,text)=>until((s,t)=>{
    const el=document.querySelector("#alternate-theme").shadowRoot.querySelector(s);
    return el?.offsetHeight && !el.disabled && el.textContent.includes(t);
  },selector,text);
  async function hit(selector,text=""){
    await visibleText(selector,text);
    const coords=await run(s=>{
      const host=document.querySelector("#alternate-theme").shadowRoot;
      const el=host.querySelector(s);
      el.scrollIntoView({block:"center"});
      const r=el.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
      if(!el.contains(host.elementFromPoint(x,y)))throw Error("unreachable "+s);
      return {x,y};
    },selector);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...coords,button:"left",clickCount:1});
  }
  const open=()=>hit(id("open"),"待确认");
  const target=t=>visibleText(id("target"),t);
  const second='button[data-copy-key$="02.png"]';
  const evidence=()=>run(r=>{
    const host=document.querySelector(r).shadowRoot;
    const group=host.querySelector("#projects-review-family");
    return {files:[...group.querySelectorAll("[data-copy-key]")].map(b=>b.textContent),
      originals:[...group.querySelectorAll("#projects-review-originals p")].map(p=>p.textContent),
      overflow:group.scrollWidth-group.clientWidth,cardOverflow:group.closest(".review-card").scrollWidth-group.closest(".review-card").clientWidth};
  },root);
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  await click('[data-tab="项目"]');
  await open();
  await visibleText(id("name"),"IMG_903.png");
  await visibleText(id("clues"),"归属线索 · 1");
  if(process.env.INDEXDESK_COPY_GROUP_STEP==="first"){
    await hit(id("copies"),"2 组 / 6 份");
    await target("Amber Board");
    const before=await evidence();
    assert.equal(before.files.length,3);assert.equal(before.originals.length,2);
    assert(before.files.every(p=>p.includes("mixed") && !p.includes("unrelated")));
    assert(before.originals.some(p=>p.endsWith("poster.png")) && before.originals.some(p=>p.endsWith("local.png")));
    assert(before.overflow<=1 && before.cardOverflow<=1,JSON.stringify(before));
    await hit(id("defer-group"),"3 份");
    await target("Birch Board");
    await visibleText(id("copies"),"1 组 / 3 份");
    await hit(id("undo"));
    await target("Amber Board");
    const point=await run(s=>{
      const el=document.querySelector("#alternate-theme").shadowRoot.querySelector(s);
      el.scrollIntoView({block:"center"});
      const r=el.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};
    },second);
    await send("Input.dispatchMouseEvent",{type:"mousePressed",...point,button:"left",clickCount:1});
    await run(async()=>{
      const api=window.pywebview.api;
      const status=document.querySelector("#alternate-theme").shadowRoot.querySelector("#projects-review-status");
      const observer=new MutationObserver(()=>{window.copyQueueRepainted=true;observer.disconnect();});
      observer.observe(status,{childList:true});
      const {item}=await api.project_review_queue(false,0,"","","clues");
      const receipt=await api.review_project_file(item.project_id,item.key,"deferred");
      await api.undo_project_review(receipt);
      window.projectView.refresh();
    });
    await until(()=>window.copyQueueRepainted);
    await send("Input.dispatchMouseEvent",{type:"mouseReleased",...point,button:"left",clickCount:1});
    await visibleText(id("name"),"02.png");
    await hit(id("thumb")+" button");
    await until(()=>{
      const host=document.querySelector("#alternate-theme").shadowRoot;
      return host.querySelector("#project-preview").open && host.querySelector("#project-preview-title").textContent==="02.png" &&
        host.querySelector("#project-preview-body img")?.naturalWidth>0;
    });
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
    await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview").open);
    await hit(id("confirm"),"确认这份副本");
    await visibleText(id("copies"),"2 组 / 5 份");
    assert(!(await evidence()).files.some(p=>p.endsWith("02.png")));
    await hit(id("defer-group"),"2 份");
    await target("Birch Board");
    assert((await evidence()).files.some(p=>p.endsWith("02.png")));
    await hit(id("clues"));
    await visibleText(id("name"),"IMG_903.png");
    console.log("PASS default clue, complete group paths at 840x600, undo group, preview one selected copy and independently confirm only that path");
  }else{
    await hit(id("switch"),"暂缓项（2）");
    await target("Amber Board");
    assert.deepEqual((await evidence()).files.map(p=>p.slice(-6)),["01.png","03.png"]);
    await hit(id("switch"),"继续待确认");
    await visibleText(id("name"),"IMG_903.png");
    await hit(id("copies"),"1 组 / 3 份");
    await target("Birch Board");
    await hit(second);
    await visibleText(id("name"),"02.png");
    assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.copyKey?.endsWith("02.png")),true);
    console.log("PASS after reopening, the other project retains every shared candidate; original deferrals remain separately reviewable");
  }
}
