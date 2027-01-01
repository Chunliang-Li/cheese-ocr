"""Ling46 CPU optical pass. The unchanged Ling45 reader owns decoding and table layout."""
import collections
import json

import cv2
import numpy as np

from ling45 import Reader, body as b
from . import roi46 as roi


def session(ort, path, threads):
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.enable_mem_pattern = options.enable_cpu_mem_arena = False
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    model = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
    if model.get_providers() != ["CPUExecutionProvider"]:
        raise RuntimeError("Ling46 识别器未使用 CPU 执行")
    return model


class Correction:
    def __init__(self, ort, root, threads, meta):
        self.names = meta["change"]
        self.n = len(self.names)
        self.targets = np.array(meta["target"][1:1+self.n])
        self.scale = meta["scale"]
        self.sha = meta["sha"]
        self.features = session(ort, root / "encoder46.onnx", threads)
        self.net = session(ort, root / "round2/residual.onnx", threads)
        self.inp = self.features.get_inputs()[0].name

    def predict(self,x,debug=False):
        x=np.ascontiguousarray(x,dtype=np.float32);h,short,ids,prob=self.features.run(None,{self.inp:x});n,t=ids.shape
        raw=x[:,0];widths=raw.shape[2]-np.argmax((raw!=0).any(1)[:,::-1],axis=1);lengths=np.minimum(t,(widths+7)//8+3)
        delta=np.zeros((n,t,self.n),np.float32);sel=short[:,:,1:1+self.n];orig_id=self.targets[sel.argmax(2)]
        original=np.where(sel.max(2)>prob,orig_id,ids);orig_prob=np.maximum(sel.max(2),prob)
        for limit in np.unique((lengths+7)//8*8):
            sub=np.flatnonzero((lengths+7)//8*8==limit);end=min(limit,t);j=len(sub)
            pixels=np.rint(np.clip((1.-raw[sub,:,:end*8])*127.5,0.,255.));pixels*=np.arange(end*8)[None,None,:]<widths[sub,None,None]
            feat=h[sub,:end].copy();ctx=np.log(np.maximum(short[sub,:end],1.e-14));mask=np.arange(end)[None,:]>=lengths[sub,None]
            feat[mask]=0.;ctx[mask]=-32.;ctx[:,:,0][mask]=0.
            v,=self.net.run(None,dict(ink=pixels[:,None],h=feat,ln=ctx));v[mask]=0.;delta[sub,:end]=v
        s=np.exp(np.clip(np.log(np.maximum(sel,1.e-14))+self.scale*delta,-65.,45.));best=s.max(2)
        out=np.where(best>prob,self.targets[s.argmax(2)],ids);conf=np.maximum(prob,best)/np.maximum(1.-sel.sum(2)+s.sum(2),1.e-14)
        valid=np.arange(t)[None,:]<lengths[:,None];out=np.where(valid,out,original);conf=np.where(valid,np.minimum(1.,conf),orig_prob)
        if debug:return out,conf,original,orig_prob,delta,short,prob,ids
        return out,conf
    def __call__(self,x):return self.predict(x)


BRACKETS="[]〔〕()（）【】〈〉《》"
LEFT="[〔(（【〈《";RIGHT="]〕)）】〉》"
ONSETS="pktcgqbdfhʈɖʦʨʧɕsʃʂʒɡχtʼ"
NASALS="ȵɲŋnɳɱ"
TOP="‘ˈʽʻʼ’ʰ′`'⁶6"
def softpick(gray):
    ht,wd=gray.shape;eligible=[]
    for box,a in roi.parts(gray):
        x,y,w,h,count=box
        if h<=ht*.1 or count<4:continue
        if not (h>=ht*.36 and .10<=w/h<=1.55 or y<ht*.47 and y+h<ht*.70 and .12*ht<=h<=.55*ht and w<ht*.47):continue
        eligible.append((box,a))
    return eligible
def choose(seq,prior,ct,chars,boxes,height,width):
    # Work on the optical path, before any language or page-level branch. A space is never a glyph.
    path=[list(q) for q in seq];f=min(48./height,1920./width);columns={c:i+1 for i,c in enumerate(chars)}
    def near(items,center,radius):
        best=min(((abs(z[1]-center),j) for j,z in enumerate(items) if z[0].strip()),default=(1e6,-1))
        return best[1] if best[0]<=radius else None
    def write(i,c,center,p):
        if i is None:path.append([c,round(center),round(p,5)]);path.sort(key=lambda t:t[1])
        else:path[i]=[c,path[i][1],round(p,5)]
    # Keep actual numerals. A raised index can compete with the trained line model
    # after a consonant; a separate strong digit-shape prediction vetoes that change.
    for old,loc,po in prior:
        k=near(path,loc,4.1)
        if k is None:continue
        candidate,where,prob=path[k]
        if old in ("6","⁶") and candidate=="‘":
            lhs=[t for t,u,p in prior if u<loc and t.strip()]
            six=any(char=="6" and value>.83 and abs((box[0]+.5*box[2])*f-loc)<7.5 for box,char,value in boxes)
            if old=="6" or six or not lhs or lhs[-1] not in ONSETS or prob<.93:
                path[k]=[old,loc,po]
        if old in "《》〈〉「」" and candidate in BRACKETS and old!=candidate:path[k]=[old,loc,po]
    for (x,y,w,h,area),typ,p in sorted(boxes,key=lambda q:q[0][0]):
        center=(x+.5*w)*f;rad=max(5.,min(12.,w*f*.5+2.));idx=near(path,center,rad);base=near(prior,center,rad)
        now=path[idx][0] if idx is not None else "";prev=prior[base][0] if base is not None else ""
        col=round(center/8.-.5);window=ct[max(col-1,0):col+2]
        def score(c):return float(window[:,columns[c]].max()) if c in columns and len(window) else 0.
        if typ in "ȵɲ" and p>=.94 and h>=height*.35 and w/h>=.46:
            if base is not None and prev in ("n","ŋ","ɳ","ɱ") and prior[base][2]>=.94 and now==prev:continue
            if idx is None and any(t in NASALS and abs(loc-center)<17. for t,loc,q in path):continue
            if (now in NASALS and prev in NASALS and (now or prev or width<1.7*height)) and (score(typ)>.002 or max(score("ȵ"),score("ɲ"))>.08):
                write(idx,typ,center,p)
        elif typ in BRACKETS and p>=.84 and h>=height*.34 and w/h<.78:
            left=typ in LEFT;alts=("ɽɭ「ʃfI1"+LEFT if left else "ɿʅʃl1I」"+RIGHT)
            if now not in alts or prev not in alts or prev in ("《","》","〈","〉","「","」"):continue
            if typ in "()" and (now in ("（","）") or prev in ("（","）")):typ="（" if left else "）"
            if typ==now:continue
            evidence=score(typ);other=score("[" if left else "]")+score("〔" if left else "〕")
            if not (typ==prev or evidence>=.028 or p>.975 and other>.018):continue
            if now and now not in BRACKETS and path[idx][2]>.96 and evidence<.10:continue
            if idx is None:
                if w*f<3. or evidence<.038 or p<.96:continue
                # A single narrow stroke often sits between two CTC frames. Never count it twice.
                family=LEFT if left else RIGHT
                if any(token in family and abs(loc-center)<15. for token,loc,conf in path):continue
                if width>height*3 and not any(token in BRACKETS for token,loc,conf in path) and other<.14:continue
            write(idx,typ,center,p)
        elif typ=="‘" and p>=.935 and y<=height*.42 and y+h<height*.69 and h<height*.55:
            if now not in TOP or prev not in TOP or now==typ or prev=="ʰ":continue
            before=[r for r in path if r[1]<center-3 and r[0].strip() and (idx is None or r is not path[idx])]
            if not before:continue
            c,u,v=before[-1]
            if c not in ONSETS or not 6.<=center-u<=32. or v<.45:continue
            if (prev in ("6","⁶") or now in ("6","⁶")) and (p<.985 or y+h>.59*height):continue
            if (prev=="ʰ" or now=="ʰ") and p<.99:continue
            if idx is None and (p<.975 or w*f<3 or h*f<6):continue
            if idx is None and any(token in TOP and abs(loc-center)<12. for token,loc,conf in path):continue
            write(idx,typ,center,p)
    # Weak single additions can be the last stroke of a digit, an affricate or a Han character.
    safe=[]
    for c,loc,conf in path:
        j=near(prior,loc,5.)
        if c=="‘" and j is None and len(prior)>3 and not any(q[1]>loc for q in prior):
            if not any(s==c and p>.93 and abs((box[0]+box[2]/2)*f-loc)<9. for box,s,p in boxes):continue
        if c in BRACKETS and not any(q[0] in BRACKETS for q in prior) and sum(q[0] in BRACKETS for q in path)==1:
            if j is not None and prior[j][0].isdigit() and conf<.90:
                safe.append(prior[j]);continue
            if j is None and any(q[0] in b.HSET for q in prior):continue
        safe.append([c,loc,conf])
    path=safe
    # In a long span containing only Han text, a new unpaired stroke needs stronger evidence.
    if width>4.*height and not any(c in BRACKETS for c,loc,conf in prior) and sum(c in b.HSET for c,loc,conf in prior)>=3:
        if sum(c in BRACKETS for c,loc,conf in path)==1:
            path=[q for q in path if q[0] not in BRACKETS or any(c.strip() and abs(loc-q[1])<5. for c,loc,conf in prior)]
    # Do not turn a complete pair into an unmatched sign, or invent an extra bracket
    # inside a correctly closed span. Never fill an absent mate from a text rule.
    def penalty(tokens):
        stack=[];cost=0
        for ch,_,_ in tokens:
            if ch in LEFT:stack.append(LEFT.index(ch))
            elif ch in RIGHT:
                if stack and stack[-1]==RIGHT.index(ch):stack.pop()
                else:cost+=1
        return cost+len(stack)
    if penalty(path)>penalty(prior) and any(ch in BRACKETS for ch,_,_ in prior):
        oldmarks=[q for q in prior if q[0] in BRACKETS]
        if penalty(prior)==0:
            stable=[q for q in path if q[0] not in BRACKETS and all(abs(q[1]-e[1])>=4 for e in oldmarks)]
            for token in prior:
                if not token[0].strip() or token[0] in BRACKETS:continue
                if near(stable,token[1],4.1) is None and any(t[0] in BRACKETS and abs(t[1]-token[1])<5 for t in path):stable.append(token)
            path=sorted(stable+oldmarks,key=lambda z:z[1])
        elif not any(q[0] not in BRACKETS for q in prior if q[0].strip()):path=prior
    return path
class FineVision(b.Vision):
    def __init__(self,nets,model,cnn):
        super().__init__(nets);self.v=model;self.cnn=cnn
    def readpieces(self,imgs):
        result=[None]*len(imgs);groups=collections.defaultdict(list)
        for j in sorted(range(len(imgs)),key=lambda i:imgs[i].shape[1]/imgs[i].shape[0]):groups[b.bucket(imgs[j])].append(j)
        for width,items in groups.items():
            size=max(2,11520//width)
            for start in range(0,len(items),size):
                sub=items[start:start+size];data=np.stack([b.resized(imgs[j],width) for j in sub]);a,v,old,q,_,ctx,_,_=self.v.predict(data,True)
                rows=[[] for _ in sub];patch=[];refs=[]
                for i,j in enumerate(sub):
                    for box,chip in softpick(imgs[j][:,:,0]):patch.append(chip);refs.append((i,box))
                for lo in range(0,len(patch),192):
                    proba,=self.cnn.run(None,{"img":np.asarray(patch[lo:lo+192],np.float32)})
                    for (i,box),s in zip(refs[lo:lo+192],proba,strict=True):
                        k=int(s.argmax());pred=roi.LABELS[k]
                        if pred in "ȵɲ‘6"+BRACKETS and s[k]>.8:rows[i].append((box,pred,float(s[k])))
                for i,j in enumerate(sub):
                    result[j]=choose(b.vpath(a[i],v[i]),b.vpath(old[i],q[i]),ctx[i],self.v.names,rows[i],*imgs[j].shape[:2])
        return result
    def forward(self,images):
        res=[[] for _ in images];pairs=[(i,p) for i,g in enumerate(images) for p in b.pieces(g)];imgs=[p for _,p in pairs]
        if not imgs:return res
        paths=self.readpieces(imgs);prep=[b.norm(p[:,:,0]) for p in imgs];ha=b.hanread(self.h,prep);ph=b.predict(*self.ph,prep)
        tone=b.verify(self.gate,prep,ph)
        for j,(i,p) in enumerate(pairs):res[i].append(dict(v=paths[j],h=ha[j],p=ph[j],tone=tone[j],w=prep[j].shape[1]))
        return res


def build_reader(ort, nets, cfg, assets, source):
    """Use only the static files verified by the package manifest."""
    root = assets / "ling46"
    meta = json.loads((root / "round2/model.json").read_bytes())
    encoder = json.loads((root / "encoder46.json").read_bytes())
    detail = json.loads((root / "detail/cpu.json").read_bytes())
    if (meta["base"] != source or meta["target"] != encoder["target"]
            or [b.ABC[i] for i in meta["target"][1:]] != list(meta["change"] + meta["hint"])
            or detail["labels"] != roi.LABELS):
        raise ValueError("Ling46 基座、字符表或局部字形标签不匹配")
    threads = cfg["threads"]
    nets["rec"] = Correction(ort, root, threads, meta)
    cnn = session(ort, root / "detail/detail.onnx", min(3, threads))
    reader = Reader(nets, cfg)
    reader.vis = FineVision(nets, nets["rec"], cnn)
    return reader
