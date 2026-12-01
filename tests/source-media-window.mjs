import assert from "node:assert/strict";
export async function audit({run,until,type,send}){
  await send("Emulation.setDeviceMetricsOverride",{width:840,height:600,deviceScaleFactor:1,mobile:false});
  const visible=(s,t="")=>until((s,t)=>[...document.querySelector("#alternate-theme").shadowRoot.querySelectorAll(s)].some(e=>e.offsetHeight && e.textContent.includes(t)),s,t);
  async function press(s,t=""){
    await visible(s,t);
    const point=await run((s,t)=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      const e=[...root.querySelectorAll(s)].find(e=>e.offsetHeight && !e.disabled && e.textContent.includes(t));
      e.scrollIntoView({block:"nearest"});
      const r=e.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2;
      if(!e.contains(root.elementFromPoint(x,y)))throw Error("Covered: "+s);
      return {x,y};
    },s,t);
    for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount:1});
  }
  await until(()=>window.themeHost?.core.state.data?.ready);
  if(process.env.INDEXDESK_SOURCE_MEDIA==="seed"){
    await type("[data-search]","流光未央");
    await visible("[data-items] .bento-item .theme-meta","流光未央");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-items] .bento-item .gallery-context").length===3);
    const cards=await run(()=>Array.from(document.querySelector("#alternate-theme").shadowRoot.querySelectorAll("[data-items] .bento-item[data-item]"),
      e=>[e.querySelector(".theme-meta").textContent,e.querySelector(".gallery-context").textContent,e.dataset.item]));
    assert.equal(cards.length,3);
    assert.ok(cards.every(([name,context,key])=>name==="流光未央" && context.includes("take001.") && key.startsWith("file:")));
    const original=cards.find(([name,context,key])=>key.endsWith(".mp4"))[2];
    const point=await run(key=>{
      const root=document.querySelector("#alternate-theme").shadowRoot;
      const card=root.querySelector('[data-items] .bento-item[data-item="'+CSS.escape(key)+'"]');
      const rect=card.getBoundingClientRect(),x=rect.x+rect.width/2,y=rect.y+rect.height/2;
      if(!card.contains(root.elementFromPoint(x,y)))throw Error("Video card covered");
      const api=window.pywebview.api,open=api.open_item;
      api.open_item=async k=>{window.testOpenedTitle=k;api.open_item=open;};
      return {x,y};
    },original);
    for(const clickCount of [1,2]){
      for(const type of ["mousePressed","mouseReleased"])await send("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount});
    }
    await until(key=>window.testOpenedTitle===key,original);
    for(const [project,file] of [["北岸放映馆","take001.mp4"],["南方画册","take001.png"]]){
      await press("[data-project-match]",project);
      await visible(".project-search-hit",file);
      const key=await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-search-hit").dataset.memberKey);
      assert.ok(key.includes(project) && key.endsWith(file));
      if(file.endsWith(".mp4")){
        await press(".project-search-hit .project-image-tile");
        await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview video")?.readyState>=2);
        await press("#project-preview-close");
      }
      await press("#projects-back");
    }
    console.log("PASS authored title on three file cards, both owners open their own file, media and cover distinct");
    await type("[data-search]","take001.mp4");
    await press("[data-project-match]","北岸放映馆");
    await visible(".project-search-hit","take001.mp4");
    await press(".project-search-hit .project-evidence summary");
    await visible(".project-search-hit .project-evidence p","程序作品清单声明的媒体路径");
    await visible(".project-search-hit .project-evidence p","scenes.js");
    await press(".project-search-hit .project-image-tile");
    await until(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector("#project-preview video")?.readyState>=2);
    await press("#project-preview-close");await press("#projects-back");
    await type("[data-search]","take001.png");
    for(const name of ["北岸放映馆","南方画册"]){
      await press("[data-project-match]",name);await visible(".project-search-hit","take001.png");
      const path=await run(()=>document.querySelector("#alternate-theme").shadowRoot.querySelector(".project-search-hit").dataset.memberKey);
      assert.ok(path.includes(name));await press("#projects-back");
    }
    console.log("PASS 840x600 homepage search, declared source and working video, two distinct same-name posters and return");
  }else{
    await type("[data-search]","VID_0198.mp4");await press("[data-project-match]","北岸放映馆");
    await visible(".project-search-hit","VID_0198.mp4");
    await press(".project-search-hit .project-evidence summary");
    await visible(".project-search-hit .project-evidence p","SHA-256");
    await press(".project-search-hit button","确认");
    await visible(".project-search-hit","已确认");
    console.log("PASS search renamed media, inspect recorded origin and confirm the recovered file in the real window");
  }
}
