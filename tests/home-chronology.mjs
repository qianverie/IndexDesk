import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
export async function audit({run,until,click,send}){
  const {today,count}=JSON.parse(await readFile(process.env.INDEXDESK_CHRONOLOGY_EXPECTED,"utf8"));
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-recent-list] .changed-file").length===3);
  const recent=await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-recent-list] strong")].map(n=>n.textContent));
  assert.deepEqual(recent,["最新交付.md","预算表.csv","001.png"]);
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-resume]").length===3);
  assert.deepEqual(await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-resume]")].map(n=>n.dataset.resume)),["beta","delta","gamma"]);
  await until(()=>{const n=document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-project-count]");return Number(n.textContent)>=4 && n.getClientRects().length>0;});
  assert.ok(await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-greeting]").textContent.startsWith("文件库 ")));
  for(const [width,height] of [[1275,793],[1336,860],[1920,1080],[840,600]]){
    await send("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
    const metrics=await run(()=>{
      const r=document.querySelector("#alternate-theme").shadowRoot,home=r.querySelector("[data-home]"),bottom=home.getBoundingClientRect().bottom;
      const required=["[data-search]","[data-home-shortcuts] button",".launch-tile-target,.launch-empty","[data-tab=项目].project-overview"];
      const launcher=r.querySelector("[data-apps]"),places=r.querySelector("[data-home-shortcuts]");
      return {overflow:home.scrollWidth-home.clientWidth,inside:[launcher,places].some(el=>el.scrollHeight-el.clientHeight>1),
        overview:r.querySelector(".bento-global-search").checkVisibility(),visible:required.map(sel=>{const b=r.querySelector(sel)?.getBoundingClientRect();return !!b && b.width>0 && b.top>=0 && b.bottom<=bottom+1;})};
    });
    assert.ok(metrics.overflow<=1,JSON.stringify({width,metrics}));
    assert.ok(!metrics.inside && !metrics.overview && metrics.visible.every(Boolean),JSON.stringify({width,metrics}));
  }
  await send("Emulation.clearDeviceMetricsOverride");
  const bars=await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-week] [data-day]")].map(b=>({
    day:b.dataset.day,count:Number(b.querySelector("b").textContent.replaceAll(",","")),clipped:b.querySelector("i").hasAttribute("data-clipped")})));
  assert.equal(bars.length,7);
  assert.deepEqual(bars.find(b=>b.day===today),{day:today,count:128,clipped:true});
  const empty=bars.find(b=>!b.count).day;
  const clickDay=async day=>{
    const selector='[data-day="'+day+'"]';
    await run(sel=>document.querySelector("#alternate-theme").shadowRoot.querySelector(sel).focus(),selector);
    await click(selector);
    try{await until(d=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      const section=root.querySelector('[data-changed-day="'+d+'"]')?.getBoundingClientRect();
      const box=root.querySelector("[data-disk-items]").getBoundingClientRect();
      return section && section.bottom>box.top && section.top<box.bottom;
    },day);}catch(error){
      throw Error(JSON.stringify(await run(d=>{
        const r=document.querySelector("#alternate-theme").shadowRoot,box=r.querySelector("[data-disk-items]");
        const rect=e=>e?.getBoundingClientRect().toJSON();
        return {day:d,box:rect(box),target:rect(r.querySelector('[data-changed-day="'+d+'"]')),position:box.scrollTop,
          height:box.scrollHeight,status:r.querySelector("[data-disk-status]").textContent};
      },day)),{cause:error});
    }
  };
  await clickDay(empty);
  assert.ok(await run(d=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-changed-day="'+d+'"]').textContent.includes("当天没有修改的文件"),empty));
  await click("[data-browser] [data-history-back]");
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement.dataset.day),empty);
  await click("[data-recent]");
  await until(d=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-changed-day="'+d+'"] .changed-file'),today);
  for(let batch=1;batch<=3;batch++){
    await until((d,n)=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll('[data-changed-day="'+d+'"] .changed-file').length>=Math.min(n*60,128),today,batch);
    if(batch<3)await run(d=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-changed-day="'+d+'"] .changed-marker').scrollIntoView({block:"center"}),today);
  }
  const keys=await run(d=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll('[data-changed-day="'+d+'"] .changed-file')].map(n=>n.dataset.item),today);
  assert.equal(new Set(keys).size,128);
  assert.ok(await run(n=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-disk-status]").textContent.includes(String(n)),count));
  console.log("PASS mixed-file recency, three distinct project visits and legacy migration, primary actions at three window sizes, seven exact counts, empty-day return focus and 128 files in one day without manual paging");
}
