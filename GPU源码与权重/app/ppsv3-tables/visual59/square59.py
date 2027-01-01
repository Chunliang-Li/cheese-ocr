"""Visual full-body placeholder verifier. No spelling, book or font lookup at runtime."""
from pathlib import Path
from functools import lru_cache
import hashlib
import unicodedata as ud
import cv2
import numpy as np

# Positions that a hollow print frame can plausibly have been mistaken for.
TARGETS=frozenset("口『』凵匚冂□")
WEIGHTS=Path(__file__).with_name("square59.npz")
PIN="c468531ecb0ff1eee837c54457c0e61551180b62b8eaa4be58abc6949bf44ca4"
PRINT=WEIGHTS.parent/"print/square59.npz"
PRINT_PIN="94117b547d2524e82448f8f5081548f25de593fa67273615fc72219457881d4d"

def stamps(gray):
    # Features depend on the *neighbours*, not DPI or any fixed pixel width.
    if gray.ndim==3: gray=cv2.cvtColor(gray,cv2.COLOR_BGR2GRAY)
    ink=(gray<171).astype(np.uint8)
    h,w=ink.shape
    if h<11 or w<1.6*h: return []
    _,labels,stats,_=cv2.connectedComponentsWithStats(ink,connectivity=8)
    stats=stats[1:]
    if len(stats)<2:return []
    x0,y0,ww,hh,area=stats.T
    hits=np.flatnonzero((hh>=max(10,h*.34))&(ww>=max(10,h*.32))&(hh>=ww*.73)&(hh<=ww*1.35)&(area>=ww*hh*.06)&(area<ww*hh*.64))
    ans=[]
    for k in hits:
        x,y,a,b,total=map(int,stats[k]);s=max(a,b)
        patch=ink[y:y+b,x:x+a]
        # Inner character parts such as the white counters of 日 never make a blank square.
        if patch[b//4:b-b//4,a//4:a-a//4].mean()>.09:continue
        edges=[];depths=[];tails=[];flat=[];strength=[]
        for m in (patch,patch[::-1],patch.T,patch.T[::-1]):
            b0,a0=m.shape;band=m[:max(3,round(b0*.30))]
            profile=band.mean(axis=1);edges.append(float(profile.max()))
            middle=band[:,a0//5:a0-a0//5]
            active=middle.any(axis=0)
            if active.mean()<.55:break
            starts=middle.argmax(axis=0)[active];sizes=middle.sum(axis=0)[active]
            tails.append(float(np.median(starts)/b0));flat.append(float(starts.std()/b0))
            depths.append(float(np.median(sizes)/b0));strength.append(float(sizes.mean()/b0))
        if len(depths)!=4:continue
        dx=abs(x0+ww*.5-(x+a*.5))
        sel=(dx>a*.53)&(dx<6.2*s)&(hh>=b*.49)&(hh<=b*1.9)&(ww>=a*.22)&(ww<=a*1.72)&(area>=total*.15)
        near=stats[sel]
        if not len(near):continue
        heights=near[:,3];widths=near[:,2]
        ref=float(np.quantile(heights,.76));refw=float(np.quantile(widths,.80))
        row=ink[:,max(0,x-5*s):min(w,x+a+5*s)]
        mass=row.sum(axis=0);runs=mass[mass>s*.23]
        context=[b/ref,a/ref,a/max(1,refw),b/float(np.median(heights)),b/float(max(heights)),b/h,
                 float((y+b/2-np.median(near[:,1]+heights/2))/ref),float(np.mean(runs)/ref) if len(runs) else 0.]
        strength=np.array(strength);depths=np.array(depths)
        intrinsic=[a/b,abs(a-b)/s,float(patch.mean()),float(patch[b//5:b-b//5,a//5:a-a//5].mean()),
                   min(edges),max(tails),max(flat),float(strength.std()/max(.01,strength.mean())),
                   float(max(depths)-min(depths)),float(strength[:2].mean()/max(.01,strength[2:].mean()))]
        desc=np.float32(context+intrinsic+edges+tails+flat+strength.tolist()+depths.tolist())
        ans.append((x,y,a,b,desc))
    return sorted(ans,key=lambda s:s[0])

@lru_cache(maxsize=2)
def load(weights=WEIGHTS,pin=PIN):
    if hashlib.sha256(weights.read_bytes()).hexdigest()!=pin:
        raise ValueError("方框专项核验不通过")
    with np.load(weights,allow_pickle=False) as z:
        return tuple(z[n].copy() for n in ("root","left","right","feature","cut","value"))

def predict(features,model=None):
    root,left,right,feature,cut,value=model if model is not None else load()
    x=np.asarray(features,dtype=np.float32)
    ix=np.broadcast_to(root,(len(x),len(root))).copy();rows=np.arange(len(x))[:,None]
    for _ in range(32):
        if not (left[ix]>=0).any():break
        dest=np.where(x[rows,feature[ix]]<=cut[ix],left[ix],right[ix]);ix=np.where(dest<0,ix,dest)
    return value[ix].mean(axis=1)

def scores(features):
    return np.maximum(predict(features),predict(features,load(PRINT,PRINT_PIN)))

def full_frame(f):
    # If edges are perfectly straight but opposite sides are far from equal,
    # the ink is consistent with the typographic contrast of a real 口.
    if f[12]>=.99 and f[13]<.005 and f[14]<.005:
        top,bottom,left,right=f[30:34]
        if max(left,right)>1.65*min(left,right) or max(top,bottom)>1.65*min(top,bottom):
            return False
    # Stroke feet, small size vs neighbouring type, or a low baseline favour a real 口.
    return (.86<=f[0] and f[2]>=.90 and f[6]<=.04 and .92<=f[8]<=1.08 and
            f[11]<=.01 and f[12]>=.90 and f[13]<=.055 and f[14]<=.03)

def isolated(f,score):
    return bool(full_frame(f) and score>=.74 and f[13]<=.04 and f[23]<.03)

def in_group(f,score,ch):
    # A true 口 often has feet extending below its horizontal stroke. In a dense
    # glossary, allow a single noisy bottom edge only for a raised square by a note.
    feet = f[23]<.03 or (f[22]<.015 and f[6]<-.14 and f[9]<.035 and score>=.80)
    return bool(full_frame(f) and feet and score>=(.62 if ch=="口" else .56))

def supported_size(queue,features,probs):
    # Independent lines must have matching print size and at least one large frame
    # beside lower, smaller type. Repeated occurrences of a word alone do not count.
    proof=[]
    for (i,j,box),f,p in zip(queue,features,probs):
        if not in_group(f,p,"口") or p<.70:continue
        annotated=f[6]<-.12 and f[3]>1.14 and f[2]>1.1
        proof.append((i,box[3]-box[1],p>=.83,annotated))
    if len(proof)<4:return None
    scale=float(np.median([v[1] for v in proof]))
    peers=[v for v in proof if abs(v[1]-scale)<=.09*scale]
    if len(peers)<4 or len({v[0] for v in peers})<3:return None
    if sum(v[2] for v in peers)>=2 and any(v[3] for v in peers):return scale
    return None

def possible(text,j):
    ch=text[j]
    if ch in TARGETS or ch in "巳已":return True
    # Never treat a balanced phonetic bracket or a neighbouring OCR slot as a frame.
    return (ch=="[" and "]" not in text[j+1:] and j+1<len(text) and
            text[j+1] not in TARGETS and not text[j+1].isdigit())

def widths(text):
    # Rough layout anchors only. The visual classifier never sees the OCR labels.
    sizes=[0 if ud.combining(ch) else .34 if ch.isspace() else .54 if ud.east_asian_width(ch) in ("H","Na","N") else 1. for ch in text]
    return (np.cumsum(sizes)-.5*np.asarray(sizes))/max(1,sum(sizes))

def anchors(text,marks,width):
    slots=[j for j in range(len(text)) if possible(text,j)]
    if not slots or not marks:return []
    expect=widths(text)[slots]*width
    pos=np.array([x+w*.5 for x,y,w,h,v in marks])
    costs=abs(expect[:,None]-pos[None,:])
    # Tone numbers and small explanatory type skew uniform text advance. Only relax
    # drift if all stamps and plausible OCR slots still agree one-to-one in order.
    if len(slots)==len(marks) and all(costs[k,k]<=min(3.55*m[2],max(.15*width,1.30*m[2]))
                                      for k,m in enumerate(marks)):
        return list(zip(slots,range(len(marks))))
    pairs=[]
    for z,j in enumerate(slots):
        k=int(costs[z].argmin());a=marks[k][2]
        if int(costs[:,k].argmin())!=z or costs[z,k]>max(.09*width,1.15*a):continue
        if len(marks)>1 and np.partition(costs[z],1)[1]-costs[z,k]<.34*a:continue
        if len(slots)>1 and np.partition(costs[:,k],1)[1]-costs[z,k]<.34*a:continue
        pairs.append((j,k))
    return pairs

def propose(image,ocr,reader=None):
    queue=[];features=[]
    for i,(text,box) in enumerate(zip(ocr["rec_texts"],ocr["rec_boxes"])):
        if len(text.strip())<3 or not any(possible(text,j) for j in range(len(text))):continue
        x,y,r,d=[max(0,int(t)) for t in box]
        if r-x<1.6*(d-y) or d-y<11:continue
        marks=stamps(image[y:d,x:r])
        for j,k in anchors(text,marks,r-x):
            a,b,w,h,f=marks[k]
            if text[j]=="□":continue
            queue.append((i,j,[x+a,y+b,x+a+w,y+b+h]))
            features.append(f)
    if not queue:return []
    results={};probs=scores(features);scale=supported_size(queue,features,probs)
    for (i,j,box),score,f in zip(queue,probs,features):
        old=ocr["rec_texts"][i]
        group=scale is not None and abs(box[3]-box[1]-scale)<=.09*scale
        if old[j] not in TARGETS:
            if not (group and full_frame(f) and score>=.72):continue
        elif group:
            if not in_group(f,score,old[j]):continue
        elif not isolated(f,score):continue
        rec=results.setdefault(i,dict(i=i,old=old,new=old,reason="同字行尺寸、边框与空心区域复核",hits=[]))
        rec["hits"].append(dict(pos=j,box=box,score=round(float(score),5),height=round(float(f[0]),3),
                                peer_height=scale if group else None))
        rec["new"]=rec["new"][:j]+"□"+rec["new"][j+1:]
    return list(results.values())
