// Inspect every painted text run and form value, including shadow descendants.
() => {
  const root=document.querySelector("#alternate-theme").shadowRoot, modal=root.querySelector("dialog:modal");
  const geom=el=>el.getBoundingClientRect(), visible=el=>el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true});
  const hit=(x,y)=>{const top=document.elementFromPoint(x,y);return top?.shadowRoot?.elementFromPoint(x,y)||top};
  const samples=[], faults=[], canvas=document.createElement("canvas").getContext("2d");
  const roots=modal?[modal]:[document.body,root];
  function sample(el,r,label,pseudo,ink){
    // The text may be ellipsized inside a flex child or partially scrolled away.
    const owner=geom(el), left=Math.max(0,owner.left,r.left),right=Math.min(innerWidth,owner.right,r.right);
    const top=Math.max(0,owner.top,r.top),bottom=Math.min(innerHeight,owner.bottom,r.bottom);
    if(right<=left||bottom<=top)return;
    const x=Math.floor((left+right)/2),y=Math.floor((top+bottom)/2);
    if(!el.contains(hit(x,y)))return;
    const style=getComputedStyle(el,pseudo);
    canvas.fillStyle=ink||style.color;
    let opacity=1;
    for(let p=el;p;p=p.parentElement||p.getRootNode().host)opacity*=Number(getComputedStyle(p).opacity);
    samples.push({label,color:canvas.fillStyle,opacity,xy:[x,y]});
  }
  for(const scope of roots){
    for(const el of scope.querySelectorAll("*")){
      if(!visible(el)||el.matches("style,script,option,optgroup,slot"))continue;
      const r=geom(el);
      if(!r.width||!r.height)continue;
      const ctrl=el.matches("button,input,select,textarea,summary");
      if(ctrl){
        const scroller=el.closest(".vt-tree,.vt-list,.vt-chips,.settings-groups");
        const sr=scroller?geom(scroller):{top:0,bottom:innerHeight};
        if(r.left<-.6||r.right>innerWidth+.6||(!scroller&&(r.top<-.6||r.bottom>innerHeight+.6)))faults.push("越界 "+el.outerHTML.slice(0,120));
        if(scroller?.matches(".vt-tree,.vt-list") && Math.min(r.bottom,sr.bottom)-Math.max(r.top,sr.top)>1 &&
            (r.top<sr.top-1||r.bottom>sr.bottom+1))faults.push("滚区边缘裁切控件 "+el.outerHTML.slice(0,100));
        if(r.top>=sr.top && r.bottom<=sr.bottom && !el.contains(hit(r.x+r.width/2,r.y+r.height/2)))faults.push("遮挡 "+el.outerHTML.slice(0,100));
        if(el.scrollWidth>el.clientWidth+1 && el.matches("button:not(.vt-node)"))faults.push("按钮文本裁切 "+el.textContent);
        if(el.matches("button")&&!el.textContent.trim()){
          const glyph=el.querySelector("svg :is(path,circle,rect,line,polygon)");
          if(glyph){const style=getComputedStyle(glyph);
            sample(el,r,el.getAttribute("aria-label")||el.title,null,style.stroke==="none"?style.fill:style.stroke);
          }
        }
        if(el.matches("input:not([type=checkbox]),select,textarea")){
          const label=el.selectedOptions?.[0]?.textContent||el.value||el.placeholder;
          if(label)sample(el,r,label,el.matches(":placeholder-shown")?"::placeholder":null);
        }
      }
      for(const n of el.childNodes){
        if(n.nodeType!==3||!n.textContent.trim())continue;
        const range=new Range();range.selectNode(n);
        for(const box of range.getClientRects())sample(el,box,n.textContent.trim());
      }
    }
  }
  const doc=document.scrollingElement;
  if(doc.scrollWidth>innerWidth||doc.scrollHeight>innerHeight)faults.push("文档溢出");
  for(const selector of [".vt-columns",".vt-heading",".vt-stats",".vt-nav nav",".vt-filters",".vt-actions",".vt-entry",".vt-detail footer"]){
    for(const container of root.querySelectorAll(selector)){
      if(!visible(container))continue;
      if(container.scrollWidth>container.clientWidth+1)faults.push(selector+" 横向溢出");
      const boxes=[...container.children].filter(visible).map(geom);
      boxes.forEach((a,i)=>{if(boxes.slice(i+1).some(b=>Math.min(a.right,b.right)-Math.max(a.left,b.left)>.7&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>.7))faults.push(selector+" 重叠");});
    }
  }
  return {samples,faults};
}
