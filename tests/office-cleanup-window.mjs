import assert from "node:assert/strict";
import {existsSync} from "node:fs";
import {readFile,writeFile} from "node:fs/promises";
import {join} from "node:path";

export async function audit({run,until,click}) {
  const profile=process.env.INDEXDESK_TEST_PROFILE;
  const [js,wasm,doc]=JSON.parse(await readFile(join(profile,"office-files.json"),"utf8"));
  const paths=[js,wasm,doc];
  const bytes=await Promise.all(paths.map(path=>readFile(path)));
  const group='.cleanup-group[data-source="WPS Office 脚本编译缓存"]';
  const select=group+" .cleanup-group-head input";
  const action=label=>run(label=>{
    const btn=Array.from(document.querySelectorAll("[data-cleanup-panel] button"))
      .find(el=>!el.disabled && el.textContent.startsWith(label));
    if(!btn)throw Error("Missing enabled action "+label);
    btn.click();
  },label);
  await click("[data-show-insights]");
  await until(selector=>document.querySelector(selector)?.innerText.includes("正在运行"),group);
  assert.equal(await run(selector=>document.querySelector(selector).disabled,select),true);
  await writeFile(join(profile,"office-running.json"),"[]","utf8");
  await action("重新扫描");
  await until(selector=>document.querySelector(selector)?.disabled===false,select);
  const selectTwo=async()=>{
    await click(select,false);
    assert.match(await run(()=>document.querySelector(".clean-commands .primary").textContent),/2/);
  };
  const results=()=>until(()=>document.querySelector(".clean-heading h3")?.textContent==="处理结果");
  const back=async()=>{await action("返回清理中心");await until(()=>document.querySelector(".clean-nav"));};
  await selectTwo();
  await action("隔离所选");await action("确认移入隔离区");await results();
  assert.deepEqual(paths.map(existsSync),[false,false,true]);
  await back();await action("隔离区");await action("选择全部结果");
  await action("恢复所选");await action("确认恢复到原位置");await results();
  for(const [index,path] of paths.entries())assert.deepEqual(await readFile(path),bytes[index]);
  await back();await action("扫描结果");
  await until(selector=>document.querySelector(selector)?.disabled===false,select);
  await selectTwo();
  await action("清理所选");await action("确认清理并释放空间");await results();
  assert.deepEqual(paths.map(existsSync),[false,false,true]);
  assert.deepEqual(await readFile(doc),bytes[2]);
  console.log("PASS WPS busy protection, batch checkbox, quarantine, exact restore, permanent cleanup of two private groups, document preserved.");
}
