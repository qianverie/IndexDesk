import assert from "node:assert/strict";
import {appendFile,readFile,utimes} from "node:fs/promises";
import {existsSync} from "node:fs";
import {execFileSync} from "node:child_process";
import {accessibilityNode,windowsControls} from "./accessibility.mjs";
export async function audit({run,until,click,send}){
  const paths=JSON.parse(await readFile(process.env.INDEXDESK_CLEANUP_PATHS,"utf8"));
  const bytes=paths.map(p=>Buffer.from((p.split(/[\\/]/).at(-1)+"\n").repeat(1024),"utf8"));
  const native=action=>execFileSync(process.env.INDEXDESK_TEST_PYTHON,
    ["-I","-B",process.env.INDEXDESK_TOGGLE_PROBE,action],{windowsHide:true,encoding:"utf8"}).trim();
  const press=async()=>{
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  };
  const amounts=()=>run(()=>{
    const rows=document.querySelector("[data-cleanup-panel] .cleanup-fields");
    return Object.fromEntries([...rows.querySelectorAll("dt")].map(label=>[label.textContent,label.nextElementSibling.textContent]));
  });
  const action=async label=>run(label=>{
    const button=[...document.querySelectorAll("[data-cleanup-panel] button")].find(b=>b.textContent.startsWith(label) && !b.disabled);
    if(!button)throw Error("Missing action "+label);
    button.focus();button.click();
  },label);
  await run(paths=>{
    const api=window.themeHost.core.api(),real=api.cleanup_scan;
    window.scans=0;api.cleanup_scan=async()=>{
      window.scans++;
      const state=await real();
      if(window.scans===1 && state.rows.filter(row=>row.id).length!==paths.length)
        throw Error("Fixture candidates: "+JSON.stringify(state.rows.map(r=>[r.name,r.kind,r.reason])));
      if([...state.rows.filter(row=>row.id),...state.held].some(row=>!paths.includes(row.path)))
        throw Error("Unexpected selectable file outside fixture");
      if(window.scans===1){
        const eligible=state.rows.filter(r=>r.id);
        window.expectedSize=window.themeHost.core.sizeText(eligible.reduce((n,r)=>n+r.allocated,0));
        window.fixtureAllocation=Object.fromEntries(eligible.map(r=>[r.path,r.allocated]));
        if(!state.rows.some(r=>r.name==="data.pak" && r.kind==="protect" && !r.id))
          throw Error("Game file missing from protection report");
      }
      return state;
    };
  },paths.slice(0,-1));
  await click("[data-show-insights]");
  await until(()=>document.querySelector("[data-cleanup-panel].clean-overview,.clean-state[role=status]"));
  assert.equal(await run(()=>document.querySelector(".clean-state[role=status]")?.innerText||null),null);
  assert.equal(await run(()=>Boolean(document.querySelector("dialog[open]"))),false);
  assert.equal(await run(()=>document.querySelector(".clean-commands .primary")?.textContent.startsWith("隔离所选")),true);
  await click("[data-coverage-report]>summary",false);
  await until(()=>document.querySelector(".clean-audit-row"));
  await run(()=>[...document.querySelectorAll(".clean-audit-row>summary")].find(s=>s.textContent.includes("DirectX")).click());
  await until(()=>[...document.querySelectorAll(".clean-audit-place strong")].some(p=>p.textContent.endsWith("D3DSCache")));
  await click('[data-coverage-section="apps"]',false);
  await run(()=>{
    const input=document.querySelector('[aria-label="筛选扫描覆盖"]');
    input.value="验收专用绘图";input.dispatchEvent(new Event("input",{bubbles:true}));
  });
  await click('[data-coverage-app="验收专用绘图工具"]>summary',false);
  await until(()=>document.querySelector("[data-coverage-app] p")?.textContent.includes("应用索引"));
  assert.equal(await run(()=>document.querySelectorAll("[data-coverage-app]").length),1);
  assert.equal(await run(()=>document.querySelector("[data-coverage-app]").innerText.includes("占用未知")),true);
  assert.equal(await run(()=>document.querySelector("[data-coverage-app] input[type=checkbox]")),null);
  for(const [width,height] of [[840,600],[1336,860]]){
    await send("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
    const layout=await run(()=>{
      const stage=document.querySelector(".clean-stage"),report=document.querySelector("[data-coverage-report]");
      return [stage.clientWidth,stage.scrollWidth,report.clientWidth,report.scrollWidth];
    });
    assert.ok(layout[0]>0 && layout[1]<=layout[0]+1 && layout[2]>0 && layout[3]<=layout[2]+1,JSON.stringify(layout));
  }
  await send("Emulation.clearDeviceMetricsOverride");
  await click("[data-coverage-report]>summary",false);
  console.log("PASS native coverage report shows actual source paths and distinguishes an unmatched indexed application without offering it for cleanup");
  for(const scope of ["system","software"]){
    await click('[data-clean-scope="'+scope+'"]',false);
    await until(()=>document.querySelector(".cleanup-group input:not(:disabled)"));
    await run(()=>document.querySelectorAll(".cleanup-group-head input:not(:disabled)").forEach(box=>box.click()));
  }
  await click('[data-clean-status="protect"]',false);
  await run(()=>{
    const field=document.querySelector(".clean-search input");field.value="不匹配的名字";
    field.dispatchEvent(new Event("input",{bubbles:true}));
  });
  assert.equal(await run(()=>document.querySelector(".clean-commands strong").textContent),"已选 3 项 · "+await run(()=>window.expectedSize));
  const selectedAX=await accessibilityNode(send,".clean-commands strong");
  assert.equal(selectedAX.role,"status");assert.equal(selectedAX.live,"polite");assert.equal(selectedAX.atomic,true);
  const size=await run(()=>window.expectedSize);
  assert.equal((await accessibilityNode(send,".clean-commands .primary")).description,"已选 3 项 · "+size);
  await action("清理所选");
  await until(()=>document.querySelector(".clean-review"));
  const destructive=await accessibilityNode(send,".clean-commands .clean-danger");
  assert.equal(destructive.name,"确认清理并释放空间");
  assert.ok(destructive.description.includes("3 项 · "+size) && destructive.description.includes("永久清除"));
  await press();await until(()=>document.querySelector(".clean-overview"));
  await action("隔离所选");
  await until(()=>document.querySelector(".clean-review"));
  assert.equal(await run(()=>document.querySelector(".clean-commands strong").textContent),"3 项 · "+await run(()=>window.expectedSize));
  const confirmAX=await accessibilityNode(send,".clean-commands .primary");
  const headingAX=await accessibilityNode(send,".clean-heading h3");
  assert.equal(confirmAX.name,"确认移入隔离区");
  assert.ok(confirmAX.description.includes("3 项 · "+size) && confirmAX.description.includes("可在隔离区恢复"));
  assert.equal(headingAX.description,confirmAX.description);
  const note=await run(()=>document.querySelector(".clean-heading p").textContent);
  assert.equal(windowsControls([confirmAX.name,"返回修改","3 项 · "+size,note])[0].type,"ControlType.Button");
  await press();
  await until(()=>document.querySelector(".clean-overview .clean-commands strong")?.textContent.includes("3 项"));
  assert.equal(await run(()=>window.scans),1);
  await click('.tabs [data-tab="应用"]');
  await click('[data-browser] [data-history-back]');
  await until(()=>document.querySelector(".clean-overview .clean-commands strong")?.textContent.includes("3 项"));
  await run(()=>{
    const api=window.themeHost.core.api(),apply=api.cleanup_apply,host=window.themeHost,summon=host.summonLauncher;
    host.summonLauncher=function(){window.toggleReceived=true;return summon.call(this);};
    api.cleanup_apply=async(...args)=>{
      api.cleanup_apply=apply;
      await new Promise(resolve=>window.releaseOperation=resolve);
      return apply(...args);
    };
  });
  await action("隔离所选");await action("确认移入隔离区");
  await until(()=>Boolean(document.querySelector("[data-cleanup-busy]") && window.releaseOperation));
  await run(()=>window.pywebview.api.window_action("minimize"));
  native("toggle");
  await until(()=>window.toggleReceived && document.querySelector("[data-cleanup-busy]"));
  assert.equal(native("state"),"restored");
  await press();
  assert.equal(await run(()=>Boolean(document.querySelector("[data-cleanup-busy]"))),true);
  await run(()=>window.releaseOperation());
  await until(()=>document.querySelector(".clean-heading h3")?.textContent==="处理结果");
  const resultAX=await accessibilityNode(send,".clean-heading h3");
  assert.equal(resultAX.name,"处理结果");
  assert.ok(resultAX.description.includes("移入隔离区 3 项") && resultAX.description.includes("本次释放 0 B") && resultAX.description.includes("未完成 0 项"));
  assert.equal((await amounts())["所选项仍在隔离区（按记录）"],size);
  windowsControls([resultAX.name,resultAX.description,"返回清理中心"]);
  console.log("PASS WebView selection announcements and Windows confirmation, consequence, selected bytes and isolated cleanup outcome");
  assert.deepEqual(paths.map(existsSync),[false,false,false,true]);
  await action("返回清理中心");
  await until(()=>document.querySelector(".clean-nav"));
  await action("隔离区");await action("选择全部结果");await action("恢复所选");await action("确认恢复到原位置");
  await until(()=>document.querySelector(".clean-heading h3")?.textContent==="处理结果");
  for(const [i,p] of paths.entries())assert.deepEqual(await readFile(p),bytes[i]);
  console.log("PASS cross-source selection includes system, pnpm and NuGet; native summon during delayed apply; real quarantine and byte-exact restore; protected game untouched");
  await action("返回清理中心");await until(()=>document.querySelector(".clean-nav"));
  await click("[data-clean-page] [data-history-back]");
  await click("[data-open-storage]");
  await until(()=>document.querySelector("[data-storage-drive]"));
  await click('[data-storage-drive="C:"]',false);
  await run(()=>[...document.querySelectorAll("[data-storage-panel] button")].find(b=>b.textContent==="空间清理").click());
  await until(()=>document.querySelector(".clean-overview") && !document.querySelector("dialog[open]"));
  await click("[data-clean-page] [data-history-back]");
  await until(()=>document.querySelector('#shared-dialog[open] [data-storage-drive="C:"][aria-pressed="true"]'));
  assert.equal(await run(()=>document.activeElement.textContent),"空间清理");
  await press();await until(()=>!document.querySelector("dialog[open]"));
  for(const theme of ["spotlight","timeline","atlas","terminal","classic"]){
    await run(theme=>window.themeHost.switchTo(theme,false),theme);
    await until(theme=>window.themeHost.active===theme,theme);
    await click(".system-entry",theme!=="classic");
    await until(()=>document.querySelector("#system-pages-dialog").open);
    await run(()=>[...document.querySelectorAll("#system-pages-list button")].find(b=>b.textContent==="空间清理").click());
    await until(()=>document.querySelector("#shared-dialog[open] .clean-overview"));
    assert.equal(await run(()=>document.querySelector(".clean-commands .primary").textContent.startsWith("隔离所选")),true);
    // Reading restored fixture bytes can update the NTFS access time.
    // Reset only the fixture's timestamps before exercising the age check again.
    const old=new Date(Date.now()-12*86400000);
    for(const p of paths.slice(0,-1))await utimes(p,old,old);
    await action("重新扫描");
    await until(()=>document.querySelector('.cleanup-group[data-scope=system] input:not(:disabled)'));
    await click('.cleanup-group[data-scope=system] input:not(:disabled)',false);
    await action("隔离所选");await action("确认移入隔离区");
    await until(()=>document.querySelector(".clean-heading h3")?.textContent==="处理结果");
    assert.deepEqual(paths.map(existsSync),[false,true,true,true]);
    await action("返回清理中心");await until(()=>document.querySelector(".clean-nav"));
    await action("隔离区");await action("选择全部结果");await action("恢复所选");await action("确认恢复到原位置");
    await until(()=>document.querySelector(".clean-heading h3")?.textContent==="处理结果");
    assert.deepEqual(await readFile(paths[0]),bytes[0]);
    const restored=await amounts();
    assert.equal(restored["本次释放的文件占用"],"0 B");
    assert.equal(restored["所选项仍在隔离区（按记录）"],"0 B");
    assert.equal(restored["已恢复到原位置"],await run(p=>window.themeHost.core.sizeText(window.fixtureAllocation[p]),paths[0]));
    await action("返回清理中心");await until(()=>document.querySelector(".clean-nav"));
    await press();await until(()=>!document.querySelector("dialog[open]"));
  }
  console.log("PASS ranking returns to the selected volume and opener; each of the five other themes performs real quarantine, byte-checked restore and close");
  await click(".system-entry",false);
  await until(()=>document.querySelector("#system-pages-dialog").open);
  await run(()=>[...document.querySelectorAll("#system-pages-list button")].find(b=>b.textContent==="空间清理").click());
  await until(()=>document.querySelector(".clean-overview"));
  const old=new Date(Date.now()-12*86400000);
  for(const p of paths.slice(0,3))await utimes(p,old,old);
  await action("重新扫描");
  await until(()=>document.querySelector(".clean-overview [data-clean-scope=system]:not(:disabled)") &&
    document.querySelector(".cleanup-group input:not(:disabled)"));
  for(const scope of ["system","software"]){
    await click('[data-clean-scope="'+scope+'"]',false);
    await until(()=>document.querySelector(".cleanup-group input:not(:disabled)"));
    await run(()=>document.querySelectorAll(".cleanup-group-head input:not(:disabled)").forEach(box=>box.click()));
  }
  await action("清理所选");await until(()=>document.querySelector(".clean-review"));
  await appendFile(paths[1],"new cache contents");
  await action("确认清理并释放空间");
  await until(()=>document.querySelector(".clean-heading h3")?.textContent==="处理结果");
  const totals=await amounts(),expected=await run(paths=>{
    const a=window.fixtureAllocation,fmt=window.themeHost.core.sizeText;
    return [fmt(a[paths[0]]+a[paths[2]]),fmt(a[paths[1]])];
  },paths);
  assert.equal(totals["确认时所选"],"3 项 · "+size);
  assert.equal(totals["本次释放的文件占用"],expected[0]);
  assert.equal(totals["未完成部分（按确认时估算）"],expected[1]);
  assert.equal(totals["所选项仍在隔离区（按记录）"],"0 B");
  assert.ok(await run(p=>document.querySelector("[data-cleanup-panel]").textContent.includes(p),paths[1]));
  assert.deepEqual(paths.map(existsSync),[false,true,false,true]);
  assert.deepEqual(await readFile(paths[1]),Buffer.concat([bytes[1],Buffer.from("new cache contents")]));
  assert.deepEqual(await readFile(paths[3]),bytes[3]);
  console.log("PASS two disposable caches cleaned; allocated bytes, skipped file and capacity, empty batch quarantine, changed bytes and protected sample verified");
}
