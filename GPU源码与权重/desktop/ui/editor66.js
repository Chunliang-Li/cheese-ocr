"use strict";
// Save only changed pages. Serialize writes per result so a slow write cannot win a race.
const reviews66=(()=>{
  const handle = item=>item.review66 ||= {pages:new Map(),revision:0,stamp:0,written:0};
  async function load(item){
    const h=handle(item);
    if(!h.loading)h.loading=invoke("review_load",{out:item.out}).then(data=>{
      if(data==null)return;
      if(data.version!==1||!Number.isSafeInteger(data.revision))throw Error("无法识别这个版本的校订稿");
      h.pages=new Map(Object.entries(data.pages).map(([k,v])=>[Number(k),v]));
      item.drafts=new Map(Object.entries(data.drafts));h.revision=data.revision;
    }).catch(e=>{h.loading=null;throw e;});
    await h.loading;
  }
  function status(item){
    if(item!==ui.active||!$("saved66"))return;
    const h=handle(item);
    $("saved66").textContent=h.error?"保存失败":h.stamp!==h.written?"待保存":h.revision?"校订已保存":"";
    $("saved66").title=h.error||"校订稿独立保存，不覆盖识别原稿";
  }
  function dirty(item){
    const h=handle(item);h.stamp++;h.error="";clearTimeout(h.timer);status(item);
    h.timer=setTimeout(()=>flush(item).catch(fail),650);
  }
  async function flush(item){
    const h=item?.review66;if(!h)return;
    clearTimeout(h.timer);
    if(h.writing)await h.writing;
    if(h.stamp===h.written)return;
    if(h.writing)return flush(item);
    const seq=h.stamp;
    const value={version:1,revision:h.revision,drafts:Object.fromEntries(item.drafts),pages:Object.fromEntries(h.pages)};
    h.writing=invoke("review_save",{out:item.out,value:structuredClone(value)}).then(v=>{
      h.revision=v;h.written=seq;h.error="";
    }).catch(e=>{h.error=String(e);throw e;}).finally(()=>{h.writing=null;status(item)});
    await h.writing;
    if(h.stamp!==h.written)await flush(item);
  }
  return {load,dirty,flush,status,handle};
})();

