"""Offline synthetic DOM regression: python -B -X utf8 tests/proof_win_ui.py"""
import io
import os
from pathlib import Path
import re
import tempfile
import base64

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
DESK = HERE.parent / "desktop"


def text(path):
    return (DESK / path).read_text(encoding="utf-8")


def panel():
    # Same template expansion as the host, without loading the host or any assets.
    icons = dict(re.findall(r'\("(\w+)", "([^"]+)"\)', text("src/view.rs").split("];", 1)[0]))
    nav = "".join(f'<button data-tab="{k}">@{k}@<span>{label}</span></button>'
                  for k, label in zip(("work", "clip", "codes", "history"), ("文档识别", "截图识别", "码图", "识别记录")))
    html = text("src/panel.html").replace("{{nav}}", nav).replace("{{types}}", "<option>QRCode</option>")
    html = html.replace('src="author-wechat.png"', "")
    sprite = '<svg class="sprite" aria-hidden="true"><defs>'
    for k, path in icons.items():
        sprite += f'<symbol viewBox="0 0 24 24" id="i-{k}"><path d="{path}"/></symbol>'
        html = html.replace(f"@{k}@", f'<svg class="ic" aria-hidden="true"><use href="#i-{k}"/></svg>')
    return sprite + "</defs></svg>" + html


def fixture():
    # OCR coordinates are deliberately twice the size of the JPEG.
    image = Image.new("RGB", (600, 800), (75, 186, 212))
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 180, 210, 350), fill=(215, 34, 72))
    draw.rectangle((370, 240, 560, 430), fill=(20, 66, 194))
    jpeg = io.BytesIO()
    image.save(jpeg, format="JPEG")
    return dict(preview=base64.b64encode(jpeg.getvalue()).decode(), forms=[], md="# 甲",
                text=["甲", "乙", "图中文字"], boxes=[[80, 60, 200, 125], [580, 1100, 900, 1160], [130, 470, 380, 590]],
                figures=[{"box": box} for box in ([100, 360, 420, 700], [740, 480, 1120, 860],
                          [-42, 990, 100, 1730], [1, 1, 2], [40, 10, 4, 20], [0, None, 1, 3], [1300, 1, 1400, 2])] + [None])


MOCK = """([markup, data]) => {
  Object.defineProperty(window,"localStorage",{value:{getItem:()=>null,setItem:()=>{}}});
  window.componentUpdates={bind:()=>{}};
  window.outputs=[];window.unexpected=[];
  const only={text:[],boxes:[]};
  const pages={8:{},10:only,11:{preview:null},12:{boxes:[]},13:{...only,preview:"broken"},
               14:{preview:"broken"},20:{figures:null},24:{text:null,boxes:null},25:{...only,preview:null}};
  window.__TAURI__={event:{listen:async()=>{}},core:{invoke:async(_,{req})=>{
    switch(req.op){
      case "init":return {files:[],view:markup,version:"1.1.0",full:true,gpu:false,out:"Demo"};
      case "page":return {...data,...pages[req.page]};
      case "tray":case "hotkeys":return;
      case "save":case "copy":case "export":
        outputs.push(req);
        if(window.hold)return new Promise(resolve=>window.finish=resolve);
        if(window.rejectExport)throw Error("模拟导出失败");
        return "mock";
      default:unexpected.push(req.op);throw Error(req.op);
    }
  }}};
  window.pageNumbers=Object.keys(pages).map(Number);
}"""


def check_pixels(p, dark=False):
    p.wait_for_function("$('image').naturalWidth===600 && $('line-source') && $('line-sheet').clientWidth>0")
    assert p.locator("#line-sheet [data-figure]").count() == 3
    assert p.get_by_role("img", name="第 8 页插图 1").count() == 1
    assert p.evaluate("""()=>{
      const sheet=$("line-sheet"), pic=$("picture").getBoundingClientRect(), r=sheet.getBoundingClientRect();
      return Math.abs(pic.width-r.width)<1.6 && Math.abs(pic.height-r.height)<1.6 &&
        sheet.querySelectorAll("image").length===1 && $("line-source").getAttribute("href")===$("image").src &&
        [...sheet.querySelectorAll("use")].every(u=>u.getAttribute("href")==="#line-source") &&
        sheet.querySelector('[data-figure="2"]').getAttribute("viewBox")==="0 990 100 610";
    }""")
    # Compare actual rendered pixels, including a point outside the crop on a non-white source.
    pixels = Image.open(io.BytesIO(p.locator("#line-sheet").screenshot())).convert("RGB")
    for x, y, expected in [(260, 530, (215, 34, 72)), (930, 670, (20, 66, 194)),
                           (50, 1200, (75, 186, 212)), (530, 600, (32, 33, 35) if dark else (255, 255, 255))]:
        seen = pixels.getpixel((round(x * pixels.width / 1200), round(y * pixels.height / 1600)))
        assert max(abs(a - b) for a, b in zip(seen, expected)) < 10, (x, y, seen, expected)


