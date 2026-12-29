from pathlib import Path
import json, re, base64, io
from playwright.sync_api import sync_playwright
from PIL import Image, ImageDraw, ImageFont
here=Path(__file__).parent
desk=here.parent/"desktop"
s=(desk/"src/view.rs").read_text(encoding="utf8")
icons=dict(re.findall(r'\("(\w+)", "([^"]+)"\)',s.split("];",1)[0]))
symbols='<svg class="sprite"><defs>'+"".join(f'<symbol viewBox="0 0 24 24" id="i-{k}"><path d="{v}"/></symbol>' for k,v in icons.items())+"</defs></svg>"
nav="".join(f'<button data-tab="{k}">@{k}@<span>{v}</span></button>' for k,v in zip(["work","clip","codes","history"],["文档识别","截图识别","码图","识别记录"]))
panel=(desk/"src/panel.html").read_text(encoding="utf8").replace("{{nav}}",nav).replace("{{types}}","<option>QRCode</option>")
for k in icons: panel=panel.replace("@"+k+"@",f'<svg class="ic"><use href="#i-{k}"/></svg>')
assert not re.search(r"@[a-z]+@",panel)
feed="https://raw.githubusercontent.com/Chunliang-Li/cheese-ocr-updates/main/manifest.json"
api="https://api.github.com/repos/Chunliang-Li/cheese-ocr-updates/contents/manifest.json?ref=main"
hits=[]
origin="http://tauri.localhost/"
csp=json.loads((desk/"tauri.conf.json").read_text(encoding="utf8"))["app"]["security"]["csp"]
assert csp.count("https://")==2 and feed in csp and api.split("?")[0] in csp
empty=json.loads("{\n  \"schema_version\": 1,\n  \"project\": \"Chunliang-Li/cheese-ocr\",\n  \"channel\": \"stable\",\n  \"full_release\": {\n    \"tag\": \"v1.0.0\",\n    \"url\": \"https://github.com/Chunliang-Li/cheese-ocr/releases/tag/v1.0.0\"\n  },\n  \"updates\": []\n}\n")
def entry(key,ver,platform="all",**options):
    return dict(component=key,version=ver,platform=platform,**options)
sample=dict(empty,updates=[
    entry("frontend","1.1.0"), entry("model","2.9.9"),
    entry("model","2.10.0",variant="cpu",url="https://example.invalid/no"),
    entry("engine","0.9.9"),entry("layout","1.1.0",min_engine="1.7.0"),
    entry("layout","1.1.0",min_engine="1.2.0"),
    entry("model","4.0.0","macos-arm64"),entry("extra","8.0.0"),
    entry("model","3.0.0","windows-x64",variant="gpu"),
    entry("unknown","bad"),entry("model","0-xx","macos-arm64")])
