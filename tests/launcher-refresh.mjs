import assert from "node:assert/strict";

export async function audit({until,run,send}){
  const sel="[data-apps] .app-tile:not([hidden]) .launch-tile-target[data-item] strong";
  await until(s=>document.querySelector("#alternate-theme").shadowRoot.querySelector(s),sel);
  await run(()=>{
    window.launchReceipts=[];
    window.pywebview.api.open_item=async key=>window.launchReceipts.push(key);
  });
  for(const cancel of [false,true]){
    const {x,y,key}=await run(s=>{
      const root=document.querySelector("#alternate-theme").shadowRoot,el=root.querySelector(s);
      const api=window.pywebview.api,original=api.dashboard;
      const gate=new Promise(done=>window.finishDashboard=done);
      window.dashboardRead=new Promise(read=>{
        api.dashboard=async(...args)=>{
          api.dashboard=original;
          const data=await original(...args);await gate;read();return data;
        };
      });
      window.beforeLaunchButton=el.closest("[data-item]");
      window.themeHost.event("summary");
      el.scrollIntoView({block:"nearest"});
      const rect=el.getBoundingClientRect(),x=rect.x+rect.width/2,y=rect.y+rect.height/2;
      if(!el.contains(root.elementFromPoint(x,y)))throw Error("Launcher title is covered");
      return {x,y,key:window.beforeLaunchButton.dataset.item};
    },sel);
    await send("Input.dispatchMouseEvent",{type:"mousePressed",button:"left",buttons:1,clickCount:1,x,y});
    await run(async()=>{
      window.finishDashboard();await window.dashboardRead;
      await new Promise(ok=>requestAnimationFrame(()=>requestAnimationFrame(ok)));
    });
    assert.ok(await run(()=>window.beforeLaunchButton.isConnected),"Refresh removed the button while pressed");
    if(cancel)await send("Input.dispatchMouseEvent",{type:"mouseMoved",x:3,y:3,buttons:1});
    await send("Input.dispatchMouseEvent",{type:"mouseReleased",button:"left",clickCount:1,x:cancel?3:x,y:cancel?3:y});
    await until(()=>!window.beforeLaunchButton.isConnected);
    assert.deepEqual(await run(()=>window.launchReceipts),[key],"Normal click opens once and dragging off cancels");
  }
  console.log("PASS dashboard refresh while a launcher title is held: one correct launch, drag-away cancellation and queued redraw in both cases");
}
