// Node 22+, connected only to the private WebView created by run-bento-window.py.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {writeFile} from "node:fs/promises";
import {join} from "node:path";
import {createInterface} from "node:readline";
import {setTimeout as delay} from "node:timers/promises";

const [auditName,python,profile,directory]=process.argv.slice(2);
const responses=createInterface({input:process.stdin});
console.log=console.error;
let sequence=0;
const pending=new Map();
responses.on("line",data=>{
  const {id,result,error}=JSON.parse(data);
  if(!pending.has(id))return;
  const {resolve,reject}=pending.get(id);
  pending.delete(id);
  if(error)reject(Error(error));else resolve(result);
});
function send(method,params={}){
  const id=++sequence;
  return new Promise((resolve,reject)=>{
    pending.set(id,{resolve,reject});
    process.stdout.write(JSON.stringify({id,method,params})+"\n");
  });
}
async function run(fn,...args){
  const expression="("+fn.toString()+")(..."+JSON.stringify(args)+")";
  const {result,exceptionDetails}=await send("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
  if(exceptionDetails)throw Error(result.description || exceptionDetails.text);
  return result.value;
}
async function until(fn,...args){
  const deadline=Date.now()+15000;
  do{
    const value=await run(fn,...args);
    if(value)return value;
    await delay(40);
  }while(Date.now()<deadline);
  throw Error("Timed out waiting for "+fn+" "+JSON.stringify(args));
}
async function point(selector,shadow=true){
  return run((s,shadow)=>{
    const root=shadow?document.querySelector("#alternate-theme").shadowRoot:document;
    const el=root.querySelector(s);
    if(!el)throw Error("Missing "+s);
    el.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});
    const rect=el.getBoundingClientRect(), x=rect.x+rect.width/2,y=rect.y+rect.height/2;
    const hit=root.elementFromPoint(x,y);
    if(!rect.width || !rect.height || !el.contains(hit))throw Error("Covered "+s+" at "+[x,y]+" by "+hit?.outerHTML.slice(0,180));
    return {x,y};
  },selector,shadow);
}
async function click(selector,shadow=true){
  const pt=await point(selector,shadow);
  for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...pt,button:"left",clickCount:1});
}
async function key(code,key,options={}){
  const vk={Escape:27,Enter:13,F10:121,Tab:9,ArrowDown:40,ArrowUp:38}[code] || code.replace(/^Key/,"").charCodeAt(0);
  for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,code,key,windowsVirtualKeyCode:vk,
    modifiers:(options.ctrlKey?2:0)+(options.shiftKey?8:0)+(options.altKey?1:0)});
}
async function type(selector,value){
  await run(s=>{const el=document.querySelector("#alternate-theme").shadowRoot.querySelector(s);el.focus();el.select();},selector);
  await send("Input.insertText",{text:value});
}
async function select(selector,value){
  await run((s,v)=>{const el=document.querySelector("#alternate-theme").shadowRoot.querySelector(s);el.value=v;
    el.dispatchEvent(new Event("change",{bubbles:true}));},selector,value);
}
async function theme(name){
  await run(n=>window.themeHost.switchTo(n,false),name);
  await until(n=>window.themeHost.active===n,name);
}
async function overview(){
  const selector=await run(()=>{
    const buttons=[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(".org-actions button")];
    return ".org-actions button:nth-child("+(buttons.findIndex(b=>b.textContent==="文件库概览")+1)+")";
  });
  await click(selector);
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-home]:not([hidden])")!==null);
}
async function capture(name,width,height){
  if(!directory)return;
  const {data}=await send("Page.captureScreenshot",{format:"png",fromSurface:true,captureBeyondViewport:false});
  const png=Buffer.from(data,"base64");
  assert.deepEqual([png.readUInt32BE(16),png.readUInt32BE(20)],[width,height]);
  await writeFile(join(directory,name+"-"+width+"x"+height+".png"),png);
}
function reopen(...args){
  execFileSync(python,["-B","main.py","--data-dir",profile,...args],{windowsHide:true,timeout:15000});
}
try{
  console.log((await send("Browser.getVersion")).userAgent);
  await until(()=>Boolean(window.themeHost?.core.state.result));
  if(!["organizer-window","bento-layout"].includes(auditName))await overview();
  const {audit}=await import("./"+auditName+".mjs");
  await audit({run,until,click,key,send,type,select,theme,overview,capture,reopen,point});
}finally{responses.close();process.stdin.pause();}