seq=[];unknown=[];replies={"value":empty}
def route(r):
    q=r.request; u=q.url
    if u.startswith(origin):
        name=u.removeprefix(origin)
        if name in ("index.html","desk.js","stage.css","updates.js","author-wechat.png"):
            r.fulfill(path=desk/"ui"/name,headers={"Content-Security-Policy":csp});return
        if name=="favicon.ico":r.fulfill(status=204);return
    if u not in (feed,api):unknown.append(u);r.abort();return
    hits.append((u,q.headers.get("accept")))
    seq.append((q.method,q.post_data,q.headers.get("cookie"),q.headers.get("authorization"),q.headers.get("referer")))
    data=replies["value"];headers={"access-control-allow-origin":"*","cache-control":"no-store"}
    if data=="redirect":r.fulfill(status=302,headers={**headers,"location":"https://example.invalid/no"});return
    if data=="offline":r.abort();return
    if data=="too-big":r.fulfill(status=200,headers=headers,body=" "*65537);return
    if data=="malformed":r.fulfill(status=200,headers=headers,body="[");return
    r.fulfill(status=200,headers=headers,content_type="application/json",body=json.dumps(data))
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path="C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",headless=True,args=["--disable-background-networking","--disable-sync","--no-first-run"])
    try:
        p=browser.new_page(viewport={"width":1220,"height":806});p.set_default_timeout(4000)
        errors=[];p.on("pageerror",lambda x:errors.append(str(x)))
        p.route("**/*",route);p.emulate_media(reduced_motion="reduce")
        p.add_init_script("window.markup="+json.dumps(symbols+panel)+";"+"""
        window.ops=[];window.requests=[];window.hold=false;window.cancelled=0;window.versions=null;
        const originalFetch=window.fetch;
        window.fetch=(url,options)=>{
          const {method,credentials,redirect,referrerPolicy,cache,signal}=options;
          window.requests.push({url,method,credentials,redirect,referrerPolicy,cache});
          if(window.hold)return new Promise((ok,no)=>signal.addEventListener("abort",()=>{window.cancelled++;no(Error("aborted"))}));
          return originalFetch(url,options);
        };
        const realTimer=window.setTimeout;
        window.setTimeout=(fn,ms,...a)=>realTimer(fn,window.fastTimeout&&ms===12000?70:ms,...a);
        window.__TAURI__={event:{listen:async()=>{}},core:{invoke:async(_,{req})=>{
          window.ops.push(req);
          if(req.op==="init")return {files:[],version:"1.1.0",view:window.markup,full:!sessionStorage.partial,gpu:!!sessionStorage.gpu,out:"Demo"};
          if(req.op==="components")return window.stallLocal?new Promise(()=>{}):window.versions;
          if(req.op==="devices")return {available:false,reason:"fixture"};
          if(["tray","hotkeys","update_releases"].includes(req.op))return;
          throw Error("unexpected call "+req.op);
        }}};
        """)
        def load():
            p.goto(origin+"index.html");p.wait_for_selector("#updates-open")
        def idle():
            p.wait_for_selector("#update-retry:enabled",state="attached")
        def done():
            idle();assert p.evaluate("window.requests.length>0")
        def table():return p.locator("#update-rows tr").evaluate_all("rs=>rs.map(r=>Array.from(r.cells,x=>x.textContent))")
        def mode():return p.evaluate("localStorage.getItem('ling.githubUpdates.v1')")
        def settings():p.click("button[data-tab=settings]")
        def shot(name):
            assert p.evaluate("[...document.querySelectorAll('dialog[open],footer,.top')].every(e=>e.scrollWidth<=e.clientWidth+1&&e.scrollHeight<=e.clientHeight+1)"),name
            p.screenshot(path=str(here/("update-"+name+".png")))
        load();p.wait_for_selector("#update-choice");shot("first")
        assert mode() is None and not seq and p.evaluate("!requests.length && document.activeElement.id==='choice-manual'")
        assert p.evaluate("!ops.some(q=>q.op==='components')")
        p.keyboard.press("Escape");assert mode()=="manual" and not seq
        load();assert not p.is_visible("#update-choice");settings();assert not p.is_checked("#update-auto") and not seq
        shot("settings");p.click("#update-now");done();shot("empty")
        assert len(seq)==1 and [r[3] for r in table()]==["暂无单独发布"]*4 and "基线" in p.inner_text("#update-source")
        assert [r[1] for r in table()]==["1.1.0","1.0.0","1.0.0","1.0.0"],table()
        assert "v1.1.0" in p.inner_text("#product-version") and "v1.1.0" in p.inner_text("#update-source")
        assert p.evaluate("requests[0]")==dict(url=feed,method="GET",credentials="omit",redirect="error",referrerPolicy="no-referrer",cache="no-store")
        p.click("#updates form button");assert mode()=="manual"
        replies["value"]=sample;p.click("#update-auto");done();assert mode()=="startup" and not p.is_visible("#updates") and len(seq)==2
        assert "2 项" in p.inner_text("#updates-open");shot("auto")
        p.click("#updates-open");idle();assert len(seq)==2;shot("results")
        assert [r[2] for r in table()]==["1.1.0","0.9.9","2.10.0","1.1.0"],table()
        assert [r[3] for r in table()]==["已是最新版","本机版本较新","有更新","需先升级引擎至 1.7.0"],table()
        p.click("#update-releases");assert p.evaluate("ops.filter(x=>x.op==='update_releases')")==[{"op":"update_releases"}]
        p.keyboard.press("Escape");load();done();assert len(seq)==3 and p.evaluate("requests.length===1 && !document.querySelector('dialog[open]')")
        settings();assert p.is_checked("#update-auto");p.click("#update-auto");assert mode()=="manual"
        load();settings();assert len(seq)==3 and not p.is_checked("#update-auto")
        print("OK: no request before consent, Escape and manual remembered, start once; empty/mixed releases, numerical versions, fixed URL")
        p.evaluate("window.hold=true");p.click("#update-auto");assert p.evaluate("requests.length===1")
        p.click("#update-auto");assert p.evaluate("cancelled===1");assert mode()=="manual" and len(seq)==3
        p.click("#update-now");assert p.evaluate("requests.length===2");assert p.is_disabled("#update-retry")
        p.keyboard.press("Escape");idle();assert p.evaluate("cancelled===2");assert len(seq)==3
        p.evaluate("window.fastTimeout=true");p.click("#updates-open");idle();assert "超时" in p.inner_text("#update-summary")
        p.evaluate("window.hold=false;window.fastTimeout=false");assert "API" in p.inner_text("#update-retry")
        p.click("#update-retry");done();assert hits[-1]==(api,"application/vnd.github.raw+json") and len(seq)==4
        assert "GitHub API" in p.inner_text("#update-source") and "检测完成" in p.inner_text("#update-summary")
        p.evaluate("window.stallLocal=true;window.fastTimeout=true");p.click("#update-retry");idle();assert "超时" in p.inner_text("#update-summary") and len(seq)==4
        p.evaluate("window.stallLocal=false;window.fastTimeout=false");p.keyboard.press("Escape")
        p.evaluate("window.versions={engine:'1.2.0'}");p.click("#update-now");idle()
        assert "本机组件版本" in p.inner_text("#update-summary") and len(seq)==4
        p.evaluate("window.versions={engine:'2.0.0',model:'2.10.0',layout:'0.1.0'}");p.click("#update-retry");idle()
        assert [r[3] for r in table()]==["已是最新版","本机版本较新","已是最新版","有更新"],table()
        assert "基线" not in p.inner_text("#update-source")
        for bad in ["offline","redirect","malformed","too-big",dict(empty,channel="preview"),dict(empty,project="other"),dict(empty,schema_version=True),
                    dict(empty,updates=[entry("engine","1.0.0",min_engine=None)]),dict(empty,updates=[{}])]+[dict(empty,updates=[entry("engine",v)]) for v in ["01.2.3","1.2","v2.3.4","1.0.1000000","0.1.2-beta","2.3.4\n"]]:
            replies["value"]=bad;p.click("#update-retry");idle()
            assert all(r[3]=="未能检测" for r in table()) and "重试" in p.inner_text("#update-retry"),(bad,table())
        shot("error");replies["value"]=sample;p.click("#update-retry");idle();assert table()[3][3]=="有更新"
        replies["value"]=dict(empty,updates=[entry("frontend","1.0.9","windows-x64")])
        p.click("#update-retry");idle();assert table()[0][2:]==["1.0.9","本机版本较新"] and "项更新" not in p.inner_text("#updates-open")
        replies["value"]=dict(empty,updates=[entry("frontend","1.1.1","windows-x64"),entry("frontend","10.0.0","macos-arm64"),entry("model","3.1.0",variant="gpu")])
        p.click("#update-retry");idle();assert table()[0][2:]==["1.1.1","有更新"] and "1 项" in p.inner_text("#updates-open")
        count=len(seq);p.keyboard.press("Escape");p.click("#updates-open");idle();assert len(seq)==count
        replies["value"]=sample
        p.keyboard.press("Escape");p.evaluate("localStorage.removeItem('ling.githubUpdates.v1');localStorage.setItem('ling.theme','dark');sessionStorage.gpu=1;sessionStorage.partial=1")
        count=len(seq);p.set_viewport_size({"width":890,"height":610});load();p.wait_for_selector("#choice-close");shot("first-dark")
        p.click("#choice-close");assert mode()=="manual" and len(seq)==count
        p.evaluate("localStorage.removeItem('ling.githubUpdates.v1')");load();p.click("#choice-auto");done()
        assert mode()=="startup" and not p.is_visible("#updates") and len(seq)==count+1
        p.click("#updates-open");idle();assert table()[2][2]=="3.0.0" and table()[3][1:]==["未安装","—","不适用"],table()
        assert len(seq)==count+1 and "GPU" in p.text_content("#update-source");shot("results-dark")
        replies["value"]="offline";load();done();assert len(seq)==count+2 and p.evaluate("!document.querySelector('dialog[open]') && $('toast').hidden")
        settings();assert "无法读取" in p.text_content("#update-latest");p.click("#update-auto");load();assert mode()=="manual" and len(seq)==count+2
        assert not unknown and not errors,(unknown,errors)
        assert set(seq)=={("GET",None,None,None,None)},seq
        print("OK: cancellation, timeout, malformed feeds, offline, retry, GPU, absent component, dark UI; mocked requests",len(seq))
    finally:
        print("page errors",errors,"other requests",unknown);browser.close()
