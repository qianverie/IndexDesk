import assert from "node:assert/strict";

export async function audit({run,until,type,send}){
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  const visible=(s,t="")=>until((s,t)=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(s)]
    .some(el=>el.offsetHeight && el.textContent.includes(t)),s,t);
  async function click(s,t=""){
    await visible(s,t);
    const point=await run((s,t)=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      const el=[...root.querySelectorAll(s)].find(e=>e.offsetHeight && !e.disabled && e.textContent.includes(t));
      el.scrollIntoView({block:"nearest"});
      const rect=el.getBoundingClientRect(),x=rect.x+rect.width/2,y=rect.y+rect.height/2;
      if(!el.contains(root.elementFromPoint(x,y)))throw Error("Covered control "+s);
      return {x,y};
    },s,t);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount:1});
  }
  async function back(){
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  }
  await until(()=>window.themeHost?.core.state.data?.ready);
  await type("[data-search]","Harbour Series_00001_.png");
  await click("[data-project-match]","创作项目 · Harbour Series");
  const exported="[data-member-key$='harbour series_00001_.png']";
  await click(exported+" summary","查看制作工作流");
  await click(exported+" [data-workflow-source]","Blue Studio.json");
  await visible("[data-disk-items]","Blue Studio.json");
  await back();
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.workflowSource?.includes("blue studio"));
  await back();
  await type("[data-search]","conflict.png");
  await visible("[data-items] .bento-item .theme-meta","conflict.png");
  await click("[data-project-match]","创作项目 · Harbour Series");
  const row="[data-member-key$='conflict.png']";
  await click(row+" summary","核对可能的制作工作流");
  const names=await run(s=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(s)].map(e=>e.textContent),row+" [data-workflow-source]");
  assert.deepEqual(names.sort(),["定位 Amber Studio.json","定位 Blue Studio.json"]);
  await back();
  await type("[data-search]","Blue Studio");
  await click("[data-project-match]","Blue Studio");
  await visible(row+" .dialog-note","工作流标识匹配「Blue Studio」");
  await visible(row+" .dialog-note","设置匹配「Amber Studio」");
  await visible("[data-member-key$='absent.png']","原位置缺少文件");
  await click(row+" button","确认");
  await visible(row,"已确认的制作来源");
  await click(row+" button","移除手动关联");
  await visible(row+" summary","核对可能的制作工作流");
  await click(row+" summary","核对可能的制作工作流");
  await visible(row+" button","Amber Studio.json");
  console.log("PASS 840x600 search, original artwork to saved JSON, Escape restores source control, conflict choices, removal and missing input");
}