def check_layout(p):
    p.emulate_media(reduced_motion="reduce")
    p.evaluate("document.documentElement.toggleAttribute('data-dark',true)")
    for width in (375, 560, 720, 890, 980, 1050, 1080, 1220, 1450):
        p.set_viewport_size({"width": width, "height": 610})
        assert p.evaluate("""()=>{
          const bar=document.querySelector(".bottom"), box=bar.getBoundingClientRect();
          return bar.scrollWidth<=bar.clientWidth+1 && bar.scrollHeight<=bar.clientHeight+1 &&
            [...bar.querySelectorAll("button")].every(btn=>{
              const r=btn.getBoundingClientRect();return r.width>24 && r.left>=box.left && r.right<=box.right+1 &&
                r.top>=box.top && r.bottom<=box.bottom+1 && btn.scrollWidth<=btn.clientWidth+1;
            });
        }"""), width
        if width == 890:
            p.wait_for_function("$('picture').clientHeight<420")
            check_pixels(p, dark=True)
    p.set_viewport_size({"width": 1220, "height": 806})
    p.evaluate("document.documentElement.removeAttribute('data-dark')")


def check_proof(p):
    check_pixels(p)
    check_layout(p)
    p.click("#scale")
    p.wait_for_function("$('line-sheet').clientWidth===600")
    p.evaluate("$('line-view').scrollTo(71,125)")
    p.wait_for_function("$('viewer').scrollTop===125 && $('viewer').scrollLeft===71")
    p.evaluate("$('viewer').scrollTo(51,95)")
    p.wait_for_function("$('line-view').scrollTop===95 && $('line-view').scrollLeft===51")
    p.click("#zoom-fit")
    p.click("#docx")
    assert p.evaluate("outputs.pop()") == {"op": "export", "out": "mock", "format": "docx"}
    p.evaluate("$('toast').hidden=true")
    embedded = p.locator("#line-sheet g[data-in-figure]")
    assert embedded.count() == 1 and embedded.locator("text").count() == 0
    embedded.press("Enter")
    assert p.evaluate("$('text').value.substring($('text').selectionStart,$('text').selectionEnd)") == "图中文字"
    p.click("#line-mode")
    p.locator("#line-sheet g").nth(1).press("Enter")
    editor = p.locator("#text")
    assert editor.is_visible() and p.evaluate("$('text').selectionStart===2&&$('text').selectionEnd===3")
    raw = "甲\nŋãː⁵⁵ <字> & 图\n图内校订"
    editor.fill(raw)
    p.click("#line-mode")
    assert p.locator("#line-sheet text").nth(1).text_content() == raw.splitlines()[1]
    p.click("#copy")
    p.click("#save")
    assert p.evaluate("outputs.splice(0)") == [{"op":"copy", "text":raw}, {"op":"save", "out":"mock", "format":"raw", "text":raw}]
    p.select_option("#format", "md")
    assert editor.is_visible() and editor.input_value() == "# 甲" and p.locator("#line-source").count() == 0
    editor.fill("# 校订")
    p.select_option("#format", "raw")
    p.click("#line-mode")
    editor.fill(raw + "\n新行")
    assert p.is_disabled("#line-mode") and editor.is_visible()
    editor.fill(raw)
    p.click("#next")
    assert p.is_visible("#line-sheet") and editor.input_value() == "" and p.locator("#line-sheet text").count() == 0
    assert p.locator("#line-sheet [data-figure]").count() == 3
    p.click("#line-mode")
    assert editor.is_visible() and editor.is_editable()
    p.click("#line-mode")
    p.click("#prev")
    assert editor.is_visible() and editor.input_value() == raw
    p.click("#line-mode")
    for number in [11, 12, 13, 14, 20, 24, 25, 8]:
        p.evaluate("n=>showPage(pageNumbers.indexOf(n))", number)
        if number in (11, 13, 14, 25):
            p.wait_for_selector("#no-image")
            assert p.locator("#line-source").count() == 0
        if number in (12, 13, 25):
            assert editor.is_visible() and editor.is_editable() and p.is_disabled("#line-mode"), number
        elif number in (11, 14, 20):
            assert p.is_visible("#line-sheet") and p.locator("#line-sheet text").count() == 3
            assert p.locator("#line-sheet [data-figure]").count() == 0
        elif number == 24:
            assert p.is_visible("#line-sheet") and p.locator("#line-sheet [data-figure]").count() == 3
    assert editor.input_value() == raw
    return raw


