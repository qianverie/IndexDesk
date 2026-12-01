import assert from "node:assert/strict";
import {mkdtemp,mkdir,writeFile,readFile,readdir,rm,utimes} from "node:fs/promises";
import {join} from "node:path";
import {homedir} from "node:os";

export async function audit({run,until,click,send,theme}){
  const base=await mkdtemp(join(homedir(),"Documents","IndexDesk-UI-"));
  const inbox=join(base,"收件箱"),archive=join(base,"归档");
  const find=async(label,area=".org-main")=>run((label,area)=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    const b=[...r.querySelectorAll(area+" button")].find(b=>b.textContent===label&&!b.disabled&&b.getClientRects().length);
    if(!b)throw Error("Unavailable action "+label);b.click();
  },label,area);
  try{
    await mkdir(inbox);await writeFile(join(inbox,"甲.txt"),"A");await writeFile(join(inbox,"乙.txt"),"B");
    await until(()=>!!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-organizer]:not([hidden])"));
    await find("整理规则");
    try{await until(()=>!!document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-drawer[open] textarea"));}
    catch(error){throw Error(await run(()=>{const r=document.querySelector("#alternate-theme").shadowRoot;return [r.querySelector(".org-status")?.textContent,r.querySelector(".org-message")?.textContent,typeof structuredClone].join(" | ");}),{cause:error});}
    await run((inbox,archive)=>{
      const fields=document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-form");
      fields.querySelector("textarea").value=inbox;fields.querySelector("input").value=archive;fields.querySelector("input[type=number]").value=0;
    },inbox,archive);
    await find("保存规则",".org-drawer");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-card")?.textContent.includes("文档"));
    await find("查看并选择",".org-card");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".org-file").length===2);
    await click(".org-file input");await find("归档所选文件",".org-drawer");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-drawer .org-body")?.innerText.includes("1 项已处理"));
    assert.equal((await readdir(inbox)).length,1);
    await find("完成",".org-drawer");
    await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-org-scan]").focus());
    await send("Input.dispatchKeyEvent",{type:"rawKeyDown",key:"z",code:"KeyZ",windowsVirtualKeyCode:90,modifiers:2});
    await send("Input.dispatchKeyEvent",{type:"keyUp",key:"z",code:"KeyZ",windowsVirtualKeyCode:90,modifiers:2});
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-drawer[open] h2")?.textContent.includes("撤销"));
    await find("确认撤销",".org-drawer");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-drawer .org-body")?.innerText.includes("1 项已撤销"));
    assert.equal(await readFile(join(inbox,"甲.txt"),"utf8"),"A");
    assert.equal(await readFile(join(inbox,"乙.txt"),"utf8"),"B");await find("完成",".org-drawer");
    await find("暂不处理",".org-card");
    await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-card"));
    await find("恢复暂缓提案");
    await until(()=>!!document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-card"));
    const pkg=join(inbox,"一次性测试安装包.msi");
    await writeFile(pkg,"installer sample");
    const old=new Date(Date.now()-8*86400000);
    await utimes(pkg,old,old);
    await click("[data-org-scan]");
    const proposal=await until(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".org-card h3")]
      .find(n=>n.textContent==="建议移入回收站")?.parentElement.matches(".org-card"));
    assert.ok(proposal);
    await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".org-card")]
      .find(n=>n.querySelector("h3").textContent==="建议移入回收站").querySelector("footer button").click());
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-file")?.innerText.includes("一次性测试安装包.msi"));
    assert.equal(await readFile(pkg,"utf8"),"installer sample");
    await click(".org-file input");await find("移入回收站",".org-drawer");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-body")?.innerText.includes("1 项已处理"));
    assert.ok(!(await readdir(inbox)).includes("一次性测试安装包.msi"));
    await find("撤销本批",".org-drawer");await find("确认撤销",".org-drawer");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-body")?.innerText.includes("1 项已撤销"));
    assert.equal(await readFile(pkg,"utf8"),"installer sample");
    await find("完成",".org-drawer");
    const project=join(base,"独立工程"),anchor=join(project,"作品.txt");
    const asset=join(inbox,"整理测试工程-颜色.png");
    await mkdir(project);
    await writeFile(anchor,"existing project file");await writeFile(asset,"asset sample");
    const selectedAnchor=await until(async path=>(await window.pywebview.api.disk_search(path,0,8,true))
      .items.find(row=>row.path===path),anchor);
    await run(async (path,selected)=>window.pywebview.api.project_create_and_attach("整理测试工程",path,selected.path,selected.access),
      project,selectedAnchor);
    await click("[data-org-scan]");
    await until(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".org-card h3")]
      .some(n=>n.textContent==="归位到 整理测试工程"));
    await run(()=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".org-card")]
      .find(n=>n.querySelector("h3").textContent==="归位到 整理测试工程").querySelector("footer button").click());
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-file")?.innerText.includes("整理测试工程-颜色.png"));
    await click(".org-file input");await find("归位所选素材",".org-drawer");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-body")?.innerText.includes("1 项已处理"));
    assert.equal(await readFile(join(project,"_assets","整理测试工程-颜色.png"),"utf8"),"asset sample");
    assert.equal(await readFile(anchor,"utf8"),"existing project file");
    await find("撤销本批",".org-drawer");await find("确认撤销",".org-drawer");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-body")?.innerText.includes("1 项已撤销"));
    assert.equal(await readFile(asset,"utf8"),"asset sample");
    assert.deepEqual(await readdir(project),["作品.txt"]);
    await find("完成",".org-drawer");
    await find("文件库概览");
    await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-home]").hidden);
    await click("[data-organizer-entry]");
    await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-organizer]").hidden);
    await theme("timeline");
    await click('[data-action="settings"]');
    await click("#open-organizer",false);
    await until(()=>window.themeHost.active==="bento" && !document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-organizer]").hidden);
    await until(()=>!!document.querySelector("#alternate-theme").shadowRoot.querySelector(".org-card"));
    if(process.env.INDEXDESK_ORG_CAPTURE){
      const result=await send("Page.captureScreenshot",{format:"png",fromSurface:true});
      await writeFile(process.env.INDEXDESK_ORG_CAPTURE,Buffer.from(result.data,"base64"));
    }
    console.log("PASS organizer home, settings, real proposals, subset move, Ctrl+Z restore, installer recycle and undo, dismiss and dashboard navigation");
  }finally{
    if(base.startsWith(join(homedir(),"Documents","IndexDesk-UI-")))await rm(base,{recursive:true,force:true});
  }
}
