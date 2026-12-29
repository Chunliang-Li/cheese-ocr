"use strict";
const $=id=>document.getElementById(id);
const all=selector=>Array.from(document.querySelectorAll(selector));
const invoke=(op,params={})=>window.__TAURI__.core.invoke("dispatch",{req:{...params,op}});
const listen=(name,fn)=>window.__TAURI__.event.listen(name,event=>fn(event.payload));
const icon=name=>`<svg class="ic" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const base=p=>p.split(/[\\/]/).pop();
const uid=()=>crypto.randomUUID();
const jobs=[],pending=new Map();
const exportFormats=["txt","md","docx"];
const labels={work:"文档识别",clip:"截图识别",codes:"条码与二维码",history:"识别记录",settings:"工作台设置"};
const ui={tab:"work",active:null,page:null,mode:"text",areas:[],running:false,paused:false,stop:false,load:0,ratio:1,preview:null};
let boot,timer;
function note(msg){if(!$("toast"))return; $("toast").textContent=String(msg);$("toast").hidden=false;clearTimeout(timer);timer=setTimeout(()=>$("toast").hidden=true,4100)}
function fail(e){if(!String(e).includes("已取消截图"))note(e?.message||String(e))}
const guard=fn=>(...args)=>Promise.resolve().then(()=>fn(...args)).catch(fail);
const click=(id,fn)=>$(id).addEventListener("click",guard(fn));
const command=(op,req={},handle)=>new Promise((resolve,reject)=>{
  const id=uid();pending.set(id,{resolve,reject,handle});
  invoke(op,{...req,id}).then(result=>handle?.({event:"sent",id,...result})).catch(e=>{pending.delete(id);reject(e)});
});
function relay(event){
  const h=pending.get(event.id);if(!h)return;
  h.handle?.(event);
  if(["done","error","cancelled"].includes(event.event)){
    pending.delete(event.id);if(event.event==="done")h.resolve(event);else h.reject(new Error(event.error||"已取消"));
  }
}
function ask(title,explain){
  const dialog=$("confirm");if(dialog.open)return Promise.resolve(false);
  $("confirm-title").textContent=title;$("confirm-text").textContent=explain;dialog.returnValue="cancel";dialog.showModal();
  return new Promise(resolve=>dialog.addEventListener("close",()=>resolve(dialog.returnValue==="ok"),{once:true}));
}
function tab(name){
  ui.tab=name;$("title").textContent=labels[name];all(".pane").forEach(p=>p.classList.toggle("on",p.id===name));
  all("[data-tab]").forEach(p=>{p.classList.toggle("on",p.dataset.tab===name);p.setAttribute("aria-pressed",p.dataset.tab===name)});
  if(name==="history")guard(historyView)();
}
function dom(tag,cls,s){const e=document.createElement(tag);if(cls)e.className=cls;if(s!==undefined)e.textContent=s;return e}
function btn(sym,title,fn){const el=dom("button","icon");el.title=title;el.setAttribute("aria-label",title);el.innerHTML=icon(sym);el.onclick=guard(fn);return el}
function jobTag(item){
  if(item.state==="ok")return `${item.rows.length} 页 · ${item.lines} 行 · ${item.seconds?.toFixed(1)} 秒`;
  if(item.state==="run")return item.stage||"正在识别";
  if(item.state==="error")return item.error;
  if(item.state==="cancelled")return "已停止，已完成页保留";
  return "待识别";
}
function paintJobs(){
  const queue=$("queue"),scroll=queue.scrollTop;queue.replaceChildren();$("count").textContent=jobs.length;
  if(!jobs.length){const empty=dom("div","waiting");empty.innerHTML=icon("list");empty.append(dom("span","","暂未添加文件"));queue.append(empty)}
  jobs.forEach((item,i)=>{
    const el=dom("div","qitem"+(item===ui.active?" on":""));el.tabIndex=0;el.setAttribute("role","button");el.setAttribute("aria-current",item===ui.active);
    el.innerHTML=icon(item.state==="ok"?"check":"paper");el.title=item.error||item.path;
    const info=dom("div","grow");info.append(dom("b","",base(item.path)),dom("small",item.state==="error"?"danger":item.state==="ok"?"good":"",jobTag(item)));el.append(info);
    el.onclick=guard(()=>selectItem(item));el.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();guard(selectItem)(item)}};
    if(!ui.running){const remove=btn("close","移出队列",async()=>{});remove.onclick=e=>{e.stopPropagation();guard(async()=>{if(item.drafts.size&&!await ask("移出文件？","未另存的校订内容将被丢弃。"))return;jobs.splice(i,1);if(ui.active===item)await selectItem(jobs[i]||jobs[i-1]);else paintJobs()})()};el.append(remove)}
    queue.append(el);
  });queue.scrollTop=scroll;$("clear").disabled=ui.running||!jobs.length;
  $("start").innerHTML=ui.running?(ui.paused?icon("play")+"继续识别":icon("pause")+"暂停"):icon("play")+(jobs.length>1?`开始识别 (${jobs.length})`:"开始识别");
  $("start").disabled=!!ui.stop;$("cancel").hidden=!ui.running;$("cancel").disabled=!!ui.stop;$("job").hidden=!ui.running;
}
function prepare(path){return {path,rows:[],drafts:new Map(),state:"wait",out:null,stage:""}}
async function selectItem(item,index=0){
  ui.active=item;ui.page=null;ui.preview=null;++ui.load;paintJobs();
  const ready=item?.rows.length>0;$("review").hidden=!ready;$("welcome").hidden=ready;
  if(!ready){
    previewView.reset();$("work").classList.remove("wide");$("side-btn").setAttribute("aria-expanded","true");
    $("headline").textContent=item?base(item.path):"将文档或图片拖到这里";
    $("hint").textContent=item?(item.error||item.stage||"已加入队列，确认识别选项后点击“开始识别”"):"支持 PDF、电子书与图片，可批量导入";return;
  }
  $("docname").textContent=base(item.path);$("docname").title=item.path;
  $("page").replaceChildren(...item.rows.map((row,i)=>new Option(`第 ${row.page} 页`,i)));
  for(const id of ["pdf","pdftext","whole"])$(id).disabled=item.state!=="ok";
  for(const id of exportFormats)$(id).disabled=item.state!=="ok"||!!ui.exporting;
  await showPage(index);
}
function changeMode(mode){
  ui.mode=mode==="structure"&&boot.full?"structure":"text";
  all("[data-mode]").forEach(b=>{b.classList.toggle("on",b.dataset.mode===ui.mode);b.setAttribute("aria-pressed",b.dataset.mode===ui.mode)});
  $("modes").hidden=$("strategy").value!=="scan";
  $("info").textContent=$("strategy").value!=="scan"?$("strategy").selectedOptions[0].textContent:ui.mode==="structure"?"完整排版包含版面与表格分析":"快速文字保留原始文字行";
}
async function add(paths,{quick=false,force=false}={}){
  $("overlay").hidden=true;if(!paths?.length)return;
  if(ui.tab==="codes"&&!force){await decodePaths(paths);return}
  tab("work");let first=null;const existing=new Set(jobs.map(x=>x.path));
  for(const path of paths){if(existing.has(path))continue;existing.add(path);const j=prepare(path);j.quick=quick;jobs.push(j);first??=j;}
  if(!first){note("文件已在队列中");return}
  if(!ui.running)await selectItem(first);else paintJobs();
  if(quick&&!ui.running)await start([first]);else if(quick)note("已加入队列，当前批次完成后可识别");
}
async function action(op){
  if(op==="open")return invoke("open");
  if(op==="quit"){if((pending.size||jobs.some(j=>j.drafts.size))&&!await ask("退出工作台？","将中断正在执行的操作，未另存的校订内容将丢失。已写出的结果会保留。"))return;await invoke("quit");return}
  if(op==="codes"){tab("codes");return}
  const paths=await invoke(op,{recursive:$("recursive").checked});
  await add(paths,{quick:op==="capture"||op==="paste"});
}
function progress(item,msg,index,total){
  const bar=$("progress");if(msg.id)item.id=msg.id;
  if(msg.event==="sent"){item.out=msg.out;if(ui.stop)guard(control)("stop");else if(ui.paused)guard(control)("pause");return}
  if(msg.event==="phase")item.stage=msg.text;
  if(msg.event==="start"){bar.max=msg.total;bar.value=0;item.stage=`准备识别 ${msg.total} 页`}
  if(msg.event==="page"){
    item.stage=`已完成 ${msg.done} / ${msg.total} 页`;bar.max=msg.total;bar.value=msg.done;item.rows.push(msg);if(item===ui.active)$("next").disabled=+$("page").value>=item.rows.length-1;
    if(item===ui.active && item.out){if(item.rows.length===1)guard(selectItem)(item);else $("page").add(new Option(`第 ${msg.page} 页`,item.rows.length-1))}
  }
  $("job-msg").textContent=`文件 ${index+1}/${total}　${base(item.path)}　${ui.stop?"正在停止":ui.paused?"将在页间暂停":item.stage}`;paintJobs();
}
async function control(control){if(ui.current?.id)await invoke("control",{control,id:ui.current.id})}
async function start(only){
  if(ui.running){ui.paused=!ui.paused;await control(ui.paused?"pause":"resume");$("job-msg").textContent=ui.paused?"当前页结束后暂停，可随时继续":"继续执行";paintJobs();return}
  if(!jobs.length){await action("files");if(!jobs.length)return}
  let list=only||jobs.filter(i=>i.state!=="ok"||!$("skipdone").checked);
  if(!list.length){if(!await ask("重新识别全部文件？","本批已经完成，将另建结果目录，不覆盖已有文件。"))return;list=jobs.slice()}
  if(list.some(x=>x.drafts.size)&&!await ask("继续重新识别？","未保存到磁盘的校订内容将丢失。"))return;
  const options={device:$("device").value,strategy:$("strategy").value,dpi:+$("dpi").value,mode:$("strategy").value==="scan"?ui.mode:"text",areas:ui.areas,pages:$("pages").value.trim()||null,password:$("password").value};
  if(options.password&&list.length>1){note("请单独识别需要密码的文件");return}
  ui.running=true;ui.paused=false;ui.stop=false;let failed=0,done=0;paintJobs();
  try{
    for(const [i,item] of list.entries()){
      if(ui.stop)break;ui.current=item;item.stage="准备中";item.state="run";item.error="";item.id=null;item.rows=[];item.drafts.clear();item.out=null;
      $("progress").removeAttribute("value");progress(item,{},i,list.length);
      if(i===0||ui.active===item)await selectItem(item);
      try{
        const cfg=item.quick?{device:options.device,mode:"text",strategy:"scan"}:options;
        const result=await command("ocr",{...cfg,path:item.path},msg=>progress(item,msg,i,list.length));
        Object.assign(item,result);item.state="ok";item.rows=await invoke("index",{out:item.out});done++;
        lastTask=result;paintDevice();if(result.device_note)note(result.device_note);
        if(item.quick&&$("autocopy").checked)await copy(await invoke("document",{out:item.out}));
      }catch(e){item.error=String(e.message||e);item.stage="";item.state=ui.stop?"cancelled":"error";if(!ui.stop){failed++;note(item.error)}}
      if(ui.active===item)await selectItem(item,Math.min(item.rows.length-1,Math.max(0,+$("page").value||0)));
      ui.current=null;paintJobs();
    }
  }finally{
    $("info").textContent=`${ui.stop?"已停止":"批次结束"} · 成功 ${done} 份${failed?" · 失败 "+failed+" 份":""}`;ui.running=ui.paused=ui.stop=false;ui.current=null;paintJobs();
  }
}
async function copy(value){if(!value)return note("这里还没有文字可复制");await invoke("copy",{text:value});note(`已复制 ${[...value].length} 个字符`)}
function wholeText(item,format){return invoke("document",{out:item.out,format})}
function clippedBox(box,w,h){
  if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite))return null;
  const [l,t,r,b]=box,x=Math.max(0,l),y=Math.max(0,t),right=Math.min(w,r),bottom=Math.min(h,b);
  return right>x&&bottom>y ? [x,y,right,bottom] : null;
}
function editRow(i){
  if(!ui.preview)return;
  if($("format").value!=="raw"){$("format").value="raw";applyFormat()}
  const box=$("text"),lines=box.value.split("\n");
  lineLayer.edit();
  if(lines.length!==ui.preview.text.length||i>=lines.length)return;
  const start=lines.slice(0,i).reduce((n,s)=>n+s.length+1,0);
  box.setSelectionRange(start,start+lines[i].length);
  // Scroll to the selected line even when earlier lines wrap in the editor.
  const mirror=box.cloneNode(false);mirror.removeAttribute("id");mirror.setAttribute("aria-hidden","true");
  const css=getComputedStyle(box);
  mirror.style.cssText=`position:fixed;visibility:hidden;width:${box.clientWidth}px;height:0;min-height:0;overflow:hidden;border:0;padding:${css.padding};font:${css.font};white-space:pre-wrap;overflow-wrap:anywhere;tab-size:4`;
  mirror.value=box.value.slice(0,start)+" ";document.body.append(mirror);
  box.scrollTop=Math.max(0,mirror.scrollHeight-parseFloat(css.paddingBottom)-parseFloat(css.lineHeight)-box.clientHeight*.38);
  mirror.remove();mark(i);
}

// The textarea owns the draft. Projection never changes line breaks, Unicode or exports.
function setupLineLayer(){
  const paper=$("line-sheet"), view=$("line-view"), original=$("viewer"), toggle=$("line-mode"), editor=$("text");
  let preferLayer=true, page=null;
  function svg(tag,attrs){
    const el=document.createElementNS("http://www.w3.org/2000/svg",tag);
    for(const [key,value] of Object.entries(attrs))el.setAttribute(key,String(value));
    return el;
  }
  function sync(from,to){
    if(view.hidden)return;
    // The panes can differ by one pixel. Clamp to avoid a scroll feedback loop.
    for(const [offset,size,client] of [["scrollLeft","scrollWidth","clientWidth"],["scrollTop","scrollHeight","clientHeight"]]){
      const next=Math.min(from[offset],to[size]-to[client]);
      if(Math.abs(to[offset]-next)>.5)to[offset]=next;
    }
  }
  function size(){
    if(!page||view.hidden||!view.clientWidth)return;
    const image=$("picture").getBoundingClientRect();
    const fit=Math.min((view.offsetWidth-30)/page.w,(view.offsetHeight-30)/page.h);
    paper.style.width=`${image.width||page.w*fit}px`;
    paper.style.height=`${image.height||page.h*fit}px`;
    if(image.width)sync(original,view);
  }
  function reset(){
    page=null;paper.replaceChildren();view.hidden=true;toggle.hidden=true;editor.hidden=false;
    $("characters").textContent="";
  }
  function prepare(w,h,boxes,figures){
    if(!(w>0&&h>0&&Number.isFinite(w)&&Number.isFinite(h)))return 0;
    const crops=Array.isArray(figures)?figures.map(f=>clippedBox(f?.box,w,h)).filter(Boolean):[];
    // A picture-only page opens on the images without changing the text editing preference.
    const onlyImages=crops.length>0&&!ui.preview.text.some(s=>s.trim());
    page={w,h,boxes:boxes.map(b=>clippedBox(b,w,h)),crops,onlyImages,showImages:true};
    return crops.length;
  }
  function renderFigures(rows){
    // One local JPEG for all crops. The JPEG can be downsampled; use OCR page units.
    const src=$("image").getAttribute("src");
    if(!src?.startsWith("data:image/jpeg;base64,"))return;
    const defs=svg("defs",{});
    defs.append(svg("image",{id:"line-source",href:src,width:page.w,height:page.h,preserveAspectRatio:"none"}));
    rows.append(defs);
    page.crops.forEach(([x,y,r,b],i)=>{
      const width=r-x,height=b-y;
      const crop=svg("svg",{x,y,width,height,viewBox:`${x} ${y} ${width} ${height}`,
        preserveAspectRatio:"none",overflow:"hidden","data-figure":i,role:"img","aria-label":`第 ${ui.page} 页插图 ${i+1}`});
      crop.append(svg("use",{href:"#line-source","aria-hidden":true}));
      rows.append(crop);
    });
    return true;
  }
  function render(lines){
    paper.setAttribute("viewBox",`0 0 ${page.w} ${page.h}`);
    const rows=document.createDocumentFragment();
    const hasFigures=page.crops.length&&renderFigures(rows);
    lines.forEach((text,i)=>{
      if(!text.trim())return;
      const [x,y,r,b]=page.boxes[i],width=r-x,height=b-y;
      // OCR sometimes reads labels inside a figure. Keep the edit target, not a second print.
      const inFigure=hasFigures&&page.crops.some(([l,t,right,bottom])=>{
        const overlapX=Math.max(0,Math.min(r,right)-Math.max(x,l));
        const overlapY=Math.max(0,Math.min(b,bottom)-Math.max(y,t));
        return overlapX*overlapY>=width*height*.5;
      });
      const g=svg("g",{"data-line":i,role:"button",tabindex:0,"aria-label":`校订第 ${i+1} 行：${text}`});
      const label=svg("title",{});label.textContent=`点击校订第 ${i+1} 行${inFigure?"："+text:""}`;
      g.append(label,svg("rect",{x,y,width,height}));
      if(inFigure)g.setAttribute("data-in-figure","");
      else{
        const row=svg("text",{x,y:y+height/2,"dominant-baseline":"central","font-size":height*.88,
                              textLength:width,lengthAdjust:"spacingAndGlyphs"});
        row.textContent=text;g.append(row);
      }
      g.onfocus=g.onpointerenter=()=>mark(i);g.onpointerleave=()=>mark(-1);
      g.onclick=()=>{if(!window.getSelection()?.toString())editRow(i)};
      g.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();editRow(i)}};
      rows.append(g);
    });
    paper.replaceChildren(rows);size();
  }
  function update(){
    const raw=ui.preview&&$("format").value==="raw";
    const lines=raw?editor.value.split("\n"):[];
    const imagesWithoutText=page?.crops.length&&!editor.value.trim();
    const reason=!raw?"":imagesWithoutText?($("image").hasAttribute("src")?"":"缺少预览图"):
      !page||!page.boxes.length?"缺少行框":
      lines.length!==page.boxes.length?"行数已变":
      lines.some((s,i)=>s.trim()&&!page.boxes[i])?"行框不全":!editor.value.trim()?"暂无文字":"";
    const visible=raw&&!reason&&(page.onlyImages?page.showImages:preferLayer);
    toggle.hidden=!raw;toggle.disabled=!!reason;
    toggle.textContent=reason||(visible?"编辑":"原位预览");
    toggle.title=reason?`${reason}，暂用文本编辑`:(visible?"切换到文字校订":"按原图位置显示文字和插图");
    if(raw&&page?.onlyImages)editor.placeholder=reason==="缺少预览图"?"此页仅含插图，预览图不可用":"此页仅含插图，可在这里添加文字";
    editor.hidden=!!visible;view.hidden=!visible;
    if(visible)render(lines);else paper.replaceChildren();
  }
  function setPreview(on){
    if(page?.onlyImages)page.showImages=on;else preferLayer=on;
    update();
  }
  function edit(){setPreview(false);editor.focus()}
  toggle.onclick=()=>{
    if(!view.hidden){edit();return}
    setPreview(true);view.focus();
  };
  original.addEventListener("scroll",()=>sync(original,view));
  view.addEventListener("scroll",()=>{if(!$("picture").hidden)sync(view,original)});
  view.addEventListener("wheel",e=>{
    if((!e.ctrlKey&&!e.metaKey)||$("picture").hidden)return;
    e.preventDefault();const a=original.getBoundingClientRect(),b=view.getBoundingClientRect();
    previewView.wheel(e,a.left+e.clientX-b.left,a.top+e.clientY-b.top);
  },{passive:false});
  new ResizeObserver(size).observe(view);
  return {reset,prepare,update,edit,size};
}

async function showPage(index){
  const item=ui.active;if(!item||!item.rows[index])return;const row=item.rows[index],ticket=++ui.load;
  ui.preview=null;ui.page=null;$("text").readOnly=true;$("text").value="";$("save").disabled=true;previewView.reset();$("marks").replaceChildren();
  $("page").value=String(index);$("prev").disabled=index<=0;$("next").disabled=index>=item.rows.length-1;
  const p=await invoke("page",{out:item.out,page:row.page});if(ui.load!==ticket)return;
  if(!Array.isArray(p.text))p.text=[];
  if(!Array.isArray(p.boxes))p.boxes=[];
  ui.preview=p;ui.page=row.page;previewView.load(p.preview);$("save").disabled=false;
  const marks=$("marks");marks.replaceChildren();
  const w=row.width||p.boxes?.reduce((m,b)=>Math.max(m,Number(b?.[2])||0),0)||1;
  const h=row.height||p.boxes?.reduce((m,b)=>Math.max(m,Number(b?.[3])||0),0)||1;
  const figures=lineLayer.prepare(row.width,row.height,p.boxes,p.figures);
  p.boxes?.forEach((box,i)=>{
    const el=dom("button"), clipped=clippedBox(box,w,h);marks.append(el);
    if(!clipped){el.hidden=true;return}
    const [l,t,r,b]=clipped;
    el.title=p.text[i]||`第 ${i+1} 框`;el.setAttribute("aria-label",`查看第 ${i+1} 框`);
    el.style.cssText=`left:${100*l/w}%;top:${100*t/h}%;width:${100*(r-l)/w}%;height:${100*(b-t)/h}%`;
    el.onpointerenter=()=>mark(i);el.onpointerleave=()=>mark(-1);
    el.onclick=()=>editRow(i);
  });
  const device=p.meta?.device||item.device, warning=p.meta?.device_note||item.device_note;
  $("pageinfo").textContent=[`${p.text.length} 行`,figures&&`${figures} 图`,row.tables&&`${row.tables} 表`,device&&displayDevice(device),row.warnings?.length&&"请复核"].filter(Boolean).join("　");
  $("pageinfo").title=[warning,...(row.warnings||[])].filter(Boolean).join("\n");applyFormat();
}
function mark(line){
  $("marks").querySelector(".on")?.classList.remove("on");
  $("marks").children[line]?.classList.add("on");
  const paper=$("line-sheet");
  paper.querySelector(".on")?.classList.remove("on");
  if(line>=0)paper.querySelector(`[data-line="${line}"]`)?.classList.add("on");
}
function draftKey(){return `${ui.page}.${$("format").value}`}
function paragraphs(raw){
  const output=[];for(const line of raw){
    const prev=output.at(-1);if(!prev||!line||/[。！？；：.!?…]$/u.test(prev.trim())||/^\s/u.test(line))output.push(line);
    else output[output.length-1]+=(/[a-zA-Z]$/.test(prev)&&/^[a-zA-Z]/.test(line)?" ":"")+line;
  }return output.join("\n");
}
function applyFormat(){
  const p=ui.preview;if(!p)return;const format=$("format").value;let contents=p.text.join("\n");
  if(format==="md")contents=p.md;
  if(format==="flow")contents=p.text.join("");
  if(format==="paragraph")contents=paragraphs(p.text);
  if(format==="codes")contents=p.forms.flatMap(row=>row.forms.map(f=>`框 ${row.box} · ${f.offset+1}　${f.text}　${f.form}　${f.codes.join(" ")}`)).join("\n");
  $("text").value=ui.active.drafts.get(draftKey())??contents;$("text").readOnly=format==="codes";$("text").placeholder=format==="codes"?"此页未检出组合附标":"此页未检出文字";countChars();mark(-1);
  lineLayer.update();
}
function countChars(){$("characters").textContent=`${[...$("text").value].length} 字符${ui.active?.drafts.has(draftKey())?" · 校订中":""}`}
// Both panes share the rendered size and one zoom anchor.
function setupPreview(){
  const view=$("viewer"), picture=$("picture"), image=$("image");
  let fit=true, drag=null, ignoreClick=false, available=false;
  const bounds=()=>({w:image.naturalWidth,h:image.naturalHeight});
  const limit=(v,min,max)=>Math.max(min,Math.min(v,max));
  const reset=()=>{
    fit=true;available=false;drag=null;ignoreClick=false;
    image.removeAttribute("src");picture.style.width="0px";picture.hidden=true;
    view.scrollTo?.(0,0);view.classList.remove("can-pan","panning");
    $("no-image").hidden=true;$("scale").textContent="—";
    for(const id of ["scale","zoom","dezoom","zoom-fit"])$(id).disabled=true;
  };
  function draw(target,clientX,clientY){
    const {w,h}=bounds();if(!available||!w||!h||!view.clientWidth||!view.clientHeight)return;
    const frame=view.getBoundingClientRect(), box=picture.getBoundingClientRect();
    const x=(clientX??frame.left+view.clientWidth/2)-frame.left;
    const y=(clientY??frame.top+view.clientHeight/2)-frame.top;
    const u=box.width?limit((x+frame.left-box.left)/box.width,0,1):.5;
    const v=box.height?limit((y+frame.top-box.top)/box.height,0,1):.5;
    fit=target==null;
    const fitScale=Math.min((view.offsetWidth-30)/w,(view.offsetHeight-30)/h,1);
    const minimum=Math.min(.1,Math.max(.001,fitScale));
    ui.ratio=limit(fit?fitScale:target,minimum,8);
    picture.style.width=`${ui.ratio*w}px`;
    const newBox=picture.getBoundingClientRect();
    view.scrollLeft=fit?0:view.scrollLeft+newBox.left-frame.left+newBox.width*u-x;
    view.scrollTop=fit?0:view.scrollTop+newBox.top-frame.top+newBox.height*v-y;
    $("scale").textContent=`${Math.round(ui.ratio*100)}%`;
    $("zoom").disabled=ui.ratio>=8;$("dezoom").disabled=ui.ratio<=minimum;
    $("zoom-fit").disabled=$("scale").disabled=false;
    view.classList.toggle("can-pan",view.scrollWidth>view.clientWidth+1||view.scrollHeight>view.clientHeight+1);
    lineLayer.size();
  }
  function load(preview){
    reset();
    if(!preview){$("no-image").hidden=false;return}
    image.onload=()=>{if(!image.naturalWidth)return;available=true;picture.hidden=false;draw(null)};
    image.onerror=()=>{if(!image.hasAttribute("src"))return;reset();lineLayer.update();$("no-image").hidden=false};
    image.src=`data:image/jpeg;base64,${preview}`;
  }
  const zoomBy=(factor,x,y)=>draw(ui.ratio*factor,x,y);
  click("zoom",()=>zoomBy(1.25));click("dezoom",()=>zoomBy(.8));
  click("zoom-fit",()=>draw(null));click("scale",()=>draw(1));
  function wheel(e,x,y){
    const delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?view.clientHeight:1);
    if(delta)zoomBy(Math.exp(-limit(delta,-240,240)*.002),x,y);
  }
  view.addEventListener("wheel",e=>{
    if(!e.ctrlKey&&!e.metaKey)return;
    e.preventDefault();e.stopPropagation();wheel(e,e.clientX,e.clientY);
  },{passive:false});
  view.addEventListener("dblclick",e=>{
    if(e.target.closest("#marks button"))return;
    if(fit)draw(Math.max(1,ui.ratio*2),e.clientX,e.clientY);else draw(null);
  });
  view.addEventListener("pointerdown",e=>{
    ignoreClick=false;
    if(drag||!e.isPrimary||![0,1].includes(e.button)||!view.classList.contains("can-pan"))return;
    const r=view.getBoundingClientRect();
    if(e.clientX-r.left>=view.clientWidth||e.clientY-r.top>=view.clientHeight)return;
    if(e.button===1)e.preventDefault();
    drag={x:e.clientX,y:e.clientY,id:e.pointerId,left:view.scrollLeft,top:view.scrollTop,moved:false};
  });
  view.addEventListener("pointermove",e=>{
    if(!drag||drag.id!==e.pointerId)return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(!drag.moved && Math.hypot(dx,dy)<4)return;
    if(!drag.moved){drag.moved=true;view.setPointerCapture(e.pointerId);view.classList.add("panning")}
    view.scrollTo(drag.left-dx,drag.top-dy);
  });
  const end=e=>{
    if(drag?.id!==e.pointerId)return;
    ignoreClick=drag.moved;drag=null;view.classList.remove("panning");
  };
  view.addEventListener("pointerleave",e=>{if(!drag?.moved)end(e)});
  for(const name of ["pointerup","pointercancel","lostpointercapture"])view.addEventListener(name,end);
  view.addEventListener("click",e=>{if(ignoreClick&&e.detail){e.preventDefault();e.stopImmediatePropagation()}ignoreClick=false},true);
  document.addEventListener("keydown",e=>{
    if(!(e.ctrlKey||e.metaKey)||e.altKey||ui.tab!=="work"||!available||$("review").hidden||document.querySelector("dialog[open]"))return;
    if(!["+","=","-","0"].includes(e.key))return;
    e.preventDefault();if(e.key==="0")draw(null);else zoomBy(e.key==="-" ? .8 : 1.25);
  });
  if(window.ResizeObserver)new window.ResizeObserver(()=>{
    if(!available||!view.clientWidth)return;
    if(fit)draw(null);else view.classList.toggle("can-pan",view.scrollWidth>view.clientWidth+1||view.scrollHeight>view.clientHeight+1);
  }).observe(view);
  reset();return {reset(){reset();lineLayer.reset()},load,wheel};
}

let hardware=null,checking=0,previewView,lineLayer,lastTask=null;
const displayDevice=value=>({"gpu:0":"NVIDIA GPU",cpu:"CPU",native:"文档原文"})[value]||value||"本机";
function paintDevice(){
  const mode=$("device").value, badge=$("deviceLabel");
  const accelerator=hardware?.name||"NVIDIA GPU";
  const known=hardware!==null, eligible=hardware?.available===true;
  let label=mode==="cpu"?"CPU":mode==="gpu:0"?accelerator:!known?"自动选择 · 检测中":`自动选择 · ${eligible?accelerator:"CPU"}`;
  const warning=lastTask?.device_note||"";
  const unavailable=!!(boot.gpu&&known&&!eligible&&mode!=="cpu");
  if(lastTask?.device)label=`本次使用 ${lastTask.device==="gpu:0"?accelerator:displayDevice(lastTask.device)}`;
  if(warning)label+=` · ${warning}`;else if(unavailable)label+=` · ${hardware.reason||"显卡不可用"}`;
  badge.textContent=label;badge.title=[label,hardware?.detail,"点击查看设备设置"].filter(Boolean).join("\n");
  badge.classList.toggle("caution",!!warning||unavailable);
  $("hardware-title").textContent=!known?"正在检测本机设备…":eligible?accelerator:boot.gpu?`${hardware.name||"显卡"}不可用，自动识别将使用 CPU`:"使用 CPU 识别";
  const detail=[hardware?.reason,hardware?.detail,warning&&`上次任务：${warning}`].filter(Boolean);
  $("hardware-detail").textContent=[...new Set(detail)].join(" ");
}

async function detectDevices(){
  const ticket=++checking, selection=$("device"), choice=selection.querySelector('option[value="gpu:0"]');
  const desired=selection.value;
  $("detect").disabled=true;$("detect").textContent="检测中…";
  let value;
  try{
    value=boot.gpu?await invoke("devices"):{available:false,name:"",reason:"未安装 NVIDIA 运行组件。",detail:"本机使用 CPU，无需独立显卡。"};
    if(typeof value?.available!=="boolean")throw Error("未获得设备信息");
  }catch(e){value={available:false,reason:"无法确认显卡状态。",detail:String(e?.message||e)}}
  if(checking!==ticket)return;
  const wasGPU=selection.value==="gpu:0"||(desired==="gpu:0"&&!selection.value);
  hardware=value;choice.disabled=!value.available;
  choice.textContent=value.available?(value.name||"NVIDIA GPU"):"NVIDIA GPU（不可用）";
  if(!value.available&&wasGPU){
    selection.value="auto";localStorage.setItem("ling.device","auto");
    note(`${value.reason||"显卡不可用"} 已切换为自动选择。`);
  }
  $("detect").disabled=false;$("detect").textContent="重新检测";paintDevice();
}

// Only the changed pages cross IPC. Keep the original line breaks, combining marks and page numbers.
async function exportDocument(format){
  const item=ui.active;if(!item?.out||item.state!=="ok"||ui.exporting)return;
  const isMD=format==="md",isWord=format==="docx",view=$("format").value;
  const plain=["raw","paragraph","flow"],word=["md",...plain];
  const keys=isMD?["md"]:isWord?word:[...new Set([view,...plain].filter(k=>plain.includes(k)))];
  const drafts={},formats={};
  for(const {page} of item.rows){
    const choices=isWord&&page===ui.page&&word.includes(view)?[view,...word]:keys;
    for(const key of choices){
      const id=`${page}.${key}`;if(!item.drafts.has(id))continue;
      drafts[page]=item.drafts.get(id);formats[page]=key;break;
    }
  }
  const request={out:item.out,format};
  if(item.drafts.size){
    const dialog=$("draft-dialog"), label=isWord?"Word 文档（.docx）":isMD?"Markdown":"TXT";
    if(dialog.open)return;
    $("draft-title").textContent=`导出整份 ${label}`;
    const count=Object.keys(drafts).length;$("include").hidden=!count;
    const kind=isWord?"":isMD?" Markdown":"纯文本";
    const message=count?`可合并 ${count} 页${kind}校订内容，其余页面保留原稿。`:"当前校订内容属于另一种格式。可导出识别原稿，或取消后换用另一种格式。";
    let extra="";
    if(isWord&&count){
      const selected=formats[ui.page], name=selected&&$("format").querySelector(`option[value="${selected}"]`).textContent;
      extra=[name&&`第 ${ui.page} 页将采用「${name}」校订稿。`,
        "当前页优先使用当前视图的校订稿。若该视图未校订，则和其他页一样，依次选用 Markdown、逐行原文、合并段落、去除换行。",
        "纯文本校订无法对齐时，表格将转为文字，插图附在该页末尾。"].filter(Boolean).join("\n");
    }else if(count&&item.drafts.size>count){
      extra=isMD?"不包含纯文本视图的修改。":"同页优先采用当前纯文本视图，其次逐行原文、合并段落、去除换行。Markdown 视图的修改不会合入。";
    }
    $("draft-info").textContent=message+extra;dialog.returnValue="cancel";dialog.showModal();
    const pick=await new Promise(r=>dialog.addEventListener("close",()=>r(dialog.returnValue),{once:true}));
    if(!["original","edited"].includes(pick)||ui.active!==item||item.out!==request.out)return;
    if(pick==="edited"&&count){
      request.drafts=drafts;
      if(isWord)request.draft_formats=formats;
    }
  }
  ui.exporting=true;for(const id of exportFormats)$(id).disabled=true;
  if(isWord)note("正在导出 Word 文档…");
  try{
    const dest=await invoke("export",request);
    if(dest)note("已导出至 "+dest);else if(isWord)note("已取消 Word 导出");
  }finally{
    ui.exporting=false;for(const id of exportFormats)$(id).disabled=ui.active?.state!=="ok";
  }
}

async function pdf(mode){
  const item=ui.active;if(!item?.out)return;const password=$("password").value;
  const button=$(mode==="text"?"pdftext":"pdf");button.disabled=true;note("正在从识别结果生成 PDF…");
  try{const answer=await command("searchable",{path:item.path,out:item.out,pdf_mode:mode,password});note(`已保存 ${base(answer.file)}`)}finally{button.disabled=false}
}
async function decodePaths(paths){
  const results=[];$("decoded").value="正在本机读码…";
  for(const path of paths){
    try{const r=await command("decode",{path});for(const c of r.codes)results.push({path,...c})}
    catch(e){results.push({path,format:"无法读取",text:String(e.message||e)})}
  }
  $("decoded").value=results.length===1?results[0].text:results.map(c=>`${base(c.path)} · ${c.format}\n${c.text}`).join("\n\n");
  note(results.length?`共 ${results.length} 条结果`:"未检出条码，请尝试清晰、完整的码图");
}
async function generate(){
  const msg=$("encode").value;if(!msg.trim())return note("请输入要编码的内容");
  $("generate").disabled=true;$("generated").hidden=true;try{
    const r=await command("generate",{text:msg,level:$("level").value,kind:$("type").value});
    $("generated").src="data:image/png;base64,"+r.png;$("generated").hidden=false;note(`已保存 ${base(r.file)}`);
  }finally{$("generate").disabled=false}
}
async function historyView(){
  const records=await invoke("history");const list=$("records");list.replaceChildren();
  for(const r of records){
    const row=dom("div","recent");const info=dom("div","grow");info.append(dom("b","",base(r.path)),dom("small","",`${r.when}　${r.pages} 页　${r.lines} 行　${displayDevice(r.device)}`));info.title=[r.path,r.device_note].filter(Boolean).join("\n");
    const read=dom("button","","校对");read.onclick=guard(async()=>{
      let entry=jobs.find(j=>j.out===r.out);if(!entry){entry={...prepare(r.path),...r,state:"ok",rows:await invoke("index",{out:r.out})};jobs.push(entry)}
      tab("work");await selectItem(entry);
    });row.append(info,read,btn("folder","打开结果文件夹",()=>invoke("open",{out:r.out})));list.append(row);
  }
}
function preferences(){
  for(const key of ["theme","device","size","family","hotkeys","tray","autocopy","recursive","dpi","skipdone"]){
    const input=$(key),stored=localStorage.getItem("ling."+key),check=input.type==="checkbox";
    if(stored!==null){if(check)input.checked=stored==="true";else if(Array.from(input.options).some(o=>o.value===stored&&!o.disabled))input.value=stored}
    const update=async()=>{
      try{
        if(key==="hotkeys"||key==="tray")await invoke(key,{enabled:input.checked});
        if(key==="size")document.documentElement.style.setProperty("--size",input.value+"px");
        if(key==="theme"){const dark=input.value==="dark"||input.value==="system"&&matchMedia("(prefers-color-scheme: dark)").matches;document.documentElement.toggleAttribute("data-dark",dark)}
        if(key==="family"){const f={serif:"",sans:"Segoe UI,Microsoft YaHei,sans-serif",mono:"Consolas,Microsoft YaHei,monospace"}[input.value];document.documentElement.style.setProperty("--face",f)}
        if(key==="device"){lastTask=null;paintDevice()}
      }catch(e){if(check)input.checked=false;fail(e)}
      localStorage.setItem("ling."+key,check?input.checked:input.value);
    };input.onchange=guard(update);guard(update)();
  }
}
function areaTools(){
  const el=$("rects"),popup=$("area-dialog");let working=[],start=null;
  const pos=e=>{const box=el.getBoundingClientRect();return [Math.min(1,Math.max(0,(e.clientX-box.left)/box.width)),Math.min(1,Math.max(0,(e.clientY-box.top)/box.height))]};
  const draw=(items=working)=>{el.replaceChildren();for(const [x,y,r,b] of items){const d=dom("div");d.style.cssText=`left:${100*x}%;top:${100*y}%;width:${100*(r-x)}%;height:${100*(b-y)}%`;el.append(d)}};
  const region=e=>{const [l,t]=start,[r,b]=pos(e);return [Math.min(l,r),Math.min(t,b),Math.max(l,r),Math.max(t,b)]};
  el.onpointerdown=e=>{start=pos(e);el.setPointerCapture(e.pointerId)};el.onpointermove=e=>{if(start)draw([...working,region(e)])};
  el.onpointerup=e=>{if(!start)return;const a=region(e);start=null;if(a[2]-a[0]>.002&&a[3]-a[1]>.002)working.push(a);draw()};
  el.onpointercancel=()=>{start=null;draw()};
  click("area",async()=>{if(ui.running)return note("请在开始识别前设置忽略区域");if(!ui.active&&!ui.areas.length)return note("请先添加一份文档或图片");
    start=null;working=ui.areas.slice();$("area-img").removeAttribute("src");popup.showModal();draw();
    if(!ui.active)return;try{const p=await command("preview",{path:ui.active.path,page:1});$("area-img").src="data:image/jpeg;base64,"+p.jpg}catch(e){$("area-img").alt="此文档暂不能预览，可填写相对坐标"}
  });
  click("area-clear",()=>{working=[];draw()});click("area-add",()=>{
    const a=all("#coords input").map(i=>Number(i.value)/100);if(a.some(n=>n<0||n>1||!Number.isFinite(n))||a[2]<=a[0]||a[3]<=a[1]){const field=all("#coords input")[0];field.setCustomValidity("请检查 0–100 范围和坐标顺序");field.reportValidity();field.setCustomValidity("");return}
    working.push(a);draw();
  });click("area-ok",()=>{ui.areas=working;$("area").querySelector("span").textContent=working.length?`忽略区域 (${working.length})`:"忽略区域";popup.close()});click("area-close",()=>popup.close());
}
async function init(){
  boot=await invoke("init");document.body.innerHTML=boot.view;delete boot.view;
  const product=`cheese-ocr v${boot.version}`;
  document.querySelector(".brand").title=product;
  $("product-version").textContent=product+" · Windows x64";
  all("button.icon[title]").forEach(el=>el.setAttribute("aria-label",el.title));
  const full=document.querySelector('[data-mode="structure"]');full.disabled=!boot.full;
  if(!boot.full){full.title="未安装版面与表格识别组件";full.parentElement.title=full.title}
  $("device").querySelector('option[value="gpu:0"]').disabled=!boot.gpu;
  $("directory").textContent=boot.out;lineLayer=setupLineLayer();previewView=setupPreview();
  click("credits-open",()=>{$("project-error").hidden=true;$("credits").showModal()});
  for(const id of ["follow-open","poster-open"])click(id,()=>$("author-dialog").showModal());
  all("[data-project]").forEach(button=>button.onclick=async()=>{
    const message=$("project-error");message.hidden=true;
    try{await invoke("project")}catch(error){
      if(!$("credits").open)return fail(error);
      message.textContent=error?.message||String(error);message.hidden=false;
    }
  });
  click("detect",detectDevices);click("deviceLabel",()=>tab("settings"));
  for(const format of exportFormats)click(format,()=>exportDocument(format));
  all("[data-tab]").forEach(b=>b.onclick=()=>tab(b.dataset.tab));all("[data-mode]").forEach(b=>b.onclick=()=>{changeMode(b.dataset.mode);localStorage.setItem("ling.mode",ui.mode)});
  all("[data-act]").forEach(b=>b.onclick=guard(()=>action(b.dataset.act)));$("strategy").onchange=()=>changeMode(ui.mode);
  click("output",()=>invoke("open"));click("open",()=>invoke("open",{out:ui.active.out}));
  click("clear",async()=>{if(jobs.some(j=>j.drafts.size)&&!await ask("清空队列？","未另存的校订内容将被丢弃。已生成文件保留。"))return;jobs.length=0;ui.areas=[];$("area").querySelector("span").textContent="忽略区域";$("password").value="";await selectItem(null)});
  click("start",()=>start());click("cancel",async()=>{ui.stop=true;paintJobs();$("job-msg").textContent="正在停止，已完成的页面会保留";await control("stop")});
  click("side-btn",()=>{const wide=$("work").classList.toggle("wide");$("side-btn").setAttribute("aria-expanded",String(!wide))});
  $("page").onchange=guard(()=>showPage(+$("page").value));
  click("prev",()=>showPage(+$("page").value-1));click("next",()=>showPage(+$("page").value+1));
  $("text").oninput=()=>{ui.active.drafts.set(draftKey(),$("text").value);countChars();lineLayer.update()};
  $("text").onselect=$("text").onclick=$("text").onkeyup=()=>{if($("format").value==="raw")mark($("text").value.slice(0,$("text").selectionStart).split("\n").length-1)};
  $("format").onchange=applyFormat;click("copy",()=>copy($("text").value));$("whole").title="复制完整原始识别稿，不含手动校订";click("whole",async()=>copy(await wholeText(ui.active,$("format").value)));
  click("save",async()=>{const dest=await invoke("save",{out:ui.active.out,format:$("format").value,text:$("text").value});note("已另存 "+base(dest))});
  click("pdf",()=>pdf("layered"));click("pdftext",()=>pdf("text"));click("generate",generate);$("type").onchange=()=>$("level").disabled=$("type").value!=="QRCode";
  click("copy-code",()=>copy($("decoded").value));click("release",async()=>{
    await invoke("release");lastTask=null;paintDevice();note("已释放本机引擎，下次识别时重新加载");
  });
  click("clear-history",async()=>{if(!await ask("清空本机历史记录？","已导出的文字、图片及所有原件都将保留。"))return;await invoke("clear");await historyView()});
  areaTools();await listen("work",relay);await listen("incoming",guard(files=>{if(!files.length)note("没有可识别的文件");return add(files)}));await listen("over",v=>$("overlay").hidden=!v);await listen("shortcut",guard(action));
  document.addEventListener("keydown",e=>{
    if(document.querySelector("dialog[open]"))return;const edit=e.target.matches("input,textarea,select");
    if(e.ctrlKey&&!e.altKey&&e.key.toLowerCase()==="o"){e.preventDefault();guard(action)("files")}
    if(e.ctrlKey&&!e.altKey&&!edit&&e.key.toLowerCase()==="v"){e.preventDefault();guard(action)("paste")}
    if(e.ctrlKey&&e.key==="Enter"&&ui.tab==="work"){e.preventDefault();guard(start)()}
    if(!edit&&ui.tab==="work"&&ui.preview&&["ArrowLeft","ArrowRight"].includes(e.key))$(e.key==="ArrowLeft"?"prev":"next").click();
  });
  preferences();changeMode(localStorage.getItem("ling.mode")||"text");tab("work");paintJobs();guard(detectDevices)();
  componentUpdates.bind(boot,invoke,note);
  window.matchMedia?.("(prefers-color-scheme: dark)").addEventListener?.("change",e=>{
    if($("theme").value==="system")document.documentElement.toggleAttribute("data-dark",e.matches);
  });
  if(boot.boot==="--codes")tab("codes");if(boot.files.length)await add(boot.files);
  if(["--capture","--paste"].includes(boot.boot))await action(boot.boot.slice(2));
}
init().catch(e=>{if($("launch"))$("launch").textContent="工作台启动失败："+String(e);else fail(e)});
