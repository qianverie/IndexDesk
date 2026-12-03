// Runs in Edge. Only controls intersecting the scroll viewport are hit tested.
({page, selectors}) => {
  const root = document.querySelector("#alternate-theme").shadowRoot;
  const all = selector => [...document.querySelectorAll(selector), ...root.querySelectorAll(selector)];
  const visible = el => el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true});
  const box = el => {
    const r = el.getBoundingClientRect();
    return [r.left,r.top,r.width,r.height].map(n=>Math.round(n*10)/10);
  };
  function topAt(x,y) {
    let el = document.elementFromPoint(x,y);
    while (el?.shadowRoot) {
      const next = el.shadowRoot.elementFromPoint(x,y);
      if (!next || next === el) break;
      el = next;
    }
    return el;
  }
  const geometry = [], colors = [], issues = [];
  const colorCanvas = document.createElement("canvas").getContext("2d");
  for (const selector of selectors) {
    const elements = all(selector).filter(visible);
    for (const el of elements.slice(0,12)) {
      const [x,y,w,h] = box(el), cx = x+w/2, cy = y+h/2;
      const hit = topAt(cx,cy), exposed = el === hit || el.contains(hit);
      const inView = cx>=0 && cx<innerWidth && cy>=0 && cy<innerHeight;
      geometry.push({selector,box:[x,y,w,h],inView,exposed,client:[el.clientWidth,el.clientHeight],
                     scroll:[el.scrollWidth,el.scrollHeight]});
      if (!exposed || !inView || el.disabled) continue;
      if(el.matches("select,input[type=search]")){
        const style=getComputedStyle(el,el.matches("input:placeholder-shown")?"::placeholder":null);
        colorCanvas.fillStyle=style.color;
        colors.push({selector,text:el.selectedOptions?.[0]?.textContent||el.placeholder,
          color:colorCanvas.fillStyle,xy:[Math.floor(cx),Math.floor(cy)],
          size:parseFloat(style.fontSize),weight:Number(style.fontWeight)});
        continue;
      }
      // Select the element painting the letters, including child-specific CSS.
      const walker = document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
      let node;
      while ((node=walker.nextNode())) {
        if (!node.textContent.trim()) continue;
        const owner=node.parentElement, style=getComputedStyle(owner);
        const range=document.createRange(); range.selectNodeContents(node);
        const r=range.getBoundingClientRect(), sx=Math.floor(r.x+r.width/2), sy=Math.floor(r.y+r.height/2);
        if (!r.width || !r.height || !owner.contains(topAt(sx,sy))) continue;
        colorCanvas.fillStyle=style.color;
        const color=colorCanvas.fillStyle;
        // Avoid contaminating the background sample with the glyph itself.
        colors.push({selector,text:node.textContent.trim().slice(0,32),color,xy:[sx,sy],
                     size:parseFloat(style.fontSize),weight:Number(style.fontWeight)});
        break;
      }
    }
  }
  const top=all(".top").find(visible), buttons=[...top.querySelectorAll("button")].filter(visible);
  const toolbar=buttons.map(el=>({name:el.getAttribute("aria-label")||el.textContent.trim(),box:box(el)}));
  for (const el of buttons) {
    const [x,y,w,h]=box(el);
    if (x < -.5 || y < -.5 || x+w>innerWidth+.5 || y+h>innerHeight+.5 || !el.contains(topAt(x+w/2,y+h/2)))
      issues.push("toolbar clipped or covered: "+el.outerHTML.slice(0,80));
  }
  for(let i=0;i<toolbar.length;i++)for(const other of toolbar.slice(i+1)){
    const [x,y,w,h]=toolbar[i].box, [a,b,c,d]=other.box;
    if(Math.min(x+w,a+c)-Math.max(x,a)>.5 && Math.min(y+h,b+d)-Math.max(y,b)>.5)
      issues.push("toolbar overlap: "+toolbar[i].name+" / "+other.name);
  }
  const doc=document.scrollingElement;
  if(doc.scrollWidth>innerWidth+1 || doc.scrollHeight>innerHeight+1)issues.push("document overflow");
  const regions = {
    overview:"[data-home] > section", files:".bento-controls select", apps:".bento-controls select",
    projects:"#projects-grid > article", organizer:".left-col,.right-panel", settings:"#settings fieldset"
  };
  const panelElements=all(regions[page]).filter(visible).slice(0,24);
  const panels=panelElements.map(el=>({
    name:el.getAttribute("aria-label")||el.getAttribute("title")||el.className||el.tagName,box:box(el)
  }));
  for(let i=0;i<panels.length;i++){
    const [x,y,w,h]=panels[i].box;
    if(page==="overview"){
      const el=panelElements[i],grid=el.parentElement,scroll=grid.scrollTop;
      el.scrollIntoView({block:"nearest",behavior:"instant"});
      const b=el.getBoundingClientRect();
      const reachable=el.contains(topAt(b.left+b.width/2,Math.min(b.bottom-8,b.top+18)));
      grid.scrollTop=scroll;
      panels[i].reachable=reachable;
      if(!reachable)issues.push("unreachable home card: "+panels[i].name);
    }
    for(const other of panels.slice(i+1)){
      const [a,b,c,d]=other.box;
      if(Math.min(x+w,a+c)-Math.max(x,a)>1 && Math.min(y+h,b+d)-Math.max(y,b)>1)
        issues.push("region overlap: "+panels[i].name+" / "+other.name);
    }
  }
  const surfaces=[];
  if(page==="settings"){
    for(const el of all("#settings,#settings fieldset,#settings button[value=save]").filter(visible)){
      const [x,y,w,h]=box(el),sx=Math.floor(x+8),sy=Math.floor(y+Math.min(h/2,42));
      if(el.contains(topAt(sx,sy)))surfaces.push({name:el.querySelector("legend")?.textContent||el.id||el.textContent.trim(),xy:[sx,sy]});
    }
  }
  return {page,viewport:[innerWidth,innerHeight],document:[doc.scrollWidth,doc.scrollHeight],toolbar,panels,geometry,colors,surfaces,issues};
}
