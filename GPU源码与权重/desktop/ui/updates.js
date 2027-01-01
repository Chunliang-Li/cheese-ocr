"use strict";

// Consent and component comparisons stay on this device. No code or links from the feed run here.
const componentUpdates=(()=>{
  const feed="https://raw.githubusercontent.com/Chunliang-Li/cheese-ocr-updates/main/manifest.json";
  // Never start a second request automatically. Only a deliberate retry uses this URL.
  const api="https://api.github.com/repos/Chunliang-Li/cheese-ocr-updates/contents/manifest.json?ref=main";
  const preference="ling.githubUpdates.v1";
  const names={frontend:"前端界面",engine:"识别引擎",model:"文字识别模型",layout:"版面与表格"};
  const baseline={engine:"1.0.0",model:"1.0.0",layout:"1.0.0"};
  const valid=s=>typeof s==="string"&&/^(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}$/.test(s);
  const object=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
  const invalid="GitHub 更新清单格式不正确，无法比较版本。请稍后重试。";
  const oversized="GitHub 更新清单超过 64 KiB，已停止读取。";
  const offline="无法读取 GitHub 更新清单。请检查网络连接后重试。";
  const localError="无法读取本机组件版本。请检查安装包中的 component-versions.json。";

  function compare(a,b){
    const x=a.split("."),y=b.split(".");
    return x[0]-y[0]||x[1]-y[1]||x[2]-y[2];
  }

  function latest(data,variant){
    if(!object(data)||data.schema_version!==1||data.project!=="Chunliang-Li/cheese-ocr"||
       data.channel!=="stable"||!Array.isArray(data.updates))throw Error(invalid);
    const found=new Map();
    for(const entry of data.updates){
      if(!object(entry)||typeof entry.component!=="string"||!entry.component)throw Error(invalid);
      const {component,platform,variant:target="all",version,min_engine:minimum="0.0.0"}=entry;
      if(!Object.hasOwn(names,component))continue;
      if(typeof platform!=="string"||!platform)throw Error(invalid);
      if(platform!=="all"&&platform!=="windows-x64")continue;
      if(typeof target!=="string"||!target)throw Error(invalid);
      if(target!=="all"&&target!==variant)continue;
      if(!valid(version)||!valid(minimum))throw Error(invalid);
      const last=found.get(component);
      if(!last||compare(version,last.version)>0||
         (version===last.version&&compare(minimum,last.minimum)>0)){
        found.set(component,{version,minimum});
      }
    }
    return found;
  }

  // Detection is read-only. Installation is a separate, user-confirmed native operation.
  function fullOffer(data,variant,installed,releases){
    const release=data.full_release, win=release?.windows, tag=release?.tag;
    if(!object(win)||win.protocol!==1||typeof tag!=="string"||!tag.startsWith("v"))return null;
    const version=tag.slice(1),bytes=win[variant+"_bytes"];
    if(!valid(version)||version!==releases.get("frontend")?.version||compare(version,installed)<=0||
       !Number.isSafeInteger(bytes)||bytes<=0||bytes>24*1024**3||typeof win.sha256!=="string"||
       !/^[0-9a-f]{64}$/.test(win.sha256))return null;
    return {version,bytes};
  }

  async function fetchManifest(signal,viaAPI){
    const limit=64*1024;
    const response=await fetch(viaAPI?api:feed,{method:"GET",credentials:"omit",redirect:"error",
      headers:viaAPI?{Accept:"application/vnd.github.raw+json"}:{},
      referrerPolicy:"no-referrer",cache:"no-store",signal});
    if(response.status!==200||!response.body)throw Error(offline);
    if(Number(response.headers.get("content-length"))>limit)throw Error(oversized);
    const reader=response.body.getReader(),buffer=new Uint8Array(limit);
    let size=0;
    while(true){
      const {value,done}=await reader.read();
      if(done)break;
      if(value.length>limit-size)throw Error(oversized);
      buffer.set(value,size);size+=value.length;
    }
    try{return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(buffer.subarray(0,size)))}
    catch{throw Error(invalid)}
  }

  function bind({gpu,version},invoke,note,prepareInstall){
    const el=id=>document.getElementById(id);
    const panel=el("updates"),choice=el("update-choice"),toggle=el("update-auto");
    const retry=el("update-retry"),open=el("updates-open"),label=open.querySelector("span");
    const variant=gpu?"gpu":"cpu",edition="Windows x64 · "+variant.toUpperCase();
    const summary=el("update-summary"),last=el("update-latest");
    const install=el("update-install"),details=el("update-offer");
    let offer=null;
    let current=null,local=null,usingBaseline=false,alternate=false,viaAPI=false;

    function source(){
      const extra=usingBaseline?"未附独立版本表，引擎和模型按 1.0.0 基线比较。":"";
      const endpoint=viaAPI?"GitHub API":"GitHub";
      el("update-source").textContent=`${edition} · 前端 v${version} · ${endpoint} 稳定清单。${extra}检测不会下载程序；确认安装后才会下载完整包。`;
    }
    function render(releases,pending){
      const body=el("update-rows");body.replaceChildren();
      let count=0,applicable=0;
      for(const [key,name] of Object.entries(names)){
        const installed=local?.[key],release=releases?.get(key);
        const row=body.insertRow(),title=document.createElement("th");
        title.scope="row";title.textContent=name;row.append(title);
        row.insertCell().textContent=installed||"—";
        row.insertCell().textContent=release?.version||"—";
        let result=pending;
        if(releases){
          result="暂无单独发布";
          if(release){
            applicable++;
            const delta=compare(release.version,installed);
            if(delta>0){
              count++;
              const requires=compare(release.minimum,local.engine)>0;
              row.dataset.result=requires?"requires":"new";
              result=requires?"需先升级引擎至 "+release.minimum:"有更新";
            }else result=delta===0?"已是最新版":"本机版本较新";
          }
        }
        row.insertCell().textContent=result;
      }
      source();
      return {count,applicable};
    }
    function status(message,error=false){
      summary.textContent=last.textContent=message;summary.classList.toggle("error",error);
    }
    function badge(count){
      open.classList.toggle("has-updates",count>0);
      label.textContent=count?`有 ${count} 项更新`:"检测更新";
      open.title=count?"查看刚才的检测结果，不会再次联网":"检查各组件的 GitHub 稳定版";
    }
    function cancel(){
      if(!current)return;
      current.controller.abort();current=null;
      alternate=false;retry.textContent="重新检测";
      badge(0);status("检测已取消。");render(null,"未检测");retry.disabled=false;
    }
    async function check(automatic,useAPI=false){
      if(current||install.disabled||automatic&&!toggle.checked)return;
      offer=null;details.hidden=true;
      const controller=new AbortController();
      current={automatic,controller};
      viaAPI=useAPI;alternate=false;retry.textContent="检测中…";
      const timer=setTimeout(()=>controller.abort(),12000);
      const stopped=new Promise((_,reject)=>controller.signal.addEventListener("abort",()=>reject(Error(offline)),{once:true}));
      badge(0);local=null;usingBaseline=false;retry.disabled=true;
      el("release-error").hidden=true;
      status("正在检测各组件的版本…");render(null,"检测中…");
      try{
        const table=await Promise.race([invoke("components").catch(()=>{throw Error(localError)}),stopped]);
        if(current?.controller!==controller)return;
        if(controller.signal.aborted)throw Error(offline);
        usingBaseline=table===null;
        const components=usingBaseline?baseline:table;
        if(!valid(version)||!object(components)||
           !Object.keys(baseline).every(key=>valid(components[key])))throw Error(localError);
        local={...components,frontend:version};render(null,"检测中…");
        const data=await Promise.race([fetchManifest(controller.signal,viaAPI),stopped]);
        if(current?.controller!==controller)return;
        if(controller.signal.aborted)throw Error(offline);
        const releases=latest(data,variant);
        const {count,applicable}=render(releases);
        offer=fullOffer(data,variant,version,releases);
        if(offer){
          const size=(offer.bytes/1048576).toFixed(0);
          el("update-package").textContent=`v${offer.version} · ${variant.toUpperCase()} 完整包 · ${size} MiB`;
          details.hidden=false;
        }
        const message=count?`发现 ${count} 项组件更新。`:applicable?"已发布的适用组件无需更新。":"暂无单独发布的适用组件。";
        const time=new Date().toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit",hour12:false});
        status(`检测完成（${time}）　${message}`);
        badge(count);retry.textContent="重新检测";
      }catch(error){
        if(current?.controller!==controller)return;
        const message=controller.signal.aborted?"连接 GitHub 超时。请稍后重试。":
          [invalid,oversized,localError].includes(error?.message)?error.message:offline;
        alternate=!viaAPI&&![invalid,oversized,localError].includes(message);
        controller.abort();status(message,true);render(null,"未能检测");
        retry.textContent=alternate?"改用 GitHub API 重试":"重试";
      }finally{
        clearTimeout(timer);
        if(current?.controller===controller){current=null;retry.disabled=false}
      }
    }
    function show(refresh){
      el("release-error").hidden=true;
      if(!panel.open)panel.showModal();
      if(refresh)check(false);
    }
    open.onclick=()=>show(!open.classList.contains("has-updates"));
    el("update-now").onclick=()=>show(true);
    install.onclick=async()=>{
      if(!offer||current||install.disabled)return;
      const target=offer;install.disabled=true;retry.disabled=true;
      try{
        await prepareInstall();
        if(!panel.open||target!==offer)return;
        await invoke("install_stable",{version:target.version,api:viaAPI});
        status("已打开安装助手。在助手中确认下载，完成后可启动新版。");
      }catch(error){
        status(String(error?.message||error||"无法打开安装助手，请改用发布页。"),true);
      }finally{install.disabled=false;retry.disabled=!!current}
    };
    retry.onclick=()=>check(false,alternate);
    panel.onclose=()=>{if(!panel.open)cancel()};
    window.addEventListener("pagehide",cancel);
    el("update-releases").onclick=async()=>{
      try{await invoke("update_releases")}catch{el("release-error").hidden=false}
    };

    // Only an explicit opt-in enables the one-shot startup request. No interval or background retries.
    function apply(enabled){
      toggle.checked=enabled;
      if(!enabled&&current?.automatic)cancel();
      el("update-policy").textContent=enabled?
        "开启时和每次启动时各向 GitHub 查询一次，不在后台轮询，不自动下载或安装更新。":
        "仅在手动检测时联网。开启后将立即检查，之后每次启动检查一次。";
    }
    function choose(enabled){
      if(choice.open)choice.close();
      try{localStorage.setItem(preference,enabled?"startup":"manual")}
      catch{
        try{localStorage.removeItem(preference)}catch{}
        apply(false);note("未能保存联网偏好，本次仅手动检测。请检查本地存储设置。");return;
      }
      apply(enabled);
      if(enabled)check(true);
    }
    toggle.onchange=()=>choose(toggle.checked);
    el("choice-manual").onclick=el("choice-close").onclick=()=>choose(false);
    el("choice-auto").onclick=()=>choose(true);
    choice.oncancel=event=>{event.preventDefault();choose(false)};
    window.addEventListener("storage",event=>{
      if(event.key!==preference&&event.key!==null)return;
      if(choice.open)choice.close();
      apply(event.newValue==="startup");
    });
    let saved=null;
    try{saved=localStorage.getItem(preference)}catch{}
    apply(saved==="startup");
    if(saved==="startup")check(true);
    else if(saved!=="manual")choice.showModal();
  }
  return {bind};
})();
