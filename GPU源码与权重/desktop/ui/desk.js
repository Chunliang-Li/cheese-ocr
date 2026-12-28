"use strict";
const $=id=>document.getElementById(id);
const all=selector=>Array.from(document.querySelectorAll(selector));
const invoke=(op,params={})=>window.__TAURI__.core.invoke("dispatch",{req:{...params,op}});
const listen=(name,fn)=>window.__TAURI__.event.listen(name,event=>fn(event.payload));
const icon=name=>`<svg class="ic" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const base=p=>p.split(/[\\/]/).pop();
const uid=()=>crypto.randomUUID();
const jobs=[],pending=new Map();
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
  for(const id of ["pdf","pdftext","whole","md","txt"])$(id).disabled=item.state!=="ok"||!!ui.exporting;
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
async function showPage(index){
  const item=ui.active;if(!item||!item.rows[index])return;const row=item.rows[index],ticket=++ui.load;
  ui.preview=null;ui.page=null;$("text").readOnly=true;$("text").value="";$("save").disabled=true;previewView.reset();$("marks").replaceChildren();
  $("page").value=String(index);$("prev").disabled=index<=0;$("next").disabled=index>=item.rows.length-1;
  const p=await invoke("page",{out:item.out,page:row.page});if(ui.load!==ticket)return;
  ui.preview=p;ui.page=row.page;previewView.load(p.preview);$("save").disabled=false;
  const marks=$("marks");marks.replaceChildren();const w=row.width||p.boxes?.reduce((m,b)=>Math.max(m,b[2]),0)||1,h=row.height||p.boxes?.reduce((m,b)=>Math.max(m,b[3]),0)||1;
  p.boxes?.forEach(([l,t,r,b],i)=>{
    const el=dom("button");el.title=p.text[i]||`第 ${i+1} 框`;el.setAttribute("aria-label",`查看第 ${i+1} 框`);
    el.style.cssText=`left:${100*l/w}%;top:${100*t/h}%;width:${100*(r-l)/w}%;height:${100*(b-t)/h}%`;
    el.onclick=()=>{
      $("format").value="raw";applyFormat();const box=$("text"),lines=box.value.split("\n");
      const a=lines.slice(0,i).reduce((n,s)=>n+s.length+1,0);box.focus();box.setSelectionRange(a,a+(lines[i]||"").length);
      const high=parseFloat(getComputedStyle(box).lineHeight);box.scrollTop=Math.max(0,high*i-box.clientHeight*.38);mark(i);
    };marks.append(el);
  });
  const device=p.meta?.device||item.device, warning=p.meta?.device_note||item.device_note;
  $("pageinfo").textContent=[`${p.text.length} 行`,row.tables&&`${row.tables} 表`,device&&displayDevice(device),row.warnings?.length&&"请复核"].filter(Boolean).join("　");
  $("pageinfo").title=[warning,...(row.warnings||[])].filter(Boolean).join("\n");applyFormat();
}
function mark(line){Array.from($("marks").children).forEach((el,i)=>el.classList.toggle("on",i===line))}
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
}
function countChars(){$("characters").textContent=`${[...$("text").value].length} 字符${ui.active?.drafts.has(draftKey())?" · 校订中":""}`}
// The preview is the only scroll and zoom target. Percentages are relative to the stored JPEG.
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
  }
  function load(preview){
    reset();
    if(!preview){$("no-image").hidden=false;return}
    image.onload=()=>{if(!image.naturalWidth)return;available=true;picture.hidden=false;draw(null)};
    image.onerror=()=>{if(!image.hasAttribute("src"))return;reset();$("no-image").hidden=false};
    image.src=`data:image/jpeg;base64,${preview}`;
  }
  const zoomBy=(factor,x,y)=>draw(ui.ratio*factor,x,y);
  click("zoom",()=>zoomBy(1.25));click("dezoom",()=>zoomBy(.8));
  click("zoom-fit",()=>draw(null));click("scale",()=>draw(1));
  view.addEventListener("wheel",e=>{
    if(!e.ctrlKey&&!e.metaKey)return;
    e.preventDefault();e.stopPropagation();
    const delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?view.clientHeight:1);
    if(delta)zoomBy(Math.exp(-limit(delta,-240,240)*.002),e.clientX,e.clientY);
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
  reset();return {reset,load};
}

let hardware=null,checking=0,previewView,lastTask=null;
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
  const isMD=format==="md", view=$("format").value;
  const keys=isMD?["md"]:[...new Set([view,"raw","paragraph","flow"].filter(k=>["raw","paragraph","flow"].includes(k)))];
  const drafts={}, used=new Set();
  for(const row of item.rows){
    for(const key of keys){
      const id=`${row.page}.${key}`;if(!item.drafts.has(id))continue;
      drafts[row.page]=item.drafts.get(id);used.add(id);break;
    }
  }
  const request={out:item.out,format};
  if(item.drafts.size){
    const dialog=$("draft-dialog"), label=isMD?"Markdown":"TXT";
    $("draft-title").textContent=`导出整份 ${label}`;
    const count=used.size;$("include").hidden=!count;
    const message=count?`可合并 ${count} 页${isMD?" Markdown":"纯文本"}校订内容，其余页面保留原稿。`:"当前校订内容属于另一种格式。可导出识别原稿，或取消后换用另一种格式。";
    const extra=count&&item.drafts.size>count?(isMD?"不包含纯文本视图的修改。":"同页优先采用当前纯文本视图，其次逐行原文、合并段落、去除换行。Markdown 视图的修改不会合入。 "):"";
    $("draft-info").textContent=message+extra;dialog.returnValue="cancel";dialog.showModal();
    const pick=await new Promise(r=>dialog.addEventListener("close",()=>r(dialog.returnValue),{once:true}));
    if(pick==="cancel"||!["original","edited"].includes(pick))return;
    if(pick==="edited")request.drafts=drafts;
  }
  ui.exporting=true;$("txt").disabled=$("md").disabled=true;
  try{const dest=await invoke("export",request);if(dest)note("已导出至 "+dest)}
  finally{ui.exporting=false;$("txt").disabled=$("md").disabled=ui.active?.state!=="ok"}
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
  all("button.icon[title]").forEach(el=>el.setAttribute("aria-label",el.title));
  const full=document.querySelector('[data-mode="structure"]');full.disabled=!boot.full;
  if(!boot.full){full.title="未安装版面与表格识别组件";full.parentElement.title=full.title}
  $("device").querySelector('option[value="gpu:0"]').disabled=!boot.gpu;
  $("directory").textContent=boot.out;previewView=setupPreview();
  click("detect",detectDevices);click("deviceLabel",()=>tab("settings"));
  click("md",()=>exportDocument("md"));click("txt",()=>exportDocument("txt"));
  all("[data-tab]").forEach(b=>b.onclick=()=>tab(b.dataset.tab));all("[data-mode]").forEach(b=>b.onclick=()=>{changeMode(b.dataset.mode);localStorage.setItem("ling.mode",ui.mode)});
  all("[data-act]").forEach(b=>b.onclick=guard(()=>action(b.dataset.act)));$("strategy").onchange=()=>changeMode(ui.mode);
  click("output",()=>invoke("open"));click("open",()=>invoke("open",{out:ui.active.out}));
  click("clear",async()=>{if(jobs.some(j=>j.drafts.size)&&!await ask("清空队列？","未另存的校订内容将被丢弃。已生成文件保留。"))return;jobs.length=0;ui.areas=[];$("area").querySelector("span").textContent="忽略区域";$("password").value="";await selectItem(null)});
  click("start",()=>start());click("cancel",async()=>{ui.stop=true;paintJobs();$("job-msg").textContent="正在停止，已完成的页面会保留";await control("stop")});
  click("side-btn",()=>{const wide=$("work").classList.toggle("wide");$("side-btn").setAttribute("aria-expanded",String(!wide))});
  $("page").onchange=guard(()=>showPage(+$("page").value));
  click("prev",()=>showPage(+$("page").value-1));click("next",()=>showPage(+$("page").value+1));
  $("text").oninput=()=>{ui.active.drafts.set(draftKey(),$("text").value);countChars()};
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
  window.matchMedia?.("(prefers-color-scheme: dark)").addEventListener?.("change",e=>{
    if($("theme").value==="system")document.documentElement.toggleAttribute("data-dark",e.matches);
  });
  if(boot.boot==="--codes")tab("codes");if(boot.files.length)await add(boot.files);
  if(["--capture","--paste"].includes(boot.boot))await action(boot.boot.slice(2));
}
init().catch(e=>{if($("launch"))$("launch").textContent="工作台启动失败："+String(e);else fail(e)});
