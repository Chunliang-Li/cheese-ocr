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
image=Image.new("RGB",(900,1200),"white"); draw=ImageDraw.Draw(image)
texts=["声调与韵母", "第一组　高平调", "第二组　低降调", "例字　妈", "例字　骂", "[ma⁵⁵]", "[ma⁵¹]", "第 8 页"]
boxes=[[295,100,605,168],[80,290,362,330],[515,290,793,330],[80,420,236,460],[515,420,671,460],[80,495,196,533],[515,495,631,533],[406,1100,494,1130]]
for i,(l,t,r,b) in enumerate(boxes):
    f=ImageFont.truetype("C:/Windows/Fonts/msyh.ttc" if i not in (5,6) else "C:/Windows/Fonts/times.ttf",int((b-t)*.92))
    draw.text((l,(t+b)//2),texts[i],font=f,fill="black",anchor="lm")
f=io.BytesIO();image.save(f,format="JPEG")
fixture=dict(text=texts,boxes=boxes,preview=base64.b64encode(f.getvalue()).decode(),forms=[],md="# 声调与韵母")
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path="C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",headless=True,args=["--disable-background-networking","--disable-sync","--no-first-run"])
    try:
        p=browser.new_page(viewport={"width":1220,"height":806});p.set_default_timeout(4000)
        errors=[];p.on("pageerror",lambda x:errors.append(str(x)))
        p.route("**/*",lambda r:r.continue_() if r.request.url.startswith("file://") else r.abort())
        p.add_init_script("window.data="+json.dumps(fixture)+";window.markup="+json.dumps(symbols+panel)+";"+"""
        window.__TAURI__={event:{listen:async()=>{}},core:{invoke:async(_,{req})=>{
          if(req.op==="init")return {files:[],view:window.markup,version:"1.1.0",full:true,gpu:false,out:"Demo"};
          if(req.op==="page"){if(req.page===2)return {...data,text:["缺失坐标"],boxes:[]};if(req.page===3)return {...data,preview:null};return data}
          if(req.op==="tray"||req.op==="hotkeys")return;
          if(req.op==="project"){window.projectCalls.push(req);return}
          if(req.op==="copy"||req.op==="save"){window.sent=req;return "fixture.txt"}
          throw new Error("unexpected call: "+req.op);
        }}};
        """)
        p.goto((desk/"ui/index.html").as_uri());p.wait_for_selector("#credits-open")
        p.click("#choice-manual");assert not p.is_visible("#update-choice")
        p.evaluate("""async()=>{const j=prepare('方言调查示例.pdf');Object.assign(j,{state:'ok',seconds:0,lines:8,out:'mock',rows:[1,2,3].map(page=>({page,width:900,height:1200}))});jobs.push(j);await selectItem(j)}""")
        p.wait_for_function("document.getElementById('image').naturalWidth>0 && document.querySelectorAll('#line-sheet text').length===8")
        def verify():
            d=p.evaluate("""()=>{const a=$('picture').getBoundingClientRect(),b=$('line-sheet').getBoundingClientRect();const dist=[Math.abs(a.height-b.height),Math.abs(a.width-b.width)];for(const g of $('line-sheet').querySelectorAll('[data-line]')){const x=$('marks').children[+g.dataset.line].getBoundingClientRect(),y=g.querySelector('rect').getBoundingClientRect();dist.push(Math.abs(x.y-y.y),Math.abs(x.x-a.x-y.x+b.x))}return Math.max(...dist)}""")
            assert d<1.6,d;print("max geometry deviation",round(d,3))
        assert p.evaluate("Array.from(document.querySelectorAll('[id]')).length===new Set(Array.from(document.querySelectorAll('[id]'),n=>n.id)).size")
        assert p.evaluate("document.querySelector('.pair').children.length===2 && document.querySelectorAll('.result > .footnote').length===1 && $('toast').hidden")
        verify();p.screenshot(path=str(here/"desktop.png"))
        def author_ui(theme):
            assert p.evaluate("$('credits-open').closest('header')!==null && $('credits-open').innerText.includes('鸣谢')")
            assert p.evaluate("[document.querySelector('header'),document.querySelector('footer')].every(el=>el.scrollWidth<=el.clientWidth+1)")
            assert p.evaluate("!document.body.innerText.includes('sumyez233') && !document.getElementById('credits').textContent.includes('sumyez233')")
            p.wait_for_function("Array.from(document.querySelectorAll('img[src=\"author-wechat.png\"]')).length===2 && Array.from(document.querySelectorAll('img[src=\"author-wechat.png\"]')).every(x=>x.naturalWidth===1074 && x.naturalHeight===1431)")
            p.evaluate("window.projectCalls=[]")
            p.click("#credits-open")
            assert p.locator("#credits dt").all_text_contents()==["项目作者","AI 协作","上游项目","运行与界面"]
            assert p.evaluate("$('credits').scrollHeight<=$('credits').clientHeight+1 && $('credits').scrollWidth<=$('credits').clientWidth+1")
            p.screenshot(path=str(here/("thanks"+theme+".png")))
            p.click("#poster-open");assert p.is_visible("#author-dialog img")
            assert p.evaluate("$('author-dialog').scrollHeight <= $('author-dialog').clientHeight+1")
            p.keyboard.press("Escape");assert p.is_visible("#credits") and not p.is_visible("#author-dialog")
            assert p.evaluate("document.activeElement.id==='poster-open' && projectCalls.length===0")
            p.click("#credits [data-project]");p.click("#credits form button");assert not p.is_visible("#credits")
            p.click("#follow-open");p.screenshot(path=str(here/("follow"+theme+".png")))
            assert p.is_visible("#author-dialog img");p.click("#author-dialog form button");assert not p.is_visible("#author-dialog")
            p.click("footer [data-project]");assert p.evaluate("projectCalls")==[{"op":"project"}]*2
            p.click("#credits-open");p.keyboard.press("Escape");assert not p.is_visible("#credits")
        author_ui("-day")
        p.click("#scale");p.wait_for_function("document.getElementById('line-sheet').clientWidth===900");verify()
        p.evaluate("document.getElementById('line-view').scrollTo(130,190)");p.wait_for_function("document.getElementById('viewer').scrollTop===190");verify()
        p.click("#zoom-fit");p.locator("#line-sheet g").nth(5).click();editor=p.locator("#text");assert editor.is_visible()
        assert p.evaluate("$('text').value.substring($('text').selectionStart,$('text').selectionEnd)")==texts[5]
        texts[5]="ŋãː⁵⁵ <字> & 图";content="\n".join(texts);editor.fill(content);p.click("#line-mode")
        assert p.locator("#line-sheet text").nth(5).text_content()==texts[5];p.click("#copy");assert p.evaluate("sent.text")==content
        p.click("#save");assert p.evaluate("sent.text===document.getElementById('text').value&&sent.format==='raw'")
        p.select_option("#format","md"); assert editor.is_visible() and editor.input_value()==fixture["md"]
        p.select_option("#format","raw");assert editor.input_value()==content and not editor.is_visible()
        p.click("#line-mode");editor.fill(content+"\n新增");assert p.is_disabled("#line-mode") and editor.is_visible();editor.fill(content);p.click("#line-mode")
        p.click("#next");assert editor.is_visible() and editor.input_value()=="缺失坐标" and p.is_disabled("#line-mode")
        p.click("#next");assert p.is_visible("#line-sheet") and p.is_visible("#no-image")
        p.select_option("#page","0");p.wait_for_function("document.getElementById('image').naturalWidth>0");assert editor.input_value()==content
        p.emulate_media(reduced_motion="reduce")
        p.set_viewport_size({"width":890,"height":610});p.evaluate("document.documentElement.toggleAttribute('data-dark',true)");p.wait_for_function("document.getElementById('picture').clientHeight<420");verify()
        p.evaluate("$('toast').hidden = true")
        p.screenshot(path=str(here/"small.png"));author_ui("")
        for w in [890,980,981,1050,1051,1080,1220,1450]:
            p.set_viewport_size({"width":w,"height":700})
            assert p.evaluate("[...document.querySelectorAll('.top button')].every(e=>e.scrollWidth<=e.clientWidth+1 && e.getBoundingClientRect().right<=innerWidth)"),w
        assert not errors,errors;print("OK: offline DOM only; no OCR")
    finally:
        print("page errors:",errors);browser.close()