function createPaper66({preparePage,resetPage,getPage}){
  const P=Page66, view=$("line-view"), paper=$("line-sheet"), original=$("viewer"), plain=$("text"),format=$("format");
  const gripDock=dom("span","gripdock66");$("characters").after(gripDock);
  const fonts=window.editorFonts66||[], meter=document.createElement("canvas").getContext("2d");
  const keys=["font66","size66","bold66","align66"], steps=[6,7,8,9,10,10.5,11,12,14,15,16,18,20,22,24,26,28,30,32,36,40,42,48,54,60,64,72];
  for(const f of fonts)$("font66").add(new Option(f.label,f.name));
  for(const n of steps)$("size66").add(new Option(n+" 磅",n));
  let model=null,mode="layout",selected=null,range=[0,0],drawing=null,drag=null,items=[],undo=[],redo=[],lastTyping=null,composition=false;
  const editing=()=>!!model&&format.value==="raw";
  const family=n=>fonts.find(f=>f.name===n)?.family||getComputedStyle(paper).fontFamily;
  const inRange=(n,lo,hi)=>Math.min(hi,Math.max(lo,n));
  function controls(){
    const active=editing()&&selected;
    const st=active?(range[1]>range[0]?P.at(selected.node,range[0]+1):P.at(selected.node,range[0])):{};
    $("font66").value=st.font||"";$("size66").value=String(st.size||0);
    $("align66").value=active?selected.node.align:"left";
    $("bold66").setAttribute("aria-pressed",!!st.bold);
    for(const id of keys)$(id).disabled=!active;
    $("undo66").disabled=!editing()||!undo.length;$("redo66").disabled=!editing()||!redo.length;
    $("grid66").hidden=!active||!selected.cell;
    $("del66").hidden=!active||!(selected.block.kind==="box"||selected.cell);
    $("box66").disabled=$("table66").disabled=$("reflow66").disabled=!editing();
    $("layout-mode").setAttribute("aria-pressed",editing()&&mode==="layout");
    $("line-mode").setAttribute("aria-pressed",editing()&&mode==="lines");
    $("box66").setAttribute("aria-pressed",!!drawing);paper.classList.toggle("drawing66",!!drawing);gripDock.hidden=!!drawing;
  }
  function reset(){
    cancelDrag();gripDock.replaceChildren();
    resetPage();model=selected=drawing=drag=lastTyping=null;composition=false;range=[0,0];undo=[];redo=[];items=[];
    paper.replaceChildren();view.hidden=true;plain.hidden=false;$("characters").textContent="";$("saved66").textContent="";controls();
  }
  function prepare(w,h,boxes,figures,layout){
    const warnings=preparePage(w,h,boxes,figures,layout), p=getPage();
    if(!p)return 0;
    const saved=reviews66.handle(ui.active).pages.get(ui.page);
    if(saved&&(saved.width!==w||saved.height!==h||!Array.isArray(saved.blocks)))throw Error("校订稿与当前页面尺寸不符，未覆盖原稿");
    model=saved||P.fromOCR(p,ui.preview.text);
    if(!model.blocks.some(b=>b.kind!=="figure"))note("本页没有文字，可按「文字框」补写");
    reviews66.status(ui.active);return warnings;
  }
  function size(){
    if(!model||view.hidden||!view.clientWidth||mode!=="layout")return;
    const image=$("picture").getBoundingClientRect();
    const fit=Math.max(.001,Math.min((view.offsetWidth-30)/model.width,(view.offsetHeight-30)/model.height));
    paper.style.width=`${image.width||model.width*fit}px`;
    paper.style.height=`${image.height||model.height*fit}px`;
    if(image.width)sync(original,view);
    positionGrips();checkFrames();
  }
  function sync(from,to){
    if(view.hidden||mode!=="layout"||$("picture").hidden)return;
    for(const k of ["scrollLeft","scrollTop"])if(Math.abs(from[k]-to[k])>1)to[k]=from[k];
  }
  function change(){
    const h=reviews66.handle(ui.active);h.pages.set(ui.page,model);
    plain.value=P.plain(model);ui.active.drafts.set(`${ui.page}.raw`,plain.value);
    reviews66.dirty(ui.active);countChars();controls();positionGrips();
  }
  function before(key=null){
    if(!key||lastTyping?.key!==key||performance.now()-lastTyping.time>750){
      undo.push(structuredClone(model));if(undo.length>32)undo.shift();
    }
    lastTyping=key?{key,time:performance.now()}:null;redo=[];
  }
  function travel(from,to){
    if(!editing()||!from.length)return;
    const source=selected&&!selected.cell?selected.node.sources[0]:undefined;
    const handle=selected?.grips?.indexOf(document.activeElement)??-1;
    const offsets=range, text=selected?.node.text;
    const i=items.indexOf(selected);lastTyping=null;to.push(model);model=from.pop();
    render();change();
    // A move may have crossed other rows or a whole table. Follow the OCR source.
    const pick=source===undefined?items[i]:items.find(t=>!t.cell&&t.node.sources.includes(source));
    if(!pick)return;
    if(handle>=0&&movable(pick)){
      activate(pick);if(text===pick.node.text)range=offsets;pick.grips[handle].focus();
    }else focus(pick);
  }
  function readRange(){
    if(!selected)return;
    const s=window.getSelection(),el=selected.el;
    if(!s.rangeCount||!el.contains(s.anchorNode)||!el.contains(s.focusNode))return;
    const r=s.getRangeAt(0),start=r.cloneRange();start.selectNodeContents(el);start.setEnd(r.startContainer,r.startOffset);
    const off=start.toString().length;range=[off,off+r.toString().length];
  }
  function setRange(a,b=a){
    const el=selected.el;
    function point(at){
      const walk=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);let n;
      while((n=walk.nextNode())){if(at<=n.length)return [n,at];at-=n.length;}
      return [el,el.childNodes.length];
    }
    const s=window.getSelection(),r=new Range();r.setStart(...point(a));r.setEnd(...point(b));
    s.removeAllRanges();s.addRange(r);range=[a,b];
  }
  function activate(entry){
    if(entry!==selected){
      selected?.grips?.forEach(b=>b.remove());
      selected?.holder.classList.remove("chosen66");selected=entry;range=[0,0];lastTyping=null;
      selected?.holder.classList.add("chosen66");
      if(entry&&movable(entry)){
        entry.grips||=[grip(entry,"move"),grip(entry,"resize")];
        entry.holder.append(...entry.grips);
      }
    }
    mark(entry?.node.sources?.[0]??-1);controls();positionGrips();
  }
  function focus(entry,pos=entry.node.text.length){
    activate(entry);entry.el.focus({preventScroll:true});setRange(pos);
    entry.holder.scrollIntoView({block:"nearest",inline:"nearest"});
  }
  function location(i,fraction=.5){
    if(!model)return;
    if(!editing())switchMode("layout");
    const hits=items.filter(t=>t.node.sources?.includes(i));
    if(!hits.length){note("对应内容已移除，可撤销编辑或插入文字框");return;}
    const entry=hits[Math.min(hits.length-1,Math.floor(fraction*hits.length))];
    focus(entry,0);
  }
  function fontSize(pt,em){
    if(mode==="lines")return pt?pt+"pt":"var(--size)";
    return (pt?pt/468*100:em/model.width*100)+"cqw";
  }
  // Borderless cells and matched column rows share their layout em, even for long text.
  const uniformInk=(block,cell)=>cell?block.borderless===true:!!block.column67;
  let measureTick=0;
  function checkFrames(){
    if(measureTick||mode!=="layout"||!editing())return;
    measureTick=requestAnimationFrame(()=>{
      measureTick=0;if(!editing()||mode!=="layout")return;
      const checked=[];
      for(const {holder,el,node,block,cell} of items){
        if(el===document.activeElement||(!node.size&&!node.runs&&!uniformInk(block,cell)&&!holder.classList.contains("over66")))continue;
        // Doulos includes extra descent in scrollHeight. The centred ink element
        // is only a line box; the entire OCR frame is available for that line.
        const over=el.scrollHeight>holder.clientHeight+1||el.scrollWidth>el.clientWidth+1;
        checked.push([holder,over]);
      }
      for(const [holder,over] of checked){
        holder.classList.toggle("over66",over);
        if(over)holder.title="文字超出原框。点击可完整编辑，重排预览和 Word 将自动换行。";
        else holder.removeAttribute("title");
      }
    });
  }
  function paint(entry,keepText=false){
    const {node,block,cell,el,holder}=entry;
    const [x,y,r,b]=P.boxOf(block,cell);
    const vertical=cell?.vertical&&mode==="layout";
    const face=family(node.font);
    const uniform=uniformInk(block,cell), auto=!node.size&&!node.runs&&mode==="layout";
    const height=cell&&uniform?(block.box[3]-block.box[1])/(block.ys.length-1):b-y;
    let em=block.em||Math.min(model.width*.025,height*.74);
    el.classList.toggle("sharedEm67",auto&&uniform&&!vertical&&!node.text.includes("\n"));
    if(auto&&!uniform&&block.kind!=="box"){
      meter.font=`${node.bold?"bold ":""}100px ${face}`;
      const lines=node.text.split("\n"), length=lines.reduce((max,t)=>Math.max(max,vertical?Array.from(t).length*100:meter.measureText(t).width),1);
      em=Math.min(em,(vertical?r-x:b-y)/lines.length*.83,(vertical?b-y:r-x)*(cell?94:99)/length);
    }
    el.style.fontFamily=face;el.style.fontWeight=node.bold?"700":"400";el.style.textAlign=node.align||"left";
    el.style.setProperty("--unit66",fontSize(node.size,em));
    el.style.setProperty("--read66",node.size?node.size+"pt":"15px");
    el.style.writingMode=vertical?"vertical-rl":"horizontal-tb";
    holder.classList.toggle("vertical66",!!vertical);
    if(!keepText){
      el.replaceChildren();
      if(node.runs?.length){
        for(const t of node.runs){
          const s=dom("span","",t.text);s.style.fontFamily=family(t.font);s.style.setProperty("--run66",fontSize(t.size,em));s.style.setProperty("--read66",t.size?t.size+"pt":"15px");s.style.fontWeight=t.bold?"700":"400";el.append(s);
        }
      }else el.textContent=node.text;
      // Give Chromium a caret stop after a trailing line break; BR adds no text.
      if(node.text.endsWith("\n"))el.append(document.createElement("br"));
    }
  }
  function placement(holder,box){
    const [x,y,r,b]=box;
    holder.style.left=x/model.width*100+"%";holder.style.top=y/model.height*100+"%";
    holder.style.width=(r-x)/model.width*100+"%";holder.style.height=(b-y)/model.height*100+"%";
  }
  function drawFigure(root,box){
    if(mode!=="layout"||!ui.preview?.preview)return;
    const crop=dom("div","crop66"),pic=dom("img");
    const [x,y,r,b]=box;placement(crop,box);pic.alt="原文插图";pic.draggable=false;
    pic.src=$("image").src;pic.style.width=model.width/(r-x)*100+"%";pic.style.height=model.height/(b-y)*100+"%";
    pic.style.left=-x/(r-x)*100+"%";pic.style.top=-y/(b-y)*100+"%";crop.append(pic);root.append(crop);
  }
  function addSlot(root,block,cell=null){
    const node=cell||block,rect=P.boxOf(block,cell);
    const holder=dom("div","slot66"),el=dom("div","ink66");
    const entry={block,cell,node,el,holder};items.push(entry);
    const seq=items.length;holder.dataset.slot=seq;holder.dataset.kind=block.kind;
    const label=cell?`表格 第 ${cell.r+1} 行 第 ${cell.c+1} 列`:block.kind==="box"?`文字框 ${seq}`:`第 ${(node.sources[0]??seq-1)+1} 行`;
    if(node.sources.length)holder.dataset.line=node.sources[0];
    if(mode==="layout")placement(holder,rect);
    else holder.append(dom("span","lineno66",cell?`${cell.r+1} : ${cell.c+1}`:block.kind==="box"?"框":String(seq)));
    if(cell){
      holder.dataset.cell=`${cell.r},${cell.c}`;
      if(cell.diagonal&&block.borderless!==true)holder.classList.add("diagonal66");
      if(cell.review)holder.classList.add("check66");
      const sides=block.borderless_sides||[];
      if(!cell.c&&sides.includes("left"))holder.style.borderLeft="0";
      if(cell.c+cell.cs===block.xs.length-1&&!sides.includes("right"))holder.classList.add("end66");
      if(cell.r+cell.rs===block.ys.length-1)holder.classList.add("last66");
    }
    el.contentEditable="plaintext-only";el.spellcheck=false;el.setAttribute("role","textbox");
    el.setAttribute("aria-label",label);el.setAttribute("aria-multiline","true");
    el.onfocus=()=>activate(entry);
    el.onblur=()=>{
      if(!el.isConnected||!editing())return;
      if(!composition&&node.runs)paint(entry);
      el.scrollTop=el.scrollLeft=0;positionGrips();checkFrames();
    };
    el.onpaste=e=>{
      if(composition||!e.clipboardData)return;
      e.preventDefault();const text=e.clipboardData.getData("text/plain").replace(/\r\n?/g,"\n");
      if(text){readRange();insert(text);}
    };
    el.onpointerenter=()=>mark(node.sources[0]??-1);
    el.onpointerleave=()=>mark(selected?.node.sources?.[0]??-1);
    el.oncompositionstart=()=>{composition=true};el.oncompositionend=()=>{composition=false;commit()};
    function commit(){
      const text=el.textContent;
      if(composition||text===node.text||!el.isConnected||!editing())return;
      before(node);P.replace(node,text);readRange();paint(entry,true);change();
    }
    el.oninput=commit;
    el.addEventListener("beforeinput",e=>{
      if(e.isComposing)return;
      if(e.inputType==="insertLineBreak"||e.inputType==="insertParagraph"){e.preventDefault();readRange();insert("\n");}
      if(e.inputType==="historyUndo"||e.inputType==="historyRedo"){e.preventDefault();e.inputType==="historyUndo"?travel(undo,redo):travel(redo,undo);}
    });
    el.onkeydown=e=>{
      if(e.isComposing||e.ctrlKey||e.altKey||e.metaKey)return;
      if(e.key==="Escape"){el.blur();activate(null);return;}
      if(e.key==="F2"&&entry.grips){
        e.preventDefault();readRange();entry.grips[e.shiftKey?1:0].focus();return;
      }
      if(e.key==="Tab"){
        const next=items[items.indexOf(entry)+(e.shiftKey?-1:1)];
        if(next){e.preventDefault();focus(next,0);}
      }
    };
    holder.onpointerdown=e=>{if(e.target===holder){e.preventDefault();focus(entry);}};
    holder.append(el);paint(entry);
    root.append(holder);
  }
  function render(){
    if(!model)return;
    cancelDrag();gripDock.replaceChildren();
    selected=null;lastTyping=null;items=[];range=[0,0];
    const root=document.createDocumentFragment();
    paper.classList.toggle("list66",mode==="lines");view.classList.toggle("list66",mode==="lines");
    if(mode==="lines"){paper.style.width="";paper.style.height="";}
    for(const block of model.blocks){
      if(block.kind==="figure"){drawFigure(root,block.box);continue;}
      if(block.kind==="table"){
        const grid=dom("div","table66");grid.setAttribute("role","group");grid.setAttribute("aria-label",`表格 ${block.ys.length-1} 行，${block.xs.length-1} 列`);
        if(block.borderless===true&&mode==="layout")grid.classList.add("borderless66");
        for(const cell of block.cells)addSlot(grid,block,cell);root.append(grid);
      }else addSlot(root,block);
    }
    if(!items.length&&!ui.preview.preview)root.append(dom("div","empty66","暂无文字，可插入文字框或表格"));
    paper.replaceChildren(root);size();controls();
  }
  function update(){
    cancelDrag();
    plain.hidden=editing();view.hidden=!editing();drawing=null;
    if(editing()){plain.value=P.plain(model);render();countChars();}
    else {activate(null);controls();}
  }
  function switchMode(next){
    if(!model)return;
    const old=selected?.node;mode=next;format.value="raw";applyFormat();
    const pick=items.find(t=>t.node===old);if(pick)focus(pick);else view.scrollTo(0,0);
  }
  function setStyle(delta){
    if(!editing()||!selected||composition)return;
    const [a,b]=range;const {node,el}=selected;before();
    if(delta.align)node.align=delta.align;else P.format(node,a,b,delta);
    paint(selected);el.focus({preventScroll:true});setRange(a,b);change();
  }
  function insert(text){
    if(!model||composition||!ui.preview)return false;
    if(!editing()){
      if(plain.readOnly)return false;plain.focus({preventScroll:true});
      plain.setRangeText(text,plain.selectionStart,plain.selectionEnd,"end");plain.dispatchEvent(new Event("input"));return true;
    }
    if(!selected)return false;
    const {node,el}=selected,[a,b]=range;before();
    P.replace(node,node.text.slice(0,a)+text+node.text.slice(b));
    paint(selected);el.focus({preventScroll:true});setRange(a+text.length);change();return true;
  }
  function coord(e){
    const r=paper.getBoundingClientRect();return [inRange((e.clientX-r.left)*model.width/r.width,0,model.width),inRange((e.clientY-r.top)*model.height/r.height,0,model.height)];
  }
  function movable(entry){
    return mode==="layout"&&!entry.cell&&["line","paragraph","box"].includes(entry.block.kind);
  }
  // Use the status strip when either grip would cover a neighbour or be clipped.
  // Compare model bounds instead of reading layout for every OCR cell on scroll.
  let gripTick=0;
  function positionGrips(){
    if(gripTick||!selected?.grips)return;
    gripTick=requestAnimationFrame(()=>{
      gripTick=0;if(!selected?.grips||!editing()||drawing)return;
      const {holder,block,grips}=selected, r=holder.getBoundingClientRect(), p=paper.getBoundingClientRect();
      const v=view.getBoundingClientRect(), size=grips[0].offsetWidth, gap=3;
      const offset=Math.min(0,(r.height-size)/2);
      const points=[[r.left-gap-size,r.top+offset],[r.right+gap,r.bottom-size-offset]];
      const dock=points.some(([x,y])=>{
        if(x<v.left+gap||y<v.top+gap||x+size+gap>v.left+view.clientWidth||y+size+gap>v.top+view.clientHeight)return true;
        const sx=model.width/p.width,sy=model.height/p.height, l=(x-p.left)*sx,t=(y-p.top)*sy;
        return model.blocks.some(b=>b!==block&&b.box[0]<l+size*sx&&b.box[2]>l&&b.box[1]<t+size*sy&&b.box[3]>t);
      });
      const parent=dock?gripDock:holder;
      if(grips[0].parentNode!==parent){
        const active=document.activeElement;parent.append(...grips);
        if(grips.includes(active))active.focus({preventScroll:true});
      }
      if(!dock)grips.forEach((btn,i)=>{
        btn.style.left=points[i][0]-r.left+"px";btn.style.top=points[i][1]-r.top+"px";
      });
    });
  }
  function grip(entry,type){
    const move=type==="move", btn=dom("button","handle66 "+type);
    btn.type="button";btn.title=(move?"移动文字框 (F2)":"调整大小 (Shift+F2)")+"，用方向键微调，Enter 返回文字";
    btn.setAttribute("aria-label",btn.title);btn.setAttribute("aria-keyshortcuts",move?"F2":"Shift+F2");
    btn.innerHTML=icon(move?"mask":"fit");
    btn.onpointerdown=e=>{
      if(e.button!==0||!e.isPrimary||drag||composition||!editing())return;
      e.preventDefault();readRange();btn.focus({preventScroll:true});
      drag={type,entry,rect:entry.block.box,start:[e.clientX,e.clientY],id:e.pointerId};
      paper.setPointerCapture(e.pointerId);
    };
    btn.onkeydown=e=>{
      if(drag||e.isComposing||e.metaKey||e.ctrlKey||e.altKey||!editing())return;
      if(e.key==="Enter"||e.key==="Escape"){
        e.preventDefault();entry.el.focus({preventScroll:true});setRange(...range);return;
      }
      if(!e.key.startsWith("Arrow"))return;
      e.preventDefault();e.stopPropagation();
      const d=model.width*(e.shiftKey ? .02 : .004);
      const dx=e.key==="ArrowLeft"?-d:e.key==="ArrowRight"?d:0,dy=e.key==="ArrowUp"?-d:e.key==="ArrowDown"?d:0;
      commitFrame(entry,type,reshape(type,entry.block.box,dx,dy));
    };
    return btn;
  }
  function reshape(type,rect,dx,dy){
    const [x,y,r,b]=rect,{width:w,height:h}=model;
    // Narrow OCR boxes can be smaller than the minimum for a newly drawn box.
    dx=inRange(dx,type==="move"?-x:Math.min(0,x+w*.04-r),w-r);
    dy=inRange(dy,type==="move"?-y:Math.min(0,y+h*.012-b),h-b);
    return type==="move"?[x+dx,y+dy,r+dx,b+dy]:[x,y,r+dx,b+dy];
  }
  function commitFrame(entry,type,next){
    const {block,holder}=entry, old=block.box, at=model.blocks.indexOf(block);
    if(at<0||!editing()||next.every((n,i)=>n===old[i]))return;
    before();block.box=next;
    if(block.kind!=="box"){
      block.kind=holder.dataset.kind="line";delete block.group;delete block.column67;
    }
    if(type==="move"&&next[1]!==old[1]){
      model.blocks.splice(at,1);P.place(model.blocks,block);
    }
    if(model.blocks[at]!==block){
      const offsets=range;render();activate(items.find(t=>t.block===block));range=offsets;
      selected.grips[0].focus({preventScroll:true});
    }else{
      placement(holder,next);paint(entry,true);
    }
    change();checkFrames();
  }
  function addBlock(block){
    before();P.place(model.blocks,block);drawing=null;render();change();
    const pick=items.find(e=>e.block===block);if(pick)focus(pick);
  }
  function newBox(rect){
    const {width:w,height:h}=model;let [x,y,r,b]=rect;
    const dx=Math.min(w,Math.max(w*.04,r-x<w*.015?w*.35:r-x)),dy=Math.min(h,Math.max(h*.018,b-y<h*.012?h*.06:b-y));
    x=Math.min(w-dx,x);y=Math.min(h-dy,y);
    addBlock(P.piece("",{kind:"box",role:"body",em:w*12/468,box:[x,y,x+dx,y+dy],size:12}));
  }
  paper.addEventListener("pointerdown",e=>{
    if(e.button!==0||!e.isPrimary||drag||!editing())return;
    if(!drawing){if(e.target===paper)activate(null);return;}
    e.preventDefault();e.stopPropagation();
    const ghost=dom("div","rubber66");paper.append(ghost);drag={type:"draw",start:coord(e),id:e.pointerId,ghost};paper.setPointerCapture(e.pointerId);
  },true);
  function dragRect(e){const [x,y]=drag.start,[a,b]=coord(e);return [Math.min(x,a),Math.min(y,b),Math.max(x,a),Math.max(y,b)]}
  function dragFrame(e){
    const dx=e.clientX-drag.start[0],dy=e.clientY-drag.start[1];
    if(Math.hypot(dx,dy)<3)return drag.rect;
    const r=paper.getBoundingClientRect();
    return r.width&&r.height?reshape(drag.type,drag.rect,dx*model.width/r.width,dy*model.height/r.height):drag.rect;
  }
  paper.onpointermove=e=>{
    if(!drag||drag.id!==e.pointerId)return;
    if(drag.ghost){placement(drag.ghost,dragRect(e));return;}
    // Preview only: an autosave or cancelled drag must see the original paragraph.
    placement(drag.entry.holder,dragFrame(e));positionGrips();
  };
  function end(e,commit){
    if(!drag||drag.id!==e.pointerId)return;
    const d=drag, next=commit?(d.ghost?dragRect(e):dragFrame(e)):null;drag=null;
    if(d.ghost){d.ghost.remove();if(commit)newBox(next);return;}
    placement(d.entry.holder,next||d.rect);positionGrips();
    if(commit)commitFrame(d.entry,d.type,next);
  }
  function cancelDrag(){
    if(!drag)return;const pointerId=drag.id;end({pointerId},false);
    if(paper.hasPointerCapture(pointerId))paper.releasePointerCapture(pointerId);
  }
  paper.onpointerup=e=>end(e,true);paper.onpointercancel=paper.onlostpointercapture=e=>end(e,false);
  window.addEventListener("blur",cancelDrag);
  $("box66").onclick=()=>{
    if(mode!=="layout")switchMode("layout");
    if(!editing())return;drawing=!drawing;controls();
    if(drawing){note("在右页单击或拖出文字框，按 Enter 放在中央，Esc 取消");view.focus();}
  };
  const dialog=$("grid-dialog66");
  let gridSelection=null;
  function gridDialog(create){
    if(!editing()||composition||(!create&&!selected?.cell))return;
    const cell=create?null:selected.cell;
    const offset=cell?P.cellBreak(cell.text,range[0]):0;
    gridSelection=cell?{entry:selected,offset}:null;
    $("move-tail66").hidden=!offset;$("split-text66").checked=!!offset;$("cell-hint66").hidden=!!offset;
    $("grid-title66").textContent=create?"插入表格":`第 ${cell.r+1} 行，第 ${cell.c+1} 列`;
    $("new-grid66").hidden=!create;$("change-grid66").hidden=create;
    $("rows66").disabled=$("cols66").disabled=!create;$("create66").hidden=!create;
    dialog.returnValue="cancel";dialog.showModal();
  }
  $("grid66").onpointerdown=()=>readRange();
  $("table66").onclick=()=>gridDialog(true);$("grid66").onclick=()=>gridDialog(false);
  dialog.onclose=guard(async()=>{
    const pick=gridSelection;gridSelection=null;
    const op=dialog.returnValue;if(!model||op==="cancel")return;
    if(op==="create"){
      const rows=+$("rows66").value,cols=+$("cols66").value;
      if(!Number.isInteger(rows)||!Number.isInteger(cols)||rows<1||rows>60||cols<1||cols>24)return;
      if(mode!=="layout")switchMode("layout");
      const {width:w,height:h}=model;const height=Math.min(h*.84,rows*w*.055);
      const anchor=selected?P.boxOf(selected.block,selected.cell)[3]+h*.012:Math.max(h*.08,...model.blocks.map(b=>b.box[3]+h*.012));
      const y=Math.min(h-height-h*.04,anchor);
      addBlock(P.createGrid([w*.09,y,w*.91,y+height],rows,cols));return;
    }
    if(!selected?.cell||pick?.entry!==selected||!editing())return;
    const {block,cell}=selected;
    if(op.startsWith("del")&&!await ask("确认删除？","这会移除选中的整行或整列，原始识别稿不会改变。"))return;
    if(pick.entry!==selected||!editing()||!model.blocks.includes(block))return;
    const table=structuredClone(block),offset=$("split-text66").checked?pick.offset:0;
    const next=P.gridEdit(table,table.cells[block.cells.indexOf(cell)],op,offset,model.width);
    before();Object.assign(block,table);render();change();focus(items.find(t=>t.cell===next),0);
    if(op.startsWith("addCell"))note(offset?"已按光标拆分文字，可按 Ctrl+Z 撤销":"已插入空白单元格，可直接输入");
  });
  $("del66").onclick=guard(async()=>{
    if(!editing()||!selected||!(selected.block.kind==="box"||selected.cell))return;
    const {block}=selected,current=model;
    if(!await ask(block.kind==="table"?"删除整个表格？":"删除文字框？","仅修改校订稿，可用 Ctrl+Z 撤销。")||model!==current)return;
    const at=model.blocks.indexOf(block);if(at<0||selected?.block!==block)return;
    before();model.blocks.splice(at,1);render();change();
  });
  $("font66").onchange=e=>setStyle({font:e.target.value});
  $("size66").onchange=e=>setStyle({size:Number(e.target.value)});
  $("align66").onchange=e=>setStyle({align:e.target.value});
  $("bold66").onclick=()=>setStyle({bold:$("bold66").getAttribute("aria-pressed")!=="true"});
  $("undo66").onclick=()=>travel(undo,redo);$("redo66").onclick=()=>travel(redo,undo);
  $("layout-mode").onclick=()=>switchMode("layout");$("line-mode").onclick=()=>switchMode("lines");
  $("reflow66").onclick=guard(async()=>{
    if(!editing())return;
    const page={...P.output(model),page:ui.page,preview:ui.preview.preview},title=base(ui.active.path);
    await reviews66.flush(ui.active);
    await window.openTypeset66({pages:[page],title,notify:note});
  });
  document.addEventListener("selectionchange",()=>{
    if(!selected||!editing()||document.activeElement!==selected.el)return;
    readRange();controls();
  });
  document.addEventListener("keydown",e=>{
    if(!model||!ui.preview||ui.tab!=="work"||e.isComposing||document.querySelector("dialog[open]"))return;
    if(drag&&e.key==="Escape"){
      e.preventDefault();e.stopImmediatePropagation();cancelDrag();drawing=null;controls();return;
    }
    if(drawing&&["Escape","Enter"].includes(e.key)){
      e.preventDefault();e.stopImmediatePropagation();
      if(e.key==="Enter")newBox([model.width*.325,model.height*.46,model.width*.675,model.height*.52]);
      else {drawing=null;controls();}return;
    }
    if(!e.ctrlKey&&!e.metaKey||e.altKey)return;
    const key=e.key.toLowerCase();
    if(key==="s"){e.preventDefault();$("save").click();return;}
    if(!editing()||e.target.matches("input,textarea,select"))return;
    if(["b","y","z"].includes(key)){
      e.preventDefault();e.stopImmediatePropagation();
      if(key==="b")$("bold66").click();else if(key==="y"||e.shiftKey)travel(redo,undo);else travel(undo,redo);
    }
  });
  view.addEventListener("scroll",()=>{sync(view,original);positionGrips()});original.addEventListener("scroll",()=>sync(original,view));
  view.addEventListener("wheel",e=>{
    if(mode!=="layout"||(!e.ctrlKey&&!e.metaKey)||$("picture").hidden)return;
    e.preventDefault();const a=original.getBoundingClientRect(),b=view.getBoundingClientRect();
    previewView.wheel(e,a.left+e.clientX-b.left,a.top+e.clientY-b.top);
  },{passive:false});
  new ResizeObserver(size).observe(view);
  window.mountIpa66({host:$("ipa66"),insert,notify:note});
  document.fonts.addEventListener("loadingdone",()=>{for(const t of items)paint(t,true);checkFrames()});
  return {reset,prepare,update,size,location,
    start(){mode="layout";format.value="raw";},
    get warnings(){return getPage()?.warnings||[]},
    get model(){return model}};
}
