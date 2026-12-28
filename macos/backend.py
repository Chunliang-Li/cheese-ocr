#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Experimental macOS document layer. Reuses the unchanged Cheese-OCR V1 recognizer."""
from pathlib import Path
import argparse, hashlib, importlib.util, json, re, subprocess, time, unicodedata
import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageOps

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()
def compact(text):
    return "".join(c for c in unicodedata.normalize("NFC",text) if not c.isspace())
def usable(text):
    s=compact(text)
    return len(s)>=30 and s.count("\ufffd")/len(s)<.01 and not re.search(r"\(cid:\d+\)",s)
def page_indices(spec,count):
    if spec.lower()=="all": return range(count)
    result=set()
    for item in spec.split(","):
        a=item.strip().split("-")
        if len(a)>2: raise ValueError("页码格式错误")
        lo,hi=int(a[0]),int(a[-1])
        if not 1<=lo<=hi<=count: raise ValueError("PDF 页码超出范围")
        result.update(range(lo-1,hi))
    return sorted(result)
def load_model(path):
    s=importlib.util.spec_from_file_location("cheese_recognize",path/"recognize.py")
    m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
    config=json.loads((path/"model.json").read_text(encoding="utf-8"))
    return m,m.cpu_reader(config),m.alphabet(config)
def save_png(im,path):
    success,data=cv2.imencode(".png",im)
    if not success: raise RuntimeError("图片编码失败")
    data.tofile(str(path))
def recognize(im,page_num,output,detector,engine,scale=(1,1)):
    height,width=im.shape[:2]
    source=output/f"page_{page_num:04d}.png"; save_png(im,source)
    observations=json.loads(subprocess.check_output([str(detector),str(source)],timeout=120))
    crops=[]; lines=[]
    for k,row in enumerate(observations,1):
        l,b,r,t=row["box"]; pad=max(2,min(5,round(.10*(t-b)*height)))
        box=[max(0,int(l*width)-pad), max(0,int((1-t)*height)-pad), min(width,int(r*width)+pad+1), min(height,int((1-b)*height)+pad+1)]
        x0,y0,x1,y1=box
        if x1-x0<2 or y1-y0<2: continue
        crop=im[y0:y1,x0:x1].copy()
        name=f"p{page_num:04d}_line_{k:04d}.png"; save_png(crop,output/name)
        crops.append(crop)
        sx,sy=scale
        lines.append({"line":k,"bbox_px":box,"bbox_source":[x0*sx,y0*sy,x1*sx,y1*sy],"crop":name,
            "vision":row["vision"],"vision_confidence":row["confidence"]})
    model,predict,chars=engine
    for line,text in zip(lines,model._recognize(crops,predict,chars)):
        line["cheese"]=text; line["review"]=compact(text)!=compact(line["vision"])
    return lines
def plain(rows):
    return "\n".join(x["cheese"] for x in rows)
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("source",type=Path); ap.add_argument("--pages",default="1")
    ap.add_argument("--mode",choices=["auto","native","ocr"],default="auto")
    ap.add_argument("--output",required=True,type=Path); ap.add_argument("--model",required=True,type=Path)
    ap.add_argument("--detector",required=True,type=Path); ap.add_argument("--dpi",type=int,default=250)
    a=ap.parse_args()
    if not 100<=a.dpi<=400: raise ValueError("DPI范围100至400")
    p=a.source.resolve(strict=True); out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    start=time.perf_counter()
    result={"source":str(p),"source_sha256":digest(p),"model":"Cheese-OCR V1 (CPU)","layout_note":"Vision 行框顺序；双栏、表格、竖排需要核对。","pages":[]}
    engine=None; is_pdf=p.suffix.lower()==".pdf"
    if is_pdf:
        with pymupdf.open(p) as doc:
            for i in page_indices(a.pages,len(doc)):
                page=doc[i]; native=page.get_text("text",sort=True)
                record={"page":i+1,"native_text":native,"mode":"native","text":native}
                if a.mode=="ocr" or (a.mode=="auto" and not usable(native)):
                    if engine is None: engine=load_model(a.model)
                    pix=page.get_pixmap(matrix=pymupdf.Matrix(a.dpi/72,a.dpi/72),alpha=False)
                    rgb=np.frombuffer(pix.samples,dtype=np.uint8).reshape(pix.height,pix.width,pix.n)[:,:,:3]
                    im=cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR)
                    rows=recognize(im,i+1,out,a.detector,engine,(page.rect.width/im.shape[1],page.rect.height/im.shape[0]))
                    record.update(mode="ocr",lines=rows,text=plain(rows))
                result["pages"].append(record)
    else:
        if a.mode=="native": raise ValueError("图片没有 PDF 文本层")
        with Image.open(p) as src:
            img=ImageOps.exif_transpose(src).convert("RGB")
            im=cv2.cvtColor(np.asarray(img),cv2.COLOR_RGB2BGR)
        engine=load_model(a.model)
        rows=recognize(im,1,out,a.detector,engine)
        result["pages"].append({"page":1,"mode":"ocr","lines":rows,"text":plain(rows)})
    result["elapsed_sec"]=round(time.perf_counter()-start,3)
    (out/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    (out/"result.txt").write_text("\n\n".join(f"--- 第 {r['page']} 页 ---\n{r['text']}" for r in result["pages"]),encoding="utf-8")
    print(json.dumps({"elapsed_sec":result["elapsed_sec"],"pages":len(result["pages"]),"lines":sum(len(r.get("lines",[])) for r in result["pages"]), "differences":sum(sum(bool(l["review"]) for l in r.get("lines",[])) for r in result["pages"])},ensure_ascii=False))
if __name__=="__main__":main()
