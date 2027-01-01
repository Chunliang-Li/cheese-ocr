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
const ui={tab:"work",active:null,page:null,areas:[],running:false,paused:false,stop:false,load:0,ratio:1,preview:null};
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
  if(item.state==="ok")return [`${item.rows.length} 页`,Number.isFinite(item.lines)&&`${item.lines} 行`,Number.isFinite(item.seconds)&&`${item.seconds.toFixed(1)} 秒`].filter(Boolean).join(" · ");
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
    if(!ui.running){const remove=btn("close","移出队列",async()=>{});remove.onclick=e=>{e.stopPropagation();guard(async()=>{await reviews66.flush(item);jobs.splice(i,1);if(ui.active===item)await selectItem(jobs[i]||jobs[i-1]);else paintJobs()})()};el.append(remove)}
    queue.append(el);
  });queue.scrollTop=scroll;$("clear").disabled=ui.running||!jobs.length;
  $("start").innerHTML=ui.running?(ui.paused?icon("play")+"继续识别":icon("pause")+"暂停"):icon("play")+(jobs.length>1?`开始识别 (${jobs.length})`:"开始识别");
  $("start").disabled=!!ui.stop;$("cancel").hidden=!ui.running;$("cancel").disabled=!!ui.stop;$("job").hidden=!ui.running;
}
function prepare(path){return {path,rows:[],drafts:new Map(),state:"wait",out:null,stage:""}}
async function selectItem(item,index=0){
  if(ui.active!==item)lineLayer.start();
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
function updateStrategy(){
  const scan=$("strategy").value==="scan";
  $("scan67").hidden=!scan;
  $("info").textContent=!scan?$("strategy").selectedOptions[0].textContent:
    $("restore-layout").checked?"快速文字 · 有线表格、无框词表与段落":"快速文字 · 保留原始文字行";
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
  if(op==="quit"){
    if(pending.size&&!await ask("退出工作台？","将中断正在执行的操作，已写出的结果会保留。"))return;
    const writes=await Promise.allSettled(jobs.map(reviews66.flush));
    const failed=writes.find(r=>r.status==="rejected");
    if(failed&&!await ask("校订未保存，仍要退出？",String(failed.reason)+"。继续退出会放弃未保存的修改。选取消可重试保存或另存本页文字。"))return;
    await invoke("quit");return;
  }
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
  await Promise.all(list.map(reviews66.flush));
  const options={device:$("device").value,strategy:$("strategy").value,dpi:+$("dpi").value,mode:"text",areas:ui.areas,pages:$("pages").value.trim()||null,password:$("password").value};
  const restore=$("restore-layout").checked;
  const symbols={aspiration67:$("aspiration67").value,star67:$("star67").checked,tail67:$("tail67").checked,pinyin67:$("pinyin67").checked};
  if(options.strategy==="scan")Object.assign(options,{restore_layout:restore},symbols);
  if(options.password&&list.length>1){note("请单独识别需要密码的文件");return}
  ui.running=true;ui.paused=false;ui.stop=false;let failed=0,done=0;paintJobs();
  try{
    for(const [i,item] of list.entries()){
      if(ui.stop)break;await reviews66.flush(item);ui.current=item;item.stage="准备中";item.state="run";item.error="";item.id=null;item.rows=[];item.drafts.clear();item.review66=null;if(ui.active===item)lineLayer.start();item.out=null;
      $("progress").removeAttribute("value");progress(item,{},i,list.length);
      if(i===0||ui.active===item)await selectItem(item);
      try{
        const cfg=item.quick?{device:options.device,mode:"text",strategy:"scan",restore_layout:restore,...symbols}:options;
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
// Validate OCR geometry before building editable objects. Never mutate the recognition result.
function setupLineLayer(){
  let page=null;
  // Validate independently of the IPC filter: replay, old pages and bad blocks all
  // take the same fallback path. Commit ownership only after every run is valid.
  function readLayout(layout){
    const {w,h,boxes,blocks,claimed,sliced,warnings}=page, source=ui.preview.text;
    if(layout==null||ui.preview.meta?.restore_layout===false)return;
    if(layout.version!==1||layout.width!==w||layout.height!==h||!Array.isArray(layout.blocks)||
       layout.blocks.length>32768||(ui.preview.meta?.page!=null&&ui.preview.meta.page!==ui.page)){
      warnings.push("页面结构与原页不符，文字按原框显示");return;
    }
    if(Array.isArray(layout.warnings))warnings.push(...layout.warnings.filter(s=>typeof s==="string").slice(0,100));
    const integer=n=>Number.isSafeInteger(n)&&n>=0, positive=n=>Number.isFinite(n)&&n>0;
    const axis=(v,lo,hi)=>Array.isArray(v)&&v.length>=2&&v[0]===lo&&v.at(-1)===hi&&
      v.every((n,i)=>Number.isFinite(n)&&(!i||n>v[i-1]));
    function validGrid(block,validRuns){
      const {xs,ys,cells,box:[x,y,r,b],header_rows:headers,borderless_sides:sides=[]}=block;
      if(!axis(xs,x,r)||!axis(ys,y,b)||!integer(headers)||headers>=ys.length||
         !Array.isArray(sides)||sides.some(s=>s!=="left"&&s!=="right")||!Array.isArray(cells))return false;
      const cols=xs.length-1, count=cols*(ys.length-1);
      if(count>65536||cells.length>count)return false;
      const occupied=new Uint8Array(count);
      for(const cell of cells){
        if(!cell)return false;
        const {r,c,rs,cs,align,vertical=false,diagonal=false,review=false}=cell;
        if(![r,c,rs,cs].every(integer)||!rs||!cs||r+rs>=ys.length||c+cs>=xs.length||
           !["left","right","center"].includes(align)||[vertical,diagonal,review].some(v=>typeof v!=="boolean")||
           !validRuns(cell.runs))return false;
        for(let j=r;j<r+rs;j++)for(let k=c;k<c+cs;k++)if(occupied[j*cols+k]++)return false;
      }
      return !occupied.includes(0);
    }
    function accept(block){
      const box=clippedBox(block?.box,w,h);
      if(!box||box.some((n,k)=>n!==block.box[k]))return false;
      const parts=new Map();
      function validRuns(runs){
        if(!Array.isArray(runs))return false;
        for(const run of runs){
          if(!integer(run?.i)||!integer(run.line??0))return false;
          const {i,a,b}=run, original=source[i];
          if(typeof original!=="string"||!boxes[i]||claimed.has(i))return false;
          if(!parts.has(i))parts.set(i,{chars:Array.from(original),spans:[]});
          const {chars,spans}=parts.get(i);
          if(a===undefined&&b===undefined)spans.push([0,chars.length]);
          else if(integer(a)&&integer(b)&&a<b&&b<=chars.length)spans.push([a,b]);
          else return false;
        }
        return true;
      }
      if(block.kind==="line"){
        if(!validRuns(block.runs)||block.runs.length!==1)return false;
      }else if(!positive(block.em)||block.em>Math.max(w,h))return false;
      else if(block.kind==="table"){
        if(!["model","geometry"].includes(block.source)||!validGrid(block,validRuns)||
           blocks.some(other=>other.kind==="table"&&overlap(box,other.box)>0))return false;
      }else if(block.kind==="paragraph"){
        const {role,pitch,lines}=block;
        if(!["body","heading","note","gloss","example"].includes(role)||!positive(pitch)||!Array.isArray(lines)||!lines.length)return false;
        for(const [j,line] of lines.entries()){
          if(!line||![line.x,line.right,line.baseline].every(Number.isFinite)||line.x<0||line.x>=line.right||line.right>w||
             line.baseline<0||line.baseline>h||Math.abs(line.baseline-lines[0].baseline-j*pitch)>1||
             !validRuns(line.runs)||!line.runs.length)return false;
        }
      }else return false;
      for(const [i,{chars,spans}] of parts){
        spans.sort((a,b)=>a[0]-b[0]);
        if(spans[0][0]!==0||spans.at(-1)[1]!==chars.length||spans.some(([a],j)=>j&&spans[j-1][1]!==a))return false;
        if(spans.length>1){
          if(block.kind!=="table")return false;
          // Offsets are code points, not UTF-16 indices. Keep each grapheme intact.
          const boundaries=new Set([0]);let end=0;
          for(const {segment} of new Intl.Segmenter().segment(source[i]))boundaries.add(end+=Array.from(segment).length);
          if(spans.some(([a])=>!boundaries.has(a)))return false;
        }
      }
      for(const [i,{spans}] of parts){claimed.add(i);if(spans.length>1)sliced.add(i)}
      blocks.push(block);return true;
    }
    let rejected=0;
    for(const block of layout.blocks)if(!accept(block))rejected++;
    if(rejected)warnings.push(`${rejected} 个结构块无效，未接管的文字按原框显示`);
  }
  function overlap([x,y,r,b],[l,t,right,bottom]){
    return Math.max(0,Math.min(r,right)-Math.max(x,l))*Math.max(0,Math.min(b,bottom)-Math.max(y,t));
  }
  // Keep the part of a chart outside a confirmed table, including captions.
  function subtract(box,cut){
    if(!overlap(box,cut))return [box];
    const [x,y,r,b]=box,[l,t,right,bottom]=cut, top=Math.max(t,y),end=Math.min(bottom,b);
    return [[x,y,r,top],[x,end,r,b],[x,top,l,end],[right,top,r,end]].filter(([x,y,r,b])=>x<r&&y<b);
  }
  function preparePage(w,h,boxes,figures,layout){
    page=null;
    if(!(w>0&&h>0&&Number.isFinite(w)&&Number.isFinite(h)))return 0;
    page={w,h,boxes:boxes.map(b=>clippedBox(b,w,h)),blocks:[],claimed:new Set(),sliced:new Set(),warnings:[],showImages:true};
    readLayout(layout);
    const crops=Array.isArray(figures)?figures.map(f=>clippedBox(f?.box,w,h)).filter(Boolean):[];
    const tables=page.blocks.filter(b=>b.kind==="table");
    const visible=crops.map(box=>tables.reduce((pieces,t)=>pieces.flatMap(p=>subtract(p,t.box)),[box])).filter(a=>a.length);
    page.crops=visible.flat();
    return visible.length;
  }
  return createPaper66({preparePage,getPage:()=>page,resetPage:()=>{page=null;}});
}

async function showPage(index){
  const item=ui.active;if(!item||!item.rows[index])return;const row=item.rows[index],ticket=++ui.load;
  $("audits67").hidden=true;
  ui.preview=null;ui.page=null;$("text").readOnly=true;$("text").value="";$("save").disabled=true;previewView.reset();$("marks").replaceChildren();
  $("page").value=String(index);$("prev").disabled=index<=0;$("next").disabled=index>=item.rows.length-1;
  const [p]=await Promise.all([invoke("page",{out:item.out,page:row.page}),reviews66.load(item)]);if(ui.load!==ticket)return;
  if(!Array.isArray(p.text))p.text=[];
  if(!Array.isArray(p.boxes))p.boxes=[];
  ui.preview=p;ui.page=row.page;previewView.load(p.preview);$("save").disabled=false;
  const marks=$("marks");marks.replaceChildren();
  const w=row.width||p.boxes?.reduce((m,b)=>Math.max(m,Number(b?.[2])||0),0)||1;
  const h=row.height||p.boxes?.reduce((m,b)=>Math.max(m,Number(b?.[3])||0),0)||1;
  const figures=lineLayer.prepare(w,h,p.boxes,p.figures,p.layout_v1);
  const changes=p.symbols67||[];$("audits67").hidden=!changes.length;
  $("audits67").textContent=`复核 ${changes.length} 处`;
  p.boxes?.forEach((box,i)=>{
    const el=dom("button"), clipped=clippedBox(box,w,h);marks.append(el);
    if(!clipped){el.hidden=true;return}
    const [l,t,r,b]=clipped;
    el.title=p.text[i]||`第 ${i+1} 框`;el.setAttribute("aria-label",`查看第 ${i+1} 框`);
    el.style.cssText=`left:${100*l/w}%;top:${100*t/h}%;width:${100*(r-l)/w}%;height:${100*(b-t)/h}%`;
    el.onpointerenter=()=>mark(i);el.onpointerleave=()=>mark(-1);
    el.onclick=e=>{const box=el.getBoundingClientRect();lineLayer.location(i,e.detail?Math.max(0,Math.min(1,(e.clientX-box.left)/box.width)):.5)};
  });
  const device=p.meta?.device||item.device, warning=p.meta?.device_note||item.device_note;
  const warnings=[...new Set([...(row.warnings||[]),p.layout_warning,...lineLayer.warnings].filter(Boolean))];
  const cleanGrid=p.layout_v1?.blocks?.filter(b=>b.kind==="table"&&b.borderless).length||0;
  $("pageinfo").textContent=[`${p.text.length} 行`,figures&&`${figures} 图`,row.tables&&`${row.tables} 表`,cleanGrid&&`${cleanGrid} 无框`,device&&displayDevice(device),warnings.length&&"请复核"].filter(Boolean).join("　");
  $("pageinfo").title=[warning,...warnings].filter(Boolean).join("\n");applyFormat();
}
function mark(line){
  $("marks").querySelector(".on")?.classList.remove("on");
  $("marks").children[line]?.classList.add("on");
  const paper=$("line-sheet");
  paper.querySelectorAll(".on").forEach(g=>g.classList.remove("on"));
  if(line>=0)paper.querySelectorAll(`[data-line="${line}"]`).forEach(g=>g.classList.add("on"));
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
  let label=mode==="cpu"?"CPU":mode==="gpu:0"?accelerator:!known?"自动选择 · 检测中":`自动选择 · ${eligible?"优先使用 GPU":"CPU"}`;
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
  choice.textContent=value.available?(value.name?.replace(/^NVIDIA /,"")||"NVIDIA GPU"):"NVIDIA GPU（不可用）";
  if(!value.available&&wasGPU){
    selection.value="auto";localStorage.setItem("ling.device","auto");
    note(`${value.reason||"显卡不可用"} 已切换为自动选择。`);
  }
  $("detect").disabled=false;$("detect").textContent="重新检测";paintDevice();
}

// Only the changed pages cross IPC. Keep the original line breaks, combining marks and page numbers.
async function exportDocument(format){
  const item=ui.active;if(!item?.out||item.state!=="ok"||ui.exporting)return;
  await reviews66.flush(item);
  const isMD=format==="md",isWord=format==="docx",view=$("format").value;
  const plain=["raw","paragraph","flow"],word=[...plain,"md"];
  const keys=isMD?["md"]:isWord?word:[...new Set([view,...plain].filter(k=>plain.includes(k)))];
  const drafts={},formats={},layouts={};
  for(const {page} of item.rows){
    const choices=!isMD&&page===ui.page&&keys.includes(view)?[view,...keys]:keys;
    for(const key of choices){
      const id=`${page}.${key}`;if(!item.drafts.has(id))continue;
      drafts[page]=item.drafts.get(id);formats[page]=key;
      const model=item.review66?.pages.get(page);
      if(isWord&&key==="raw"&&model)layouts[page]=Page66.output(model);
      break;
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
      const selected=formats[ui.page], name=selected==="raw"?"排版校订稿":selected&&$("format").querySelector(`option[value="${selected}"]`).textContent;
      extra=[name&&`第 ${ui.page} 页将采用「${name}」。`,
        "本页优先当前视图；其余按排版校订稿、合并段落、去除换行、Markdown 顺序选用。",
        "排版校订稿保留字体和表格；独立纯文本稿无法对齐时，表格将转为文字。"].filter(Boolean).join("\n");
    }else if(count&&item.drafts.size>count){
      extra=isMD?"不包含纯文本视图的修改。":"同页优先采用当前纯文本视图，其次逐行原文、合并段落、去除换行。Markdown 视图的修改不会合入。";
    }
    $("draft-info").textContent=message+extra;dialog.returnValue="cancel";dialog.showModal();
    const pick=await new Promise(r=>dialog.addEventListener("close",()=>r(dialog.returnValue),{once:true}));
    if(!["original","edited"].includes(pick)||ui.active!==item||item.out!==request.out)return;
    if(pick==="edited"&&count){
      request.drafts=drafts;
      if(isWord){request.draft_formats=formats;if(Object.keys(layouts).length)request.layout_edits=layouts;}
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
  if(item.drafts.size&&!await ask("生成原稿 PDF？","此项使用原识别稿，不含校订。要输出修改后的页面，请改用「重排预览」中的打印或另存 PDF。"))return;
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
function reviewActions67(){
  click("symbol-options67",()=>$("symbol67").showModal());
  click("review-close67",()=>$("revisions67").close());
  click("audits67",()=>{
    const list=$("events67"),labels={asp67:"送气",star67:"星号",tail67:"调值",pinyin67:"拼音"};list.replaceChildren();
    for(const ev of ui.preview?.symbols67||[]){
      const row=dom("button","event67");
      row.append(dom("small","",labels[ev.method]+" · 框 "+(ev.i+1)),dom("span","",ev.old),dom("span","arrow67","→"),dom("span","",ev.new));
      row.onclick=()=>{$("revisions67").close();lineLayer.location(ev.i)};list.append(row);
    }
    $("revisions67").showModal();
  });
}
function preferences(){
  for(const key of ["theme","device","size","family","hotkeys","tray","autocopy","recursive","dpi","skipdone","aspiration67","star67","tail67","pinyin67"]){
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
  const product=`cheese-ocr v${boot.version} · ${boot.gpu?"GPU":"CPU"} · cheeseocrV1.1`;
  document.querySelector(".brand").title=product;
  $("product-version").textContent=product+" · Windows x64";
  all("button.icon[title]").forEach(el=>el.setAttribute("aria-label",el.title));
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
  all("[data-tab]").forEach(b=>b.onclick=()=>tab(b.dataset.tab));
  all("[data-act]").forEach(b=>b.onclick=guard(()=>action(b.dataset.act)));
  $("strategy").onchange=$("restore-layout").onchange=updateStrategy;
  click("output",()=>invoke("open"));click("open",()=>invoke("open",{out:ui.active.out}));
  click("clear",async()=>{await Promise.all(jobs.map(reviews66.flush));jobs.length=0;ui.areas=[];$("area").querySelector("span").textContent="忽略区域";$("password").value="";await selectItem(null)});
  click("start",()=>start());click("cancel",async()=>{ui.stop=true;paintJobs();$("job-msg").textContent="正在停止，已完成的页面会保留";await control("stop")});
  click("side-btn",()=>{const wide=$("work").classList.toggle("wide");$("side-btn").setAttribute("aria-expanded",String(!wide))});
  $("page").onchange=guard(()=>showPage(+$("page").value));
  click("prev",()=>showPage(+$("page").value-1));click("next",()=>showPage(+$("page").value+1));
  $("text").oninput=()=>{if(!ui.preview||$("text").readOnly||$("format").value==="raw")return;ui.active.drafts.set(draftKey(),$("text").value);countChars();reviews66.dirty(ui.active)};
  $("text").onselect=$("text").onclick=$("text").onkeyup=()=>{if($("format").value==="raw")mark($("text").value.slice(0,$("text").selectionStart).split("\n").length-1)};
  $("format").onchange=applyFormat;click("copy",()=>copy($("text").value));$("whole").title="复制完整原始识别稿，不含手动校订";click("whole",async()=>copy(await wholeText(ui.active,$("format").value)));
  click("save",async()=>{if(!ui.preview)return;await reviews66.flush(ui.active);note(ui.active.drafts.size?"已保存校订稿，重新打开识别记录可继续编辑":"本页尚未校订");});
  click("save-page",async()=>{const dest=await invoke("save",{out:ui.active.out,format:$("format").value,text:$("text").value});note("已另存 "+base(dest))});
  click("pdf",()=>pdf("layered"));click("pdftext",()=>pdf("text"));click("generate",generate);$("type").onchange=()=>$("level").disabled=$("type").value!=="QRCode";
  click("copy-code",()=>copy($("decoded").value));click("release",async()=>{
    await invoke("release");lastTask=null;paintDevice();note("已释放本机引擎，下次识别时重新加载");
  });
  click("clear-history",async()=>{if(!await ask("清空本机历史记录？","已导出的文字、图片及所有原件都将保留。"))return;await invoke("clear");await historyView()});
  bindGuide68(()=>ui.tab==="work"&&!$("review").hidden?"review":ui.tab);
  areaTools();await listen("work",relay);
  await listen("incoming",guard(files=>{
    $("overlay").hidden=true;
    if($("guide68").open)return;
    if(!files.length)note("没有可识别的文件");return add(files);
  }));
  await listen("over",v=>$("overlay").hidden=!v||$("guide68").open);
  await listen("shortcut",guard(op=>{
    if(!$("guide68").open||op==="quit")return action(op);
  }));
  await invoke("review_ready");
  document.addEventListener("keydown",e=>{
    if(document.querySelector("dialog[open]"))return;const edit=e.target.isContentEditable||e.target.matches("input,textarea,select,button");
    if(e.ctrlKey&&!e.altKey&&e.key.toLowerCase()==="o"){e.preventDefault();guard(action)("files")}
    if(e.ctrlKey&&!e.altKey&&!edit&&e.key.toLowerCase()==="v"){e.preventDefault();guard(action)("paste")}
    if(!edit&&e.ctrlKey&&e.key==="Enter"&&ui.tab==="work"){e.preventDefault();guard(start)()}
    if(!edit&&ui.tab==="work"&&ui.preview&&["ArrowLeft","ArrowRight"].includes(e.key))$(e.key==="ArrowLeft"?"prev":"next").click();
  });
  reviewActions67();preferences();updateStrategy();tab("work");paintJobs();guard(detectDevices)();
  componentUpdates.bind(boot,invoke,note,async()=>{
    if(ui.running||pending.size)throw Error("请等当前操作完成再更新。");
    try{await Promise.all(jobs.map(reviews66.flush))}
    catch{throw Error("校订稿尚未保存，已暂停更新。请先保存后再试。")}
  });
  window.matchMedia?.("(prefers-color-scheme: dark)").addEventListener?.("change",e=>{
    if($("theme").value==="system")document.documentElement.toggleAttribute("data-dark",e.matches);
  });
  if(boot.boot==="--codes")tab("codes");if(boot.files.length)await add(boot.files);
  if(["--capture","--paste"].includes(boot.boot))await action(boot.boot.slice(2));
}
init().catch(e=>{if($("launch"))$("launch").textContent="工作台启动失败："+String(e);else fail(e)});
