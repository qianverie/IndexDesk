import assert from "node:assert/strict";

export async function audit({run,until,send}){
  await until(()=>window.themeHost.core.state.data?.ready &&
    document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-launch-entry]"));
  async function tab(back=false){
    for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Tab",code:"Tab",windowsVirtualKeyCode:9,modifiers:back?8:0});
  }
  await run(()=>{
    const r=document.querySelector("#alternate-theme").shadowRoot;
    const style=el=>[el,el.parentElement].filter(Boolean).map(n=>{
      const s=getComputedStyle(n);
      return [s.outlineStyle,s.outlineWidth,s.outlineColor,s.outlineOffset,s.boxShadow,s.backgroundColor,s.borderColor,s.opacity].join("|");
    }).join(";");
    window.homeTabAudit={
      start(){
        r.activeElement?.blur();
        const controls=[...r.querySelectorAll("button,input,select,summary,a[href],[tabindex],[role=button]")].filter(e=>{
          if(e.matches(":disabled") || e.closest("[hidden],[inert]") || !e.checkVisibility() || !e.offsetWidth)return false;
          for(let p=e.parentElement;p;p=p.parentElement)if(p.matches("details:not([open])") && !p.querySelector(":scope>summary")?.contains(e))return false;
          return true;
        });
        this.rows=controls.map(el=>({el,style:style(el),label:el.getAttribute("aria-label")||el.title||el.textContent.trim()||el.tagName}));
        controls[0].focus();
        return controls.length;
      },
      sample(){
        const target=r.activeElement,index=this.rows.findIndex(row=>row.el===target);
        if(index<0)return {index};
        const row=this.rows[index],rect=target.getBoundingClientRect();
        const x=Math.max(0,Math.min(innerWidth-1,rect.x+rect.width/2)),y=Math.max(0,Math.min(innerHeight-1,rect.y+rect.height/2));
        const currentStyle=style(target),keyboard=target.matches(":focus-visible");
        return {index,label:row.label,ring:keyboard && currentStyle!==row.style,
          debug:keyboard && currentStyle!==row.style?undefined:{keyboard,before:row.style,after:currentStyle},
          visible:rect.bottom>0 && rect.top<innerHeight && rect.right>0 && rect.left<innerWidth && target.contains(r.elementFromPoint(x,y))};
      }
    };
  });
  const allProblems=[];
  for(const [width,height,expanded] of [[840,600,false],[1336,860,true]]){
    await send("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
    if(expanded)await run(()=>{
      const r=document.querySelector("#alternate-theme").shadowRoot;
      for(const sel of ["[data-expand-apps]","[data-expand-places]"]){
        const btn=r.querySelector(sel);if(btn?.offsetWidth)btn.click();
      }
    });
    const n=await run(()=>window.homeTabAudit.start()),seen=new Set(),bad=[];
    await tab();await tab(true);
    for(let i=0;i<n+10 && seen.size<n;i++){
      const item=await run(()=>window.homeTabAudit.sample());
      if(item.index>=0){
        seen.add(item.index);
        if(!item.ring || !item.visible)bad.push(item);
      }
      if(seen.size<n)await tab();
    }
    const missing=await run(ids=>window.homeTabAudit.rows.filter((r,i)=>!ids.includes(i)).map(r=>r.label),[...seen]);
    console.log("Homepage Tab coverage",width+"x"+height,seen.size+"/"+n,expanded?"expanded":"collapsed");
    allProblems.push(...missing,...bad);
    const current=await run(()=>window.homeTabAudit.sample());
    await tab(true);await tab();
    assert.equal((await run(()=>window.homeTabAudit.sample())).index,current.index);
  }
  assert.deepEqual(allProblems,[]);
}