def check_exports(p, raw):
    p.evaluate("""()=>{
      for(const [key,value] of Object.entries({"10.md":"另一页","10.raw":"不应选中","11.raw":"",
        "11.flow":"备用","12.paragraph":"段落","12.flow":"其他","13.flow":"连写","14.codes":"只读"}))
        ui.active.drafts.set(key,value);
    }""")

    def choose(fmt, button):
        p.evaluate("$('toast').hidden=true")
        p.click("#" + fmt)
        if fmt == "docx":
            info = p.inner_text("#draft-info")
            assert all(s in info for s in ("5 页", "当前视图", "纯文本校订无法对齐时，表格将转为文字，插图附在该页末尾。")), info
        p.click(f'#draft-dialog [value="{button}"]')
        p.wait_for_function("outputs.length===1")
        return p.evaluate("outputs.pop()")

    p.evaluate("$('toast').hidden=true")
    p.click("#docx")
    p.keyboard.press("Escape")
    assert p.evaluate("outputs.length===0 && !$('draft-dialog').open")
    original = {"op":"export", "out":"mock", "format":"docx"}
    assert choose("docx", "original") == original
    assert choose("docx", "edited") == dict(original,
        drafts={"8":raw, "10":"另一页", "11":"", "12":"段落", "13":"连写"},
        draft_formats={"8":"raw", "10":"md", "11":"raw", "12":"paragraph", "13":"flow"})
    assert choose("md", "edited") == dict(original, format="md", drafts={"8":"# 校订", "10":"另一页"})
    assert choose("txt", "edited") == dict(original, format="txt",
        drafts={"8":raw, "10":"不应选中", "11":"", "12":"段落", "13":"连写"})
    p.select_option("#format", "codes")
    assert choose("docx", "edited")["draft_formats"]["8"] == "md"
    p.evaluate("window.hold=true")
    choose("docx", "original")
    assert all(p.is_disabled("#" + x) for x in ("txt", "md", "docx"))
    p.evaluate("""async()=>{
      const other = {...ui.active, path:"另一份合成示例", out:"other", drafts:new Map()};
      jobs.push(other);await selectItem(other);
    }""")
    assert p.is_disabled("#docx")
    p.evaluate("()=>{window.hold=false;window.finish(null)}")
    p.wait_for_function("!$('docx').disabled")
    assert "取消" in p.inner_text("#toast")
    assert all(p.is_enabled("#" + x) for x in ("pdf", "pdftext", "whole", "md", "txt"))
    p.evaluate("()=>selectItem(jobs[0])")
    p.evaluate("window.rejectExport=true")
    choose("docx", "edited")
    assert "失败" in p.inner_text("#toast") and not p.is_disabled("#docx")
    p.evaluate("async()=>{ui.active.state='run';await selectItem(ui.active)}")
    assert p.is_disabled("#docx")


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
            headless=True, args=["--disable-background-networking", "--disable-sync", "--disable-component-update", "--no-first-run"])
        try:
            p = browser.new_page(viewport={"width":1220, "height":806}, offline=True, service_workers="block")
            p.set_default_timeout(5000)
            errors = []
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.route("**/*", lambda route: (errors.append(route.request.url), route.abort()))
            p.set_content('<!doctype html><html lang="zh-CN"><body></body></html>')
            p.add_style_tag(content=text("ui/stage.css"))
            p.evaluate(MOCK, [panel(), fixture()])
            p.add_script_tag(content=text("ui/desk.js"))
            p.wait_for_selector("#start")
            p.evaluate("""async()=>{
              const job=prepare("合成校对示例");
              Object.assign(job,{state:"ok",seconds:0,lines:2,out:"mock",
                rows:pageNumbers.map(page=>({page,width:1200,height:1600,tables:1}))});
              jobs.push(job);await selectItem(job);
            }""")
            assert p.evaluate("document.querySelector('.pair').children.length===2")
            raw = check_proof(p)
            check_exports(p, raw)
            assert not errors and not p.evaluate("unexpected"), (errors, p.evaluate("unexpected"))
            print("OK: offline synthetic figure pixels, dark/narrow layout, editing, scroll/zoom, fallbacks and export IPC")
        finally:
            browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=HERE, prefix="proof_win_tmp_") as work:
        os.environ.update(TEMP=work, TMP=work, TMPDIR=work)
        main()
