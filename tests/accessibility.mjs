import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";

export function windowsControls(names){
  const hwnd=process.env.INDEXDESK_TEST_HWND;
  assert.ok(Number(hwnd)>0,"Missing private test window");
  const path=fileURLToPath(new URL("windows-accessibility.ps1",import.meta.url));
  const found=JSON.parse(execFileSync("powershell.exe",["-NoProfile","-NonInteractive","-File",path],{
    input:JSON.stringify({hwnd,names}),encoding:"utf8",windowsHide:true,timeout:15000
  }));
  assert.deepEqual(found.map(n=>n.name),names,"Windows UI Automation controls");
  return found;
}

// Read the computed WebView accessibility node, including shadow-DOM relationships.
export async function accessibilityNode(send, selector, shadow=false){
  const root=shadow?'document.querySelector("#alternate-theme").shadowRoot':"document";
  const {result}=await send("Runtime.evaluate",{expression:root+".querySelector("+JSON.stringify(selector)+")"});
  assert.ok(result.objectId,"Missing accessibility target "+selector);
  try{
    const {node}=await send("DOM.describeNode",{objectId:result.objectId});
    const {nodes}=await send("Accessibility.getPartialAXTree",{backendNodeId:node.backendNodeId,fetchRelatives:false});
    const ax=nodes.find(n=>n.backendDOMNodeId===node.backendNodeId);
    assert.ok(ax && !ax.ignored,"Hidden accessibility target "+selector);
    return {role:ax.role.value,name:ax.name?.value||"",description:ax.description?.value||"",
      ...Object.fromEntries(ax.properties.map(p=>[p.name,p.value.value]))};
  }finally{await send("Runtime.releaseObject",{objectId:result.objectId});}
}
