import assert from "node:assert/strict";
import {inflateSync} from "node:zlib";
import {setTimeout as delay} from "node:timers/promises";

export async function audit({run,until,click,send}){
  await until(()=>window.themeHost?.core.state.data?.ready);
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  const path="#projects-review-path", thumb="#projects-review-thumb button", close="#project-preview-close";
  const bar="#project-preview input[type=range]",button=".project-player-controls button";
  const visible=(sel,text="")=>until((sel,text)=>{
    const root=document.querySelector("#alternate-theme").shadowRoot;
    return [...root.querySelectorAll(sel)].some(e=>e.offsetHeight && e.textContent.includes(text));
  },sel,text);
  await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-play-audio]").hidden);
  await run(()=>{
    const real=HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play=function(){this.muted=true;window.bentoPlayback=this;return real.call(this);};
  });
  await pointer("[data-play-audio]");
  try{await until(()=>{const r=document.querySelector("#alternate-theme").shadowRoot;return r.querySelector(".music.playing") &&
    window.bentoPlayback?.currentTime>0 && !window.bentoPlayback.paused;});}
  catch(error){throw Error(JSON.stringify(await run(()=>({file:document.querySelector("#alternate-theme").shadowRoot.querySelector("[data-audio-title]").textContent,notice:id("notice").textContent,state:window.bentoPlayback?.readyState,mediaError:window.bentoPlayback?.error?.message}))),{cause:error});}
  assert.ok(await run(()=>getComputedStyle(document.querySelector("#alternate-theme").shadowRoot.querySelector(".music.playing .equalizer i")).animationName.includes("b31-eq")));
  await pointer("[data-play-audio]");
  await until(()=>window.bentoPlayback.paused && !document.querySelector("#alternate-theme").shadowRoot.querySelector(".music.playing"));
  console.log("PASS real dashboard audio advances, animates and pauses with output muted");
  async function pointer(sel,fraction=.5){
    await visible(sel);
    const point=await run((s,f)=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      const el=[...root.querySelectorAll(s)].find(e=>e.offsetHeight);
      el.scrollIntoView({block:"nearest"});
      const r=el.getBoundingClientRect(),x=r.x+r.width*f,y=r.y+r.height/2;
      if(el.disabled || !el.contains(root.elementFromPoint(x,y)))throw Error("Control unavailable: "+s);
      return {x,y};
    },sel,fraction);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount:1});
  }
  async function ready(){
    await until(()=>{
      const root=document.querySelector("#alternate-theme").shadowRoot, p=root.querySelector(".project-player");
      if(!p)return false;
      if(!p.querySelector("button:last-child").hidden && p.querySelector(".dialog-note")?.textContent.includes("无法"))
        throw Error(p.innerText);
      const m=p.querySelector("audio,video");
      return m.readyState>=2 && m.duration>2.8 && !p.querySelector(".project-player-controls button").disabled;
    });
  }
  async function color(){
    const clip=await run(()=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      const r=root.querySelector("#project-preview :is(video:not([hidden]),.project-sampled-frame)").getBoundingClientRect();
      return {x:Math.floor(r.x+r.width/2),y:Math.floor(r.y+r.height/2),width:1,height:1,scale:1};
    });
    const {data}=await send("Page.captureScreenshot",{format:"png",clip});
    const buf=Buffer.from(data,"base64"),parts=[];
    for(let p=8;p+12<=buf.length;){
      const n=buf.readUInt32BE(p);
      if(buf.toString("ascii",p+4,p+8)==="IDAT")parts.push(buf.subarray(p+8,p+8+n));
      p+=12+n;
    }
    return [...inflateSync(Buffer.concat(parts)).subarray(1,4)];
  }
  async function seekLate(){
    await pointer(bar,.78);
    await until(()=>{
      const m=document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview :is(video,audio)");
      return m.currentTime>1.5 && !m.seeking && m.readyState>=2;
    });
  }
  async function leavePreview(esc){
    await run(()=>{window.lastAudition=document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview :is(audio,video)");});
    if(esc){
      for(const type of ["keyDown","keyUp"])await send("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
    }else await pointer(close);
    await until(()=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      return !root.querySelector("#project-preview").open && root.activeElement===root.querySelector("#projects-review-thumb button") &&
        !root.querySelector("#project-preview audio,#project-preview video") && window.lastAudition.paused &&
        !window.lastAudition.hasAttribute("src");
    });
  }
  await click('.tabs [data-tab="项目"]');
  if(process.env.INDEXDESK_PLAYBACK_QA==="native"){
  await pointer("#projects-review-open");
  for(const [take,name,action] of [["A","0001.mp4","confirm"],["A","0001.wav","defer"],["B","0001.mp4","exclude"],["B","0001.wav",null]]){
    await visible(path,"\\"+take+"\\"+name);
    await pointer(thumb);await ready();
    if(name.endsWith("mp4")){
      const first=await color();assert.ok(first.every(c=>c<20),String(first));
      if(take==="A")await run(async()=>{await api().scan_projects(true);});
      await seekLate();await delay(120);
      const last=await color();
      assert.ok(take==="A"?last[0]>180 && last[2]<60:last[2]>180 && last[0]<60,String(last));
    }else{
      const url=await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview audio").currentSrc);
      const wav=Buffer.from(await (await fetch(url)).arrayBuffer());
      const start=wav.indexOf(Buffer.from("data"))+8, hz=wav.readUInt32LE(wav.indexOf(Buffer.from("fmt "))+12);
      assert.ok(start>=8 && hz>0);
      let crossings=0;
      for(let i=1;i<hz;i++)if(wav.readInt16LE(start+2*i)>0 && wav.readInt16LE(start+2*i-2)<=0)crossings++;
      assert.ok(Math.abs(crossings-(take==="A"?330:660))<3);
      await pointer(button);
      await until(()=>{
        const m=document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview audio");
        return !m.paused && m.currentTime>.12;
      });
      await pointer(button);await seekLate();
      if(take==="B"){await pointer(button);await until(()=>!document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview audio").paused);}
    }
    await leavePreview(take==="B");await visible(path,"\\"+take+"\\"+name);
    if(action)await pointer("#projects-review-"+action);
  }
  console.log("PASS real 840x600 controls, black opening frames and red/blue after seek, distinct 330/660 Hz audio sources, running playback clock, pause, seek, Escape, close and focus");
  await pointer("#projects-review-back");
  }
  await pointer(".project-card");
  const entry=n=>'.project-member[data-member-key$="'+n.toLowerCase()+'"] .project-image-tile';
  await pointer(entry("Legacy.avi"));
  if(process.env.INDEXDESK_PLAYBACK_QA==="native"){
    await visible(".project-player [role=status]","无法");await visible(".project-player button:last-child","定位原文件");
    await pointer(close);
    console.log("PASS original-media playback on a clean PATH, unavailable codec with actionable recovery");
    return;
  }
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-sampled-frame")?.naturalWidth>0);
  await pointer(bar,.78);
  await delay(450);assert.ok((await color())[0]>180);
  await pointer(close);await pointer(entry("Legacy.aiff"));
  await until(()=>{const p=document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-player");
    return p?.querySelector("audio")?.readyState>=2 && !p.querySelector(".project-player-controls button").disabled;});
  const clip=await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview audio").currentSrc);
  assert.ok(clip.startsWith("data:audio/wav;base64,"),"Expected a locally decoded AIFF audition");
  await pointer(bar,.68);
  await until(before=>{
    const p=document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-player");
    return p.querySelector("audio").currentSrc!==before && !p.querySelector(".project-player-controls button").disabled;
  },clip);
  await pointer(button);
  await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview audio").currentTime>.1);
  await pointer(close);await pointer(entry("Broken.mp4"));
  await visible(".project-player [role=status]","无法");await visible(".project-player button:last-child","定位原文件");
  await pointer(close);
  console.log("PASS legacy video time sampling, legacy audio audition, damaged-file recovery action and returning to details");
}
