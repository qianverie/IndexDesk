import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

export async function audit({run,until,click,send}){
  const sample=JSON.parse(await readFile(process.env.INDEXDESK_STORAGE_SAMPLE,"utf8"));
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-legend] [data-storage-category]"));
  const press=async(key,vk)=>{
    await send("Input.dispatchKeyEvent",{type:key==="Enter"?"keyDown":"rawKeyDown",key,code:key,windowsVirtualKeyCode:vk,...(key==="Enter"?{text:"\r"}:{})});
    await send("Input.dispatchKeyEvent",{type:"keyUp",key,code:key,windowsVirtualKeyCode:vk});
  };
  const home=await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    const values=sel=>Array.from(r.querySelectorAll(sel),n=>[n.dataset.label,Number(n.dataset.bytes)]);
    return {system:values("[data-storage] i"),logical:values("[data-storage-types] i"),legend:values("[data-legend] button"),
      tile:r.querySelector('[data-tiles] [data-view="图片"]').style.getPropertyValue("--c").trim(),
      disk:r.querySelector('[data-legend] [data-storage-category="图片与设计"]').style.getPropertyValue("--c").trim()};
  });
  assert.deepEqual(home.system.map(r=>r[0]),["已用","可用"]);
  assert.equal(home.system.reduce((s,r)=>s+r[1],0),sample.system.reduce((s,r)=>s+r[1],0));
  assert.deepEqual(home.logical,home.legend);
  assert.equal(home.logical.reduce((s,r)=>s+r[1],0),sample.logical);
  assert.equal(home.tile,home.disk);assert.ok(home.tile);
  assert.ok(home.legend.some(r=>r[0]==="其他小类" && r[1]===2048));
  await click('[data-tiles] [data-view="图片"]');
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector('.bento-item [data-cover-kind="图片"]'));
  assert.equal(await run(()=>getComputedStyle(document.querySelector("#alternate-theme").shadowRoot.querySelector('.bento-item [data-cover-kind="图片"]')).getPropertyValue("--art-fill").trim()),home.tile);
  await click(".tabs [data-tab=首页]");
  await run(()=>{
    const api=window.themeHost.core.api(),volumes=api.storage_volumes;
    api.storage_volumes=async()=>{const rows=await volumes();window.accountingVolumes=rows;return rows;};
  });
  await click("[data-open-storage]");
  await until(()=>window.accountingVolumes && document.querySelector("[data-storage-panel] [data-used]"));
  for(const [drive,total] of sample.system){
    await click('[data-storage-drive="'+drive+'"]',false);
    const actual=await run(d=>{
      const pane=document.querySelector("[data-storage-panel]"),n=pane.querySelector("[data-used]"),row=window.accountingVolumes.find(r=>r.drive===d);
      return {shown:[Number(n.dataset.used),Number(n.dataset.free)],system:[row.used,row.free],selected:pane.querySelector('[data-storage-drive][aria-pressed="true"]').dataset.storageDrive};
    },drive);
    assert.equal(actual.selected,drive);assert.deepEqual(actual.shown,actual.system);
    assert.equal(actual.shown.reduce((a,b)=>a+b),total);
  }
  await press("Escape",27);await until(()=>!document.querySelector("#shared-dialog").open);
  await click('[data-legend] [data-storage-category="minor"]');
  await until(()=>document.querySelectorAll("[data-storage-type]").length===2);
  assert.deepEqual(await run(()=>Array.from(document.querySelectorAll("[data-storage-type]"),n=>n.dataset.storageType).sort()),["压缩与备份","音频"].sort());
  await press("Escape",27);
  await until(()=>!document.querySelector("#shared-dialog").open);
  await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-legend] [data-storage-category="其他扩展名"]').focus());
  await press("Enter",13);
  try{await until(()=>document.querySelectorAll("[data-storage-extension]").length===2);}
  catch(error){
    const state=await run(()=>({open:document.querySelector("#shared-dialog").open,text:document.querySelector("#shared-content").innerText.slice(0,550),
      focus:document.querySelector("#alternate-theme").shadowRoot.activeElement?.outerHTML.slice(0,150),api:typeof window.themeHost.core.api().storage_extensions}));
    throw new Error(error.message+" "+JSON.stringify(state));
  }
  const byExtension=await run(()=>Array.from(document.querySelectorAll("[data-storage-extension]"),n=>[n.dataset.storageExtension,Number(n.dataset.bytes)]));
  assert.deepEqual(byExtension,[["bigtest",sample.sparseSize],["unknownx",sample.unknown-sample.sparseSize]]);
  await click('[data-storage-extension="bigtest"]',false);
  await until(()=>document.querySelector(".storage-file strong")?.textContent==="稀疏素材.bigtest");
  await click(".storage-file",false);
  await until(()=>document.querySelector("#shared-content").textContent.includes("当前磁盘占用"));
  assert.ok(await run(n=>document.querySelector("#shared-content").textContent.includes(window.themeHost.core.sizeText(n)),sample.allocated));
  await run(()=>Array.from(document.querySelectorAll("#shared-content button")).find(n=>n.textContent==="返回").click());
  await until(()=>document.activeElement?.classList.contains("storage-file"));
  await press("Escape",27);
  await until(()=>document.activeElement?.dataset.storageExtension==="bigtest");
  await click('[data-storage-extension="unknownx"]',false);
  await until(()=>document.querySelectorAll(".storage-file").length===2);
  await click(".storage-file",false);
  await until(()=>document.querySelector("#shared-content").textContent.includes("硬链接"));
  assert.ok(await run(()=>document.querySelector("#shared-content").textContent.includes("受保护")));
  await run(()=>Array.from(document.querySelectorAll("#shared-content button")).find(n=>n.textContent==="返回").click());
  await until(()=>document.activeElement?.classList.contains("storage-file"));
  for(let i=0;i<3;i++)await press("Escape",27);
  await until(()=>!document.querySelector("#shared-dialog").open);
  // Only this boundary case replaces the Windows capacity sample. The catalog is real.
  await run(d=>{const api=window.themeHost.core.api();api.storage_volumes=async()=>[{drive:d,total:2048,used:1024,free:1024}];},sample.drive);
  await click("[data-open-storage]");
  await until(()=>document.querySelector("[data-storage-panel] [data-used]")?.dataset.used==="1024");
  assert.equal(await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-storage-types] i")].reduce((n,e)=>n+Number(e.dataset.bytes),0)),sample.logical);
  for(const category of ["其他扩展名","minor","其他扩展名"]){
    await run(kind=>{
      document.querySelector("#shared-dialog").close();
      const next=document.querySelector("#alternate-theme").shadowRoot.querySelector('[data-storage-category="'+kind+'"]');
      next.focus();next.click();
    },category);
    await until(kind=>document.querySelectorAll(kind==="minor"?"[data-storage-type]":"[data-storage-extension]").length===2,category);
  }
  console.log("PASS system capacity on each mounted disk, identical colors on three surfaces, reachable small categories, extension totals, sparse allocation, protected hard links and nested return; oversized logical totals verified with simulated volume capacity");
}
