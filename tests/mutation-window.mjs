import assert from "node:assert/strict";
import {mkdir,mkdtemp,readFile,rename,rm,writeFile} from "node:fs/promises";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {homedir} from "node:os";
import {join} from "node:path";

export async function audit({run,until,click,type,send}){
  const parent=join(homedir(),"Documents");
  const base=await mkdtemp(join(parent,"IndexDesk-search-audit-"));
  const file=join(base,"一次性搜索结果.txt"),old=join(base,"原文件.txt"),target=join(base,"不应改名.txt");
  const protectedFile=join(base,"Windows","受保护样本.txt");
  const card="[data-disk-items] .disk-result";
  const root="#alternate-theme";
  async function key(key,code,windowsVirtualKeyCode,modifiers=0){
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key,code,windowsVirtualKeyCode,modifiers});
  }
  async function find(path){
    await type("[data-search]",path);
    await until((root,card,path)=>document.querySelector(root).shadowRoot.querySelector(card)?.dataset.item===path,root,card,path);
    await click(card);
  }
  async function menu(){
    await key("F10","F10",121,8);
    await until(root=>document.querySelector(root).shadowRoot.querySelector(".b31-menu"),root);
  }
  try{
    await mkdir(join(base,"Windows"));await writeFile(protectedFile,"protected");
    await writeFile(file,"old identity");
    await click('[data-scope="disk"]');
    await run(()=>{
      const api=window.pywebview.api,actual=api.bento_shell_action;
      window.mutationAttempts=[];
      api.bento_shell_action=async(...args)=>{
        try{return await actual(...args);}
        catch(error){window.mutationAttempts.push({action:args[0],identity:args[5],message:String(error)});throw error;}
      };
    });
    await find(file);
    await key("F2","F2",113);
    await until(root=>document.querySelector(root).shadowRoot.querySelector(".b31-prompt[open] input"),root);
    await rename(file,old);await writeFile(file,"replacement");
    await type(".b31-prompt input","不应改名.txt");
    await click(".b31-prompt .primary");
    await until(()=>window.mutationAttempts.length===1);
    await menu();
    await run(root=>[...document.querySelector(root).shadowRoot.querySelectorAll(".b31-menu button")]
      .find(b=>b.querySelector("span")?.textContent==="回收站").click(),root);
    await click(".b31-prompt .primary");
    await until(()=>window.mutationAttempts.length===2);
    const attempts=await run(()=>window.mutationAttempts);
    assert.deepEqual(attempts.map(x=>x.action),["rename","recycle"]);
    assert.ok(attempts.every(x=>x.identity?.length===64 && x.message.includes("替换")));
    await assert.rejects(readFile(target),{code:"ENOENT"});
    assert.equal(await readFile(file,"utf8"),"replacement");
    assert.equal(await readFile(old,"utf8"),"old identity");
    await find(protectedFile);
    const point=await run((root,card)=>{
      const box=document.querySelector(root).shadowRoot.querySelector(card).getBoundingClientRect();
      return {x:box.x+box.width/2,y:box.y+box.height/2};
    },root,card);
    for(const type of ["mousePressed","mouseReleased"]){
      await send("Input.dispatchMouseEvent",{...point,type,button:"right",modifiers:8,clickCount:1});
    }
    execFileSync(process.env.INDEXDESK_TEST_PYTHON,["-B",fileURLToPath(new URL("./shell-menu-dismiss.py",import.meta.url)),
      process.env.INDEXDESK_TEST_HWND],{windowsHide:true,timeout:10000});
    await menu();
    const labels=await run(root=>Array.from(document.querySelector(root).shadowRoot.querySelectorAll(".b31-menu button"),
      b=>b.querySelector("span")?.textContent),root);
    assert.ok(!labels.includes("重命名文件") && !labels.includes("回收站"));
    assert.equal(await readFile(protectedFile,"utf8"),"protected");
    console.log("PASS real Bento-to-RPC identities reject stale rename and recycle, and protected paths hide mutation actions");
  }finally{
    if(base.startsWith(join(parent,"IndexDesk-search-audit-")))await rm(base,{recursive:true,force:true});
  }
}
