import assert from "node:assert/strict";

export async function audit({run,until,click,send,theme}){
  const save="#settings button[value=save]";
  async function press(selector,shadow=false){
    const position=await run((selector,shadow)=>{
      const ctx=shadow?document.querySelector("#alternate-theme").shadowRoot:document;
      const b=ctx.querySelector(selector).getBoundingClientRect();
      return {x:b.left+b.width/2,y:b.top+b.height/2};
    },selector,shadow);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...position,button:"left",clickCount:1});
  }
  const open=()=>press('.top [data-action="settings"]',true);
  const change=(selector,value)=>run((sel,v)=>{
    const input=document.querySelector(sel);
    if(input.type==="checkbox"){if(input.checked!==v)input.click();}
    else{input.value=v;input.dispatchEvent(new Event("change",{bubbles:true}));}
  },selector,value);
  const values=()=>run(()=>["source","auto-refresh","win-key-launcher","settings-theme"].map(id=>{
    const e=document.getElementById(id);return e.type==="checkbox"?e.checked:e.value;
  }));
  await until(()=>window.themeHost?.core.state.data?.ready);
  if(process.env.INDEXDESK_TEST_WINDOW_MODE==="packed-settings-reopen"){
    assert.equal(await run(()=>window.themeHost.active),"timeline");
    await open();
    assert.equal(await run(()=>document.querySelector("#settings").matches(":modal")),true);
    assert.deepEqual(await values(),["FileCatalog",true,false,"timeline"]);
    await change("#settings-theme","bento");await click(save,false);
    await until(()=>window.themeHost.active==="bento");
    await open();assert.equal((await values())[3],"bento");
    console.log("PASS fresh process restored actual index source, automatic updates, unbound Win and chosen appearance; switched back via shared settings");
    return;
  }
  await click('.tabs [data-tab="文件"]');await open();
  assert.deepEqual(await run(()=>[...document.querySelectorAll("#settings fieldset legend")].map(n=>n.textContent)),["索引来源","唤出与快捷键","自动更新","文件整理","外观"]);
  assert.equal(await run(()=>document.querySelector("#settings").matches(":modal")),false);
  assert.equal(await run(()=>document.querySelector("#settings").assignedSlot?.name),"bento-settings");
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector('.top [aria-current="page"]')?.dataset.action==="settings");
  assert.equal(await run(()=>{const r=document.querySelector("#alternate-theme").shadowRoot;
    return r.querySelector(".logo svg").innerHTML!==r.querySelector('[data-action="theme"] svg').innerHTML;}),true);
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  assert.ok(await run(()=>{const d=document.querySelector("#settings"),s=d.querySelector("[value=save]").getBoundingClientRect();
    return d.scrollWidth<=d.clientWidth+1 && s.top>=0 && s.bottom<=innerHeight && d.getBoundingClientRect().width>innerWidth*.8;}));
  await change("#auto-refresh",true);
  await change("#tray-reminders",true);
  await run(()=>{document.querySelector("#auto-refresh").focus();window.themeHost.summonLauncher();});
  assert.ok(await run(()=>document.querySelector("#settings").open && document.activeElement.id==="auto-refresh"));
  for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await until(()=>!document.querySelector("#settings").open);
  assert.equal(await run(()=>document.querySelector("#alternate-theme").shadowRoot.activeElement?.dataset.action),"settings");
  assert.equal(await run(()=>window.themeHost.core.state.view.kind),"文件");
  await open();assert.equal((await values())[1],false);
  await change("#auto-refresh",true);
  await change("#tray-reminders",true);
  await run(()=>{const a=window.pywebview.api;window.savedPreferenceMethod=a.save_preferences;a.save_preferences=async()=>{throw new Error("写入测试失败");};});
  await click(save,false);
  await until(()=>document.querySelector("#settings").open && !document.querySelector("#index-source-error").hidden);
  assert.equal((await values())[1],true);
  assert.equal(await run(()=>window.themeHost.core.prefs().auto_refresh),false);
  await run(()=>{window.settingsWrites=0;window.pywebview.api.save_preferences=async value=>{
    ++window.settingsWrites;await new Promise(resolve=>{window.allowSave=resolve;});return window.savedPreferenceMethod(value);
  };});
  await change("#source","FileCatalog");await change("#settings-theme","timeline");await press(save);
  await until(()=>Boolean(window.allowSave));
  await run(()=>{document.querySelector('#settings button[value="save"]').click();window.themeHost.summonLauncher();});
  assert.equal(await run(()=>window.settingsWrites===1 && document.querySelector("#settings").open && document.querySelector("#settings").getAttribute("aria-busy")==="true"),true);
  await run(()=>window.allowSave());
  await until(()=>window.themeHost.active==="timeline" && !document.querySelector("#settings").open);
  const prefs=await run(()=>window.pywebview.api.preferences());
  assert.equal(prefs.theme,"timeline");assert.equal(prefs.auto_refresh,true);assert.equal(prefs.win_key_launcher,false);
  assert.equal(prefs.tray_reminders,true);
  await run(()=>window.savedPreferenceMethod({tray_reminders:false}));
  console.log("PASS in-page settings from file view, four reachable groups at minimum size, dirty summon and cancel, original focus, failed write retains draft and retry persists changes");
  await theme("classic");
  const retained=await run(async()=>{
    const settings=id("settings"),opener=id("settings-button"),menu=id("context-menu");
    const checks=[];
    for(let n=0;n<8;n++){
      opener.focus();showSettings(opener);
      const closed=new Promise(resolve=>settings.addEventListener("close",resolve,{once:true}));
      settings.close("cancel");
      openMenu(100,100,window.themeHost.core.state.items[0],opener);
      await closed;
      checks.push(!menu.hidden && menu.firstElementChild===document.activeElement);
      if(n<7)closeMenu(true);
    }
    return checks;
  });
  assert.ok(retained.every(Boolean));
  for(const type of ["rawKeyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"End",code:"End",windowsVirtualKeyCode:35});
  assert.ok(await run(()=>document.activeElement===id("context-menu").lastElementChild));
  console.log("PASS after closing settings, eight immediate menus keep keyboard focus and End reaches the last item");
}
