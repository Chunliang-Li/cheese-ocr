"""Frozen Ling45 text path. CPU-only; no corpus, fonts or external model loader."""

import collections, json, math, re, unicodedata as ud
from bisect import bisect_left
from collections import Counter
from pathlib import Path
import cv2
import numpy as np
from rapidfuzz.distance import Levenshtein as Lev
from recognize09 import bucket, resized, pieces as split_gutter
from local_recognizer import gray_line
from .kernels import run_prob, embed, search

ED = Lev
ASSETS = Path(__file__).resolve().parents[1] / 'static_cpu' / 'ling45'
ABC = json.loads((ASSETS / 'alphabet.json').read_bytes())
RULES = json.loads((ASSETS / 'rules.json').read_bytes())
HAN = RULES['han']
HSET = set(HAN)
BOTH = set(RULES['both'])
SY = RULES['sound']

FOCUS = 'ʮʯᴁᴏᴐ'
NEIGH = 'ɥʅɿʏɹɻuɯyæœɔoɛəɪaɐɑiʊ'
SYMS = ['other', 'ʮ', 'ʯ', 'ᴁ', 'ᴏ', 'ᴐ']
CAND24 = 'ʮʯɥuʅɿɯyʊʏɻɹʊvɑɶɪɔɐɩʊʃhʋ'
LABEL24 = 'ʮʯɥuʅɿ'
BARS = '˩˨˧˦˥'
CORN = '꜀꜁꜂꜃꜄꜅꜆꜇'
SIGN = set(['ø', 'ħ', 'ŋ', 'œ', 'ȡ', 'ȴ', 'ȵ', 'ȶ', 'ɐ', 'ɑ', 'ɒ', 'ɔ', 'ɕ', 'ɖ', 'ə', 'ɚ', 'ɛ', 'ɜ', 'ɝ', 'ɣ', 'ɤ', 'ɥ', 'ɦ', 'ɩ', 'ɪ', 'ɫ', 'ɬ', 'ɭ', 'ɮ', 'ɯ', 'ɰ', 'ɱ', 'ɲ', 'ɳ', 'ɴ', 'ɶ', 'ɷ', 'ɸ', 'ɹ', 'ɻ', 'ɿ', 'ʂ', 'ʅ', 'ʈ', 'ʊ', 'ʌ', 'ʏ', 'ʐ', 'ʑ', 'ʔ', 'ʕ', 'ʚ', 'ʣ', 'ʤ', 'ʥ', 'ʦ', 'ʧ', 'ʨ', 'ʮ', 'ʯ', 'ʻ', 'ʽ', '˥', '˦', '˧', '˨', '˩', '̃', '̆', '̊', '̍', '̚', '̥', '̧', '̩', '̯', '̰', 'β', 'ᴀ', 'ᴁ', 'ᴅ', 'ᴇ', 'ᴏ', 'ᴐ', 'ᴔ', 'ᴜ', '‘'])
U = '■'
X = '¤'
CAPS = 'ᴀᴇᴏᴜᴅᴁᴐᴔ'
MKS = '̧̩̥̰̯̃̆̍̊̚'
RARE = 'ɿʅʮʯȴȵȶȡɕʑʂʐʈɖɳɭɻɱɲŋɴɩɷʚɬɮɫɸβɣɚɝɹɰʔʕɦħʦʣʧʤʨʥɤɯɩɷʚɔɐɒʊɪʏøœɜɶʌəɛɑɥ'
TRACE = set(['ȡ', 'ȴ', 'ȵ', 'ȶ', 'ɷ', 'ɿ', 'ʅ', 'ʚ', 'ʣ', 'ʤ', 'ʥ', 'ʦ', 'ʧ', 'ʨ', 'ʮ', 'ʯ', 'ᴀ', 'ᴁ', 'ᴅ', 'ᴇ', 'ᴏ', 'ᴐ', 'ᴔ', 'ᴜ'])
ALLOWED = {'ʮ': 'uɥʅɿʏɯyʊʯ', 'ʯ': 'uɥʅɿʏɯyʊʮ', 'ᴁ': 'æœɛ', 'ᴏ': 'o', 'ᴐ': 'ɔ'}
H = 'ʰ'
MARKS = '‘ʰ'
A = '‘'
TRICK = 'ʽʻʼ’ˈ、'
HEADS = ['ts', 'tʂ', 'tɕ', 'tʃ', 'p', 't', 'k', 'ʨ', 'ʦ', 'ʧ', 'ʈ']

def apply_models(vis,bound,imgs,special=None):
    results=vis.forward(imgs);blocks=[];grays=[]
    for a,parts in zip(imgs,results,strict=True):
        for part,img in zip(parts,pieces(a),strict=True):
            gray=norm(img[:,:,0]);assert part["w"]==gray.shape[1];blocks.append(part);grays.append(gray)
    extract(bound,blocks,grays)
    if special:special(blocks,grays)
    return results

def extract(net,blocks,grays):
    meta=[];xs=[]
    for b,m in zip(blocks,grays,strict=True):
        b["whole"]=[None]*len(b["h"])
        for i,(_,l,r,_,_,_,u,d) in inspectable(b):
            xs.append(window(m,l,r,u,d));meta.append((b,i))
    if xs:
        for (b,i),score in zip(meta,run_prob(net,np.asarray(xs))[:,1],strict=True):b["whole"][i]=round(float(score),6)

def inspectable(b):
    if not any(q[0]=="■" for q in b["p"]):return []
    return [(i,q) for i,q in enumerate(b["h"]) if q[3]>.64 and q[4]>.034 and q[2]-q[1]<(q[7]-q[6])*1.16]

def window(m,l,r,u,d):
    # Center the proposed box horizontally, leave space to see any outside ink.
    scale=30./max(12,d-u);cx=(l+r-1)*.5;cy=(u+d-1)*.5
    a=cv2.warpAffine(m,np.float32([[scale,0,31.5-scale*cx],[0,scale,23.5-scale*cy]]),(64,48))
    # Store candidate extent separately from the pixels in two border rows.
    k=min(31,round(.5*(r-l)*scale));a[:2]=0;a[:2,32-k:32+k]=255;a[-2:]=a[:2]
    return a

def norm(im):
    h,w=im.shape;w=min(1920,int(math.ceil(48*w/h)))
    m=cv2.resize(im,(w,48),interpolation=cv2.INTER_LINEAR)
    # Use robust luminance rescaling on faded paper.
    q=cv2.calcHist([m],[0],None,[256],[0,256]).ravel().cumsum();lo,hi=q.searchsorted(q[-1]*np.array([.025,.87]))
    if hi-lo<55:lo,hi=0,255
    lut=np.clip((hi-np.arange(256))*255./(hi-lo),0,255).astype(np.uint8)
    return cv2.LUT(m,lut)

def pieces(img):
    if min(img.shape[:2])<2:return []
    return split_gutter(gray_line(img))

def side_check(net,blocks,grays):
    xs=[];cases=[]
    for b,gray in zip(blocks,grays,strict=True):
        b["cutprob"]=[None]*len(b["h"])
        for i,(v,q) in enumerate(zip(b["whole"],b["h"],strict=True)):
            if v is None or v>=.75:continue
            c,l,r,sim,gap,alt,top,bot=q;xs.append(checkpatch(gray,l,r,top,bot));cases.append((b,i))
    if xs:
        for (b,i),p in zip(cases,run_prob(net,np.stack(xs))[:,1],strict=True):b["cutprob"][i]=round(float(p),6)

def checkpatch(a,l,r,top,bot):
    # Channels preserve the interior and exterior ink separately.
    scale=25./max(bot-top,14);mat=np.float32([[scale,0,29.5-scale*(l+r-1)/2],[0,scale,17.5-scale*(top+bot-1)/2]])
    v=cv2.warpAffine(a,mat,(60,36));lo=max(0,round(30-scale*(r-l)/2));hi=60-lo
    z=np.zeros((2,36,60),np.uint8);z[0,:,lo:hi]=v[:,lo:hi];z[1]=v-z[0];return z

def add_sounds(net,blocks,grays):
    items=[];xs=[]
    for b,gray in zip(blocks,grays,strict=True):
        b["shape23"]=[None]*len(b["p"])
        for j,(c,x,s) in enumerate(b["p"]):
            if c not in FOCUS+NEIGH:continue
            xs.append(crop23(gray,x));items.append((b,j))
    if xs:
        for (b,j),probs in zip(items,run_prob(net,np.stack(xs)),strict=True):
            i=int(probs.argmax());b["shape23"][j]=[SYMS[i],round(float(probs[i]),6)]

def crop23(m,x):
    v=np.zeros((48,48),np.uint8);l=max(0,x-24);r=min(m.shape[1],x+24)
    if r>l:v[:,l-x+24:r-x+24]=m[:,l:r]
    return v

def add24(net,blocks,grays):
    batch=[];where=[]
    for b,img in zip(blocks,grays,strict=True):
        b["apex"]=[None]*len(b["p"])
        for i,(c,x,score) in enumerate(b["p"]):
            if len(c)!=1 or c not in CAND24:continue
            batch.extend(crop23(img,x+d) for d in (-2,0,2));where.append((b,i))
    if batch:
        pred=run_prob(net,np.stack(batch)).reshape(-1,3,7)
        for (b,i),q in zip(where,pred,strict=True):
            y=q.mean(0);k=int(y.argmax());b["apex"][i]=[(LABEL24+"?")[k],round(float(y[k]),6),round(float(q[:,k].min()),6)]

def evidence25(net,blocks,grays):
    patches=[];back=[]
    for b,g in zip(blocks,grays,strict=True):
        cx=anchors25(b);b["margin25"]=[]
        for x in cx:
            patches.extend(window25(g,x+q) for q in (-2,0,2));back.append((b,x))
    if not back:return
    prob=run_prob(net,np.stack(patches),n=192).reshape([-1,3,9])
    for (b,x),vals in zip(back,prob,strict=True):
        mean=vals.mean(axis=0);idx=int(mean.argmax());b["margin25"].append([x,idx,round(float(mean[idx]),6),round(float(vals[:,idx].min()),6)])

def anchors25(b):
    raw=old25([b]);n=sum(c in HSET for c in raw);path=b["p"];w=b["w"]
    if n<3 or sum(c in CORN and score>.68 for c,x,score in path)<2:return []
    if any(c in BARS+"[]［］/()（）ɿʅʮʯɹɻŋʰɲɕɡʧʦʨəɑɔɛɐɥᴀᴇᴁ" for c in raw):return []
    if any(c not in CORN+"■¤，,、。：；;: .“”「」" and score>.72 for c,x,score in path):return []
    xs=[x for c,x,s in b["v"] if c in HSET];ph=[x for c,x,s in path if c=="■"]
    if len(xs)!=n:xs=ph
    if len(xs)!=n or not .014<n/w<.046:return []
    centers=[]
    for x in xs:
        opts=[(s-.012*abs((u+v)/2-x),(u+v)/2) for c,u,v,s,g,d,a,e in b["h"] if abs((u+v)/2-x)<=8 and s>.60]
        alt=[p for p in ph if abs(p-x)<=7]
        cx=max(opts)[1] if opts else alt[0] if alt else x
        if not 6<=cx<w-5 or centers and cx-centers[-1]<17:return []
        centers.append(round(cx))
    return centers

def old25(blocks):return decode24(blocks,4)

def decode24(parts,level,log=None):return " ".join(revised(b,level,log) for b in parts)

def revised(b,level,log=None):
    text=decode23([b],.95,2);p=b["p"];v=b["apex"];old=tokens24(text);out=list(text)
    if not text or not any(q and q[0] in "ʮʯ" for q in v):return text
    a=[category(z.group()) for z in old];seq=[category(c) for c,_,_ in p];matches={}
    for op,i,h,j,k in ED.opcodes(a,seq):
        if op in ("equal","replace") and h-i==k-j:matches.update({j+d:i+d for d in range(k-j)})
    for j,(raw,x,prob) in enumerate(p):
        if not v[j] or j not in matches:continue
        target,conf,weak=v[j];i=matches[j];z=old[i];initial=z.group()
        if target not in "ʮʯ" or len(initial)!=1 or initial not in "ɥuʅɿʏɯyʊ" or initial==target:continue
        support=b["shape23"][j];partisan=bool(support and support[0]==target and support[1]>=.85)
        if raw in "ʮʯ" and raw!=target:continue
        if raw==target:
            if conf<[1,.995,.980,.935,.89][level] or weak<[1,.96,.91,.82,.68][level] or prob<[1,.75,.48,.30,.16][level]:continue
        elif level<3 or not partisan or conf<.998 or weak<.99 or raw not in "ɥuʅɿʏɯyʊ":continue
        bracket=any(c in text for c in "[［/");phonetic=any(c in text for c in BARS+"ʂʧʦɕȵʰŋɳʔʈ")
        if not bracket and not phonetic and (raw!=target or prob<.82 or weak<.98):continue
        if not (bracket or phonetic) and text.isascii():continue
        if not bracket and not phonetic and not any(c in HSET for c in text):continue
        if len(a)!=len(seq) and (conf<.993 or not (j>0 and matches.get(j-1)==i-1 or j+1<len(seq) and matches.get(j+1)==i+1)):continue
        if log is not None:log.append(["symbol",initial,target,conf,weak,raw,prob,x])
        out[z.start()]=target
    return "".join(out)

def category(c):
    if c in HSET:return "■"
    if c[0] in BARS:return "#"
    if c in "ʮʯɥuʅɿʏɯyʊ":return "@"
    if c in "æᴁœ":return "&"
    if c in "ᴏᴐoɔ":return "%"
    return ud.normalize("NFKC",c) if c in "【】［］（）" else c

def decode23(parts,confirm,level,log=None):
    return " ".join(patch_sound(checked([b],confirm,log),b,level,log) for b in parts)

def checked(parts,confirm,log=None):
    result=[]
    for b in parts:
        w=[.80 if (x is not None and x<.75 and (p is None or p<confirm)) else x for x,p in zip(b["whole"],b["cutprob"],strict=True)]
        # Cancellation of a veto is not positive evidence for a new edit.
        result.append(dict(b,whole=w))
    return decode22(result,.75,.86,log)

def decode22(parts,cut,accept,log=None):
    return " ".join(phonfix(completed(b,cut,accept,log),b["p"],2,log,b) for b in parts)

def completed(b,cut,accept,log=None):
    ready=[];anchors=[(x,v) for c,x,v in b["p"] if c=="■" and v>.46]
    if not anchors:return b["v"]
    revised=hanfix(b,2,log).copy();removed=set()
    # Audit only selected, unambiguous 1:1 substitutions. Never alter the anchor set.
    for q,sc in zip(b["h"],b["whole"],strict=True):
        c,l,r,sim,gap,runner,y,z=q;mid=(l+r)/2
        if sc is not None and sc<cut and [c,mid,sim] in revised:
            raw=[v for v in b["v"] if l-1<=v[1]<=r+1]
            if len(raw)==1 and raw[0][0] in HSET and raw[0][0]!=c and raw[0][2]>.84:
                ix=revised.index([c,mid,sim]);revised[ix]=raw[0];removed.add(ix)
                if log is not None:log.append(["keep",c,raw[0][0],sc])
        if accept>1 or sc is None or sc<.995 or sim<accept or gap<.118:continue
        if (r-l)<.83*(z-y) or not any(v>=.92 and abs(x-mid)<=5 for x,v in anchors):continue
        ready.append((sim+.38*gap,c,l,r,mid,sim,sc))
    if not ready:return revised
    revised=revised.copy();used=[]
    for _,c,l,r,mid,sim,sc in sorted(ready,reverse=True):
        if any(l<e and r>s for s,e in used):continue
        targets=[(i,orig,x,p) for i,(orig,x,p) in enumerate(revised) if orig!=" " and l-1<=x<=r+1]
        if len(targets)!=1:continue
        i,orig,x,p=targets[0]
        if i in removed or c==orig or orig not in HSET or abs(x-mid)>8 or p>=.975 or [orig,x,p] not in b["v"]:continue
        if len(anchors)==1 and sim<.924:continue
        if log is not None:log.append(["whole",orig,c,sim,sc])
        revised[i]=[c,mid,sim];used.append((l,r))
    return revised

def hanfix(b,level,log):
    orig=b["v"];p=b["p"];xs=[x for c,x,v in p if c==U and v>.46]
    if not level or not xs:return orig
    anchors=sum(c in BOTH and sim>=.73 and gap>=.07 and any(abs(x-(l+r)/2)<7.5 for x in xs) for c,l,r,sim,gap,*_ in b["h"])
    ranked=[]
    for c,l,r,sim,gap,runner,y,z in b["h"]:
        mid=(l+r)/2;ht=z-y;off=min(abs(tx-mid) for tx in xs)
        if off>min(9,.32*(r-l)):continue
        if r-l<ht*(.78 if c not in BOTH else .697) and (sim<.975 or off>3):continue
        if c not in BOTH and r-l<ht*.82 and sim<.935:continue
        if c not in BOTH and len(xs)<3 and (off>4 or sim<.89):continue
        candidate=[i for i,(k,x,v) in enumerate(orig) if l-1<=x<=r+1 and k!=" "]
        if not candidate:
            if len(xs)<2 or len(xs)<=sum(x[0] in HSET for x in orig) or not (anchors>=2 or c in BOTH):continue
            if sim<.78 or gap<.115 or off>6:continue
            i=next((k for k,t in enumerate(orig) if t[1]>mid),len(orig));ranked.append((sim,i,i,l,r,c,mid,sim));continue
        if len(candidate)>3:continue
        i,j=candidate[0],candidate[-1]+1;raw=orig[i:j];a=string(raw).strip()
        if c==a or c in a:continue
        oldmax=max(t[-1] for t in raw);is_h=any(k in HSET for k in a)
        if sum(k in HSET for k in a)>=2 or (is_h and len(a)>1 and oldmax>.95):continue
        if abs(sum(x for k,x,v in raw if k!=" ")/len(candidate)-mid)>10.0:continue
        if any(k in "[]()/（）《》、，。:" for k in a):continue
        strong=anchors>=2 or c in BOTH
        if not strong and not is_h:continue
        if len(xs)==1 and oldmax>=.978 and (off>4.5 or sim<.92 or c not in BOTH):continue
        if len(xs)==1 and (r-l)<ht*.72:continue
        if is_h and oldmax>.93 and c not in BOTH and off>4.5:continue
        if len(xs)==1 and c not in BOTH and sim<.9:continue
        if oldmax>.985 and (not strong and not anchors or len(a)==1 and 0x3400<=ord(a)<0x4e00):continue
        if not strong and oldmax>.88 and anchors<1:continue
        if not strong and any(k in SIGN for k in a):continue
        simmin=[0,.80,.71,.64,.59][level];gapmin=[0,.115,.071,.041,.023][level]
        if not strong:simmin+=.11;gapmin+=.044
        if off>6:simmin+=.058;gapmin+=.045
        if not strong and oldmax>.96 and sim<.93:continue
        if sim<simmin or gap<gapmin:continue
        quality=sim+.43*gap-.005*abs(ht-r+l)
        ranked.append((quality,i,j,l,r,c,mid,sim))
    edits=[]
    for _,i,j,l,r,c,mid,sim in sorted(ranked,reverse=True):
        if any((l<r2 and r>l2) or (i<j2 and j>i2) for i2,j2,l2,r2,*_ in edits):continue
        edits.append((i,j,l,r,c,mid,sim))
    old=orig.copy()
    for i,j,_,_,c,mid,sim in sorted(edits,reverse=True):
        if log is not None:log.append(["han",string(orig[i:j]),c,sim])
        old[i:j]=[[c,mid,sim]]
    return old

def string(a):return "".join(t[0] for t in a)

def phonfix(old,p,level,log,b=None):
    result=cornerfix(old,p,level,log)
    if result is not None:return result
    if not p or not old or not level:return string(old)
    edits=[];i=0;b=b or {}
    while i<len(p):
        start,x,v=p[i];end={"[":"]","/":"/","(":")"}.get(start)
        if end and v>.64:
            j=next((k for k in range(i+1,min(len(p),i+19)) if p[k][0]==end),None)
            unclear=not j and start=="[" and p[-1][0]==X and p[-2][0][0] in BARS
            if unclear:j=len(p)-1
            if j and (p[j][2]>.5 or unclear):
                x2=p[j][1];new=p[i+1:j];a=[z for z,(c,m,t) in enumerate(old) if x-11<=m<=x2+13 and c!=" "]
                if a:
                    left=next((z for z in a if old[z][0] in "[［(/〔【" and abs(x-old[z][1])<=15),None)
                    right=next((z for z in reversed(a) if old[z][0] in "]］)/〕】" and abs(x2-old[z][1])<=17),None)
                    u=left if left is not None else a[0];t=right+1 if right is not None else a[-1]+1
                    if i==0 and left is not None and not any(z[0] in HSET for z in old[:u]):u=0
                    if j==len(p)-1 and not any(z[0] in HSET for z in old[t:]) and len(old)-t<=2:t=len(old)
                    if left is not None or right is not None or level>=3 and confidence(p[i:j+1])>.94:
                        prev=old[left+1 if left is not None else u:right if right is not None else t]
                        fix=soundedit(prev,new,b,level,True)
                        if fix and (not unclear or start=="[" and left is not None):edits.append((u,t,start+fix+end,confidence(new)))
                i=j+1;continue
        i+=1
    if not edits and not any(c in "[(/]" for c,x,v in p):
        for m in re.finditer(r"[^■¤,;:。、]+","".join(c[:1] for c,x,v in p)):
            i,j=m.span();seg=p[i:j];a=0 if i==0 else (p[i-1][1]+seg[0][1])/2-1;d=9999 if j==len(p) else (p[j][1]+seg[-1][1])/2+3
            match=[k for k,(c,x,v) in enumerate(old) if a<=x<=d and c!=" "]
            if not match:continue
            u,t=match[0],match[-1]+1;fix=soundedit(old[u:t],seg,b,level,False)
            if fix:edits.append((u,t,fix,confidence(seg)))
    last=len(old);res=old.copy()
    for i,j,out,conf in sorted(edits,reverse=True):
        if not (0<=i<j<=last):continue
        if log is not None:log.append(["ipa",string(old[i:j]),out,round(conf,5)])
        res[i:j]=[[out,None,conf]];last=i
    return string(res)

def confidence(parts):return sum(t[2] for t in parts)/max(1,len(parts))

def cornerfix(old,p,level,log):
    if not level or not p or not any(c in CORN for c,x,v in p):return None
    if not all(c in U+CORN+"、,。：:;" for c,x,v in p):return None
    vals=[v for c,x,v in p if c in CORN];num=len(vals)
    if min(vals)<[1,.965,.87,.67,.40][level] or confidence(p)<[1,.97,.90,.79,.68][level]:return None
    if num<2 and (min(vals)<.999 or len(p)>4 or old and string(old).strip() in HSET):return None
    marks=[];seen=set();oldhan=[(c,x) for c,x,v in old if c in HSET]
    if len(oldhan)!=sum(c==U for c,x,v in p):return None
    seq=iter(oldhan)
    for j,(c,x,v) in enumerate(p):
        if c==U:
            c0,m=next(seq)
            if abs(m-x)>20:return None
            marks.append(c0)
        elif c in CORN:
            k=j+(1 if CORN.index(c)<4 else -1)
            if not (0<=k<len(p) and p[k][0]==U) or k in seen:return None
            seen.add(k);marks.append(c)
        else:marks.append(c)
    txt="".join(marks)
    if log is not None:log.append(["corner",string(old),txt,min(vals)])
    return txt

def soundedit(prev,new,b,level,bracket):
    if not prev or not new or len(new)>13:return None
    raw=string(prev);was=raw.strip();out=string(new);qq=confidence(new)
    if not was or compact(was)==compact(out) or any(t in out for t in U+X+CORN+".,;:[]!/()、。"):return None
    if was.isascii() and len(was)==1 and was.isupper() and not ("[" in string(b["v"]) or "/" in string(b["v"])):return None
    if "/" not in string(b["v"]) and "[" not in string(b["v"]) and len(was)==1 and was.isascii() and was.isalpha():return None
    # Require a consonant to the left and a following vowel. Never change trailing numeral tones.
    asp=re.match(r"^(ts|tɕ|tʂ|tʃ|[ptkʈʦʨʧ])([‘ʻʽ])(?=[a-zɑɔɛɤʅʮʯɥɿɐəɯ])",out)
    aq=next((v for k,_,v in new if k in "‘ʻʽ"),0.)
    asp=asp if asp and aq>=.36 and was.startswith(asp[1]) and not set(was)&set("ʰʱʼ’") else None
    if re.fullmatch("[A-Z]{2,}",was) or (not bracket and was.isascii() and was.isalpha() and (was.isupper() or was.istitle())):return None
    if any(c in was and c not in out for c in "J17") or len(out)<len(was) and set(out)<set(was) and not set(was)&set(BARS) and not set(out)&set(CAPS):return None
    if not set(out)&SIGN or len(was)>16 or " " in was or any(k in was for k in "|,，。：；;/[]()͜͡") :return None
    raised=re.search(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]",was)
    if raised and (not asp or raised.start()!=len(asp[1]) or raised.end()==len(was) or not raised.group() in "⁴⁵⁶" or re.search(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]",was[raised.end():])):return None
    if any(k in was and k not in out for k in "ˡʲʷʱˠˤˌˑʴʰ"):return None
    if any(k in was and k not in out for k in "ˀˈ") and not (asp and aq>.75 and was[len(asp[1]):].startswith(("ˈ","ˀ"))):return None
    if any(c in HSET for c in was) and not bracket:return None
    if not set(out)&set(CAPS) and not set(out)&set(BARS) and not asp and not set(out)&set(RARE+MKS):return None
    bt=[(c,x,v) for c,x,v in new if c[0] in BARS];di=ED.distance(compact(was),compact(out))
    pref=was;end="";support=False;cap=any(t in CAPS for t in out)
    if bt:
        if len(bt)!=1 or new[-1][0]!=bt[0][0]:return None
        tone,tx,tq=bt[0];hit,mass=tone_at(b,tone,tx);motif=re.search(r"[˩˨˧˦˥]+$",was);target=out[:-len(tone)]
        if not target:return None
        if motif:pref=was[:motif.start()];end=motif.group()
        if not asp and any(k in BARS for k in pref) and not (pref.endswith("ɹ") and hit>.85):return None
        support=(hit>.49 or (mass>.93 and tq>.968)) and tq>.57
        if not support and not (bracket and tq>.985 and len(tone)<=2 and was.endswith("ɹ"+end) and target[-1]!="ɹ"):return None
        if not end and len(tone)==3 and (pref.endswith(("ɹ","ɻ","ɿ","ʅ")) or hit<.92):return None
        if not end and was.endswith(("ɹ","ɻ","ɿ","ʅ")) and len(tone)==1 and hit<.88:return None
        if not end and pref.endswith(("ɹ","ɻ")) and len(tone)>=3:return None
        if pref.endswith("ɹ") and not target.endswith("ɹ") and any(k[0]=="ɹ" and abs(k[1]-tx)<=14 for k in prev):pref=pref[:-1]
        if end!=tone and (tq>.74 or hit>.88):
            if target!=pref and not cap:
                if any(c in "‘ʻʽ" for c in target):
                    for a in "‘ʻʽ":
                        if a in target:pref=re.sub(r"[“”‘’⁴⁶ʼ′ʻʽ]",a,pref,count=1);break
                # Do not reinterpret a confident original vowel or a diacritic in order to change pitch.
                if pref and (any(k in "ʮʯ" for k in target) or confidence(prev)>.95 or any(ud.combining(ch) for ch in pref)) and ED.distance(compact(pref),compact(target))<=2:out=pref+tone
            if was==out:return None
        if end==tone and not cap and not set(out)&set("‘ʻʽ") and confidence(prev)>.83:return None
    elif any(c in BARS for c in was):return None
    if asp and bt and not set(out)&set("‘ʻʽ"):
        h0=asp[1];at=len(h0)
        if out.startswith(h0) and len(out)>at and out[at] in "ˀˈ⁴⁵⁶“”:" :out=h0+asp[2]+out[at+1:]
    if "ʮ" in out or "ʯ" in out:
        if not cap and any(c in was for c in "ɥuʅ") and not any(c in was for c in "ʮʯ") and bt and end==bt[0][0]:return None
    if cap and not support:
        if ("ᴏ" in out and "o" in was or "ᴐ" in out and "ɔ" in was) and confidence(prev)>.80:return None
        if not bracket and len(new)<2:return None
    if not (cap or support or asp) and not bracket:return None
    if not bracket and (di>3 or len(out)>9 or len(was)>10):return None
    if asp and not bracket and (len(was)>8 or not (re.search(r"[ˀˈ⁴⁵⁶‘ʻʽ“”]",was) or aq>.93 and confidence(prev)<.96)):return None
    weak=min(c[2] for c in new);oldconf=confidence(prev)
    if not (support or cap or asp):
        if oldconf>.955 and min(e[2] for e in prev)>.91:return None
        if not set(out)&set(RARE+MKS+"‘ʻʽ"):return None
        if not set(out)&set("‘ʻʽ") and set(was)&set("‘ʻʽ"):return None
        if any(ud.combining(ch) and ch not in out for ch in was):return None
        if level<=1 and not set(out)&TRACE:return None
    q=[1,.977,.929,.85,.76][level];f=[1,.79,.55,.31,.16][level]
    if asp:
        if set(was)&set("‘ʻʽ") and not bt:return None
        # The two common open-quote codepoints can share one physical glyph.
        q=.74 if bracket else .815;f=.23
    elif cap or support:q-=.065;f-=.16
    elif not set(out)&(TRACE|set("‘ʻʽ")):q+=.05;f+=.08
    if not bracket and not asp:q+=.047;f+=.1
    if qq<q or weak<f or di>max(4,len(out)*.87):return None
    return out

def compact(text):
    return "".join(ud.normalize("NFKC",c) if ud.category(c).startswith("P") and ud.decomposition(c).startswith(("<wide>","<narrow>")) else c for c in ud.normalize("NFC",text) if not c.isspace())

def tone_at(b,c,x):
    test=[a for a in b.get("tone",[]) if a[0]-7<=x<=a[1]+7 and a[1]-a[0]>=6]
    hit=max([v for l,r,k,v,t in test if k==c]+[0]);mass=max([u for *_,u in test]+[0])
    return hit,mass

def patch_sound(s,b,level,log):
    p=b["p"];local=b["shape23"]
    if not s or not any(v and v[0] in FOCUS for v in local):return s
    current=list(re.finditer(r"[˩˨˧˦˥]+|[^s]",s));a=[category(z.group()) for z in current];q=[category(c) for c,_,_ in p]
    if not a or not q:return s
    align={}
    for op,i,h,j,k in ED.opcodes(a,q):
        if op in ("equal","replace") and h-i==k-j:align.update({j+d:i+d for d in range(k-j)})
    out=list(s);bracket="[" in s or "/" in s or "［" in s
    for j,(raw,x,prob) in enumerate(p):
        if j not in align or not local[j]:continue
        c,score=local[j];z=current[align[j]];old=z.group()
        if c not in ALLOWED or old not in ALLOWED[c]:continue
        if c in "ʮʯ":
            if raw!=c:
                if level<3 or not bracket or score<.998 or raw not in "ʮʯɥʅɿuʏ":continue
            elif score<[1,.985,.935,.87,.72][level] or prob<[1,.75,.54,.38,.18][level]:continue
            if not bracket and (score<.985 or prob<.84):continue
        else:
            if not bracket or raw!=c or score<[1,.999,.98,.93,.86][level] or prob<.88:continue
            if c in "ᴏᴐ" and (level<3 or prob<.99 or score<.998):continue
        pos=z.start();out[pos]=c
        if log is not None:log.append(["focus",old,c,score,prob,x])
    return "".join(out)

def tokens24(text):
    # Use explicit non-space filtering: preserve Latin s and all original indices.
    return [z for z in re.finditer("[˩˨˧˦˥]+|.",text) if not z.group().isspace()]

def window25(gray,x):
    left=int(round(x))-40;right=left+80;lo=max(left,0);hi=min(right,gray.shape[1])
    out=np.zeros((48,80),np.uint8)
    if hi>lo:out[:,lo-left:hi-left]=gray[:,lo:hi]
    return out

def decode25(parts,level,trace=None):return " ".join(form25(b,level,trace) for b in parts)

def form25(b,level,trace=None):
    raw=old25([b]);loc=b.get("margin25",[])
    if not loc:return raw
    han,gaps=slot25(raw);xs=[z[0] for z in loc];assert len(han)==len(xs)
    # A misplaced Han throws off every subsequent ordinal. Require coverage over the line.
    ph=[x for c,x,s in b["p"] if c=="■" and s>=.50]
    shape=[];base=[]
    for c,x in zip(han,xs,strict=True):
        shape.append(max((s for a,l,r,s,*_ in b["h"] if a==c and abs((l+r)/2-x)<=5),default=0.))
        base.append(max((s for a,u,s in b["v"] if a==c and abs(u-x)<=7),default=0.))
    covered=all(any(abs(p-x)<=8 for p in ph) for x in xs) and len(ph)==len(xs)
    if not covered:
        if level==1 or not all(s>.70 or v>.94 for s,v in zip(shape,base)):return raw
        if any(min(abs(p-x) for x in xs)>12 for p in ph):return raw
        if any(y-x>62 or y-x<24 for x,y in zip(xs,xs[1:])):return raw
    if any(c in raw for c in "〔〕【】{}<>／ːˑ˞ʔ"):return raw
    # Each gap has two independent sides: right of the previous or left of the next Han.
    glyphs=[[] for _ in gaps];punct=[[] for _ in gaps]
    for c,x,p in b["p"]:
        j=bisect_left(xs,x)
        if c in CORN:glyphs[j].append((c,x,p))
        elif c in "、，。,;；：“”「」":punct[j].append((c,x,p))
    decisions=[];threshold=[1,.995,.975,.93,.86][level]
    for k,(x,v,score,weak) in enumerate(loc):
        if v==0 or score<threshold or weak<threshold-.135:continue
        right=v>4;j=k+int(right);c=CORN[v-1]
        support=max([p for t,u,p in glyphs[j] if t==c and 8<=abs(u-x)<=35]+[0.])
        double=support>=[1,.97,.89,.70,.50][level]
        if double or level>=3 and score>=.997 and weak>=.983 and not any((t in CORN[4:])==right and p>=.85 for t,u,p in glyphs[j]):
            decisions.append((k,j,c,score,support,double))
    if sum(int(v[-1]) for v in decisions)<2:return raw
    # A conflicting mark already attached to this host is left alone.
    updated=gaps.copy()
    for k,j,c,score,support,double in decisions:
        strong=shape[k]>.73 and base[k]>.85
        if not strong and (level<3 or not (shape[k]>.83 or base[k]>.98)):continue
        if not double and not strong:continue
        if any(t in CORN[:4] for t in updated[k]) or any(t in CORN[4:] for t in updated[k+1]):continue
        original=updated[j];right=j>k
        if any(t in CORN[4:] if right else t in CORN[:4] for t in original):continue
        gc=[t for t in original if t not in CORN and not t.isspace()]
        # Insert only. An ambiguous comma or IPA-like glyph survives unchanged.
        if gc and (not double or len(gc)>1 or gc[0] not in "、，,。：:;；.「」“”"):continue
        updated[j]=c+original if right else original+c
        if trace is not None:trace.append(["corner25",k,han[k],c,score,support,gaps[j],updated[j]])
    out=updated[0]+"".join(c+gap for c,gap in zip(han,updated[1:],strict=True))
    assert [t for t in out if t in HSET]==han
    return out

def slot25(s):
    han=[];gaps=[""]
    for c in s:
        if c in HSET:han.append(c);gaps.append("")
        else:gaps[-1]+=c
    return han,gaps

def hanread(han,imgs):
    net,bank=han;out=[[] for _ in imgs];meta=[];patch=[]
    def flush():
        if not patch:return
        vec=embed(net,np.stack(patch));vs,top=search(vec,bank,10)
        for (i,(l,r,u,d)),vals,choices in zip(meta,vs,top):
            if vals[0]<.38:continue
            at=int(np.argmax(choices!=choices[0]));c=HAN[int(choices[0])]
            out[i].append([c,l,r,round(float(vals[0]),5),round(float(vals[0]-vals[at]),5),HAN[int(choices[at])],u,d])
        patch.clear();meta.clear()
    for i,m in enumerate(imgs):
        for box,a in proposals(m):
            patch.append(a);meta.append((i,box))
            if len(patch)>=768:flush()
    flush();return out

def proposals(m):
    # Column gaps on a cleaned binary copy, classification on the grayscale ink.
    h,w=m.shape;v,bw=cv2.threshold(m,0,255,cv2.THRESH_BINARY|cv2.THRESH_OTSU)
    if v<45:bw=(m>70).astype(np.uint8)*255
    count,labels,st,_=cv2.connectedComponentsWithStats(bw,8);keep=(st[:,4]>=4)&(st[:,2]+st[:,3]>=5);keep[0]=False
    mask=keep[labels];xx=mask.any(0);ids=np.flatnonzero(np.diff(np.r_[False,xx,False].astype(np.int8)))
    runs=ids.reshape(-1,2).tolist();out=[]
    for i,(l,end) in enumerate(runs):
        for q,(b,r) in enumerate(runs[i:i+7]):
            a=r-l
            if a>50:break
            if q>0 and b-end>10:break
            end=r
            if a<14:continue
            yy=np.nonzero(mask[:,l:r].any(1))[0]
            if not len(yy):continue
            u,d=int(yy[0]),int(yy[-1])+1;ht=d-u
            if not (19<=ht and .54<=a/ht<=1.43):continue
            if mask[u:d,l:r].sum()<max(70,ht*a*.118):continue
            # Dim isolated flecks without cutting the thin edges of a main stroke.
            cut=m[u:d,l:r].copy();cut[~cv2.dilate(mask[u:d,l:r].astype(np.uint8),np.ones((3,3),np.uint8)).astype(bool)]=0
            im=normink(cut);out.append(((l,r,u,d),im))
    return out

def normink(x,side=32):
    y,u=np.where(x>max(16,int(x.max())*.29))
    if not len(u):return np.zeros((side,side),np.uint8)
    x=x[y.min():y.max()+1,u.min():u.max()+1];h,w=x.shape;s=(side-4)/max(h,w)
    a,b=max(1,round(w*s)),max(1,round(h*s));dst=np.zeros((side,side),np.uint8);i=(side-b)//2;j=(side-a)//2
    dst[i:i+b,j:j+a]=cv2.resize(x,(a,b),interpolation=cv2.INTER_AREA if s<1 else cv2.INTER_LINEAR)
    return dst

def vpath(ids,p):
    res=[];last=-1
    for i,c in enumerate(ids):
        if c and c!=last:res.append([ABC[c],i,i,float(p[i])])
        elif c:res[-1][2]=i;res[-1][3]=max(res[-1][-1],float(p[i]))
        last=c
    return [[c,(i+j)*4+4,round(v,5)] for c,i,j,v in res]

def extent(w):return ((w+31)//32)*32

def decode(sym,idx,p):
    res=[];last=-1
    for i,c in enumerate(idx):
        if c and c!=last:res.append([sym[c],i,i,float(p[i])])
        elif c:res[-1][2]=i;res[-1][3]=max(res[-1][-1],float(p[i]))
        last=c
    return [[c,(i+j)*2+1,round(v,5)] for c,i,j,v in res]

def cuts(gray):
    x=cv2.GaussianBlur(gray,(3,3),.40);_,bw=cv2.threshold(x,0,255,cv2.THRESH_BINARY|cv2.THRESH_OTSU)
    _,lab,boxes,_=cv2.connectedComponentsWithStats(bw,8);out=[]
    for i,(l,t,w,h,area) in enumerate(boxes[1:].tolist(),1):
        if not (7<=h<=42 and .23<=w/h<=1.59 and area>=12):continue
        roi=np.s_[t:t+h,l:l+w];sel=(lab[roi]==i).astype(np.uint8);v=np.where(cv2.dilate(sel,np.ones((3,3),np.uint8)),gray[roi],0).astype(np.uint8)
        im=np.zeros((28,32),np.uint8);im[2:26,2:30]=cv2.resize(v,(28,24),interpolation=cv2.INTER_AREA if h>24 else cv2.INTER_LINEAR)
        im[0:2,2:2+min(round(w/h*20),29)]=255;out.append(([l,l+w,t,t+h],im,area))
    return out

def sense36(images,old,base,net,cal):
    records=[];buf=[];keep=[]
    for i,(im,t) in enumerate(zip(images,old,strict=True)):
        m=mode35(t);q=dict(mode=m,before=t,quality=0.,orig=[],tuned=[]);records.append(q)
        if not m or im.shape[1]>24*im.shape[0]:continue
        q["quality"]=quality(im,cal)
        if q["quality"]<.80:continue
        keep.append(i);buf.extend(views(im))
    if buf:
        for k,model in [("orig",base),("tuned",net)]:
            if model is None:continue
            preds=decode31(model,buf)
            for j,i in enumerate(keep):
                extract=spans if records[i]["mode"]=="bracket" else tail35;records[i][k]=[extract(t) for t in preds[3*j:3*j+3]]
    return records

def mode35(t):
    if any(c in t for c in CORN+"⁰¹²³⁴⁵⁶⁷⁸⁹"):return None
    if canread(t):return "bracket"
    if "[" in t or "]" in t or t.count("音")!=1:return None
    z=t.split("音",1)[1].rstrip("。，；,; ")
    if 1<=len(z)<=14 and not any(c in HSET or c.isspace() for c in z) and any(c in BARS for c in z):return "suffix"
    return None

def canread(old):
    return "[" in old and len(bounds(old))==old.count("[")==old.count("]") and not any(c in old for c in CORN+"⁰¹²³⁴⁵⁶⁷⁸⁹")

def bounds(t):return list(re.finditer(r"\[([^\[\]]{1,24})\]",t))

def quality(g,cal):
    if min(g.shape[:2])<6:return 0.
    f=np.clip((photo(g)-cal["avg"])/cal["sd"],-6.,6.);return round(float(sigmoid34(np.r_[f,1.]@cal["coef"])),6)

def photo(im):
    a=gray29(im);x=a.astype(np.float32)/255.;ink=(x<.5).astype(np.uint8);e=cv2.morphologyEx(ink,cv2.MORPH_GRADIENT,np.ones((3,3),np.uint8)).astype(bool)
    if e.sum()<4:return np.zeros(46,np.float64)
    m=x[e];b=cv2.GaussianBlur(ink.astype(np.float32),(5,5),.84);z=cv2.GaussianBlur(x,(5,5),.84);dy,dx=np.gradient(x);v=np.hypot(dx,dy);lap=np.abs(cv2.Laplacian(x,cv2.CV_32F));w=np.abs(ink-(b>.5).astype(np.float32))
    hist=np.bincount((a[e]//16).astype(int),minlength=16)/len(m);bg=~e&(x>.5);fg=~e&(x<=.5)
    extra=[np.mean((m>p)&(m<1-p)) for p in (.01,.04,.12,.20,.3,.4)]
    for q in [v,lap,np.abs(x-z),np.abs((1-x)-b),np.minimum(x,1-x)]:extra.extend([q[e].mean(),q[e].std(),np.mean(q[e]>.28)])
    extra.extend([w[e].mean(),np.mean(m<.01),np.mean(m>.99),np.mean((x[bg]<.995)) if bg.any() else 0.,np.mean((x[fg]>.005)) if fg.any() else 0.,np.mean((m>.48)&(m<.52)),np.mean(np.maximum(np.abs(dx[e]),np.abs(dy[e]))>.48),np.mean(np.minimum(np.abs(dx[e]),np.abs(dy[e]))<.03),np.mean(((m*255).astype(int)%16)==0)])
    return np.r_[hist,extra].astype(np.float64)

def gray29(g):return cv2.cvtColor(g,cv2.COLOR_BGR2GRAY) if g.ndim==3 else g

def sigmoid34(t):return 1./(1.+np.exp(-np.clip(t,-45,45)))

def spans(tokens):
    out=[];buf=None
    for tok,x,p in tokens:
        if tok=="[":
            if buf is not None:return []
            buf=[];continue
        if tok=="]":
            if not buf:return []
            out.append((ud.normalize("NFC","".join(q for q,s in buf)),min(s for q,s in buf)));buf=None;continue
        if buf is not None:buf.append((tok,p))
    return out if buf is None else []

def tail35(tokens):
    seq=list(tokens)
    while seq and seq[-1][0] in "。，；,;":seq.pop()
    i=max((k for k,(x,u,s) in enumerate(seq) if x==U),default=-1)
    if i<0 or i+1==len(seq):return []
    buf=seq[i+1:];return [(ud.normalize("NFC","".join(x for x,u,s in buf)),min(s for _,_,s in buf))]

def views(img):
    im=norm(gray29(img));h,w=im.shape
    def shifted(a,b):return cv2.warpAffine(im,np.array([[a,0,(1-a)*w/2],[0,b,(1-b)*24]],np.float32),(w,h),flags=cv2.INTER_LINEAR,borderValue=0)
    return [im,shifted(.983,1.045),shifted(1.012,.952)]

def merge36(rec,cfg,branch="tuned"):
    old=rec["before"];seq=rec[branch]
    if not seq or rec["quality"]<cfg["cut"]:return old
    boxes=[a.span(1) for a in bounds(old)] if rec["mode"]=="bracket" else [(old.index("音")+1,len(old.rstrip("。，；,; ")))]
    if len(seq[0])!=len(boxes):return old
    chunks=[];p=0
    for i,(a,b) in enumerate(boxes):
        x=old[a:b];chunks.append(old[p:a]);p=b;y,s=seq[0][i];diff=bare(x)!=bare(y);needed=3 if diff else cfg["need"];threshold=max(.87,cfg["score"]) if diff else cfg["score"]
        votes=sum(q[i][0]==y and q[i][1]>=threshold for q in seq if len(q)==len(boxes))
        chunks.append(revise36(x,y,cfg["loose"]) if votes>=needed and s>=threshold else x)
    out="".join(chunks)+old[p:];assert bare(out)==bare(old) and not anchored(old)-anchored(out);return out

def anchored(s):
    pos=0;out=Counter()
    for c in ud.normalize("NFD",s):
        if ud.combining(c):out[pos,c]+=1
        elif c not in BARS:pos+=1
    return out

def bare(s):return "".join(c for c in ud.normalize("NFD",s) if not ud.combining(c) and c not in BARS)

def revise36(x,y,loose):
    if x==y or not x or not y or len(y)>16 or not bare(y):return x
    if any(c in HSET or c in U+X+"0123456789,，;；。/[]()﹝﹞“”{}#|!?《》:" or c.isspace() for c in x+y):return x
    if not any(c.isalpha() for c in bare(y)) or re.search("["+BARS+"][^"+BARS+"]",y):return x
    a,b=projection(x)["tones"],projection(y)["tones"]
    if len(b)>3 or a and not b:return x
    if bare(x)==bare(y):
        if anchored(x)-anchored(y) or any(i==0 or n>1 for (i,c),n in anchored(y).items()):return x
        if a==b and anchored(x)==anchored(y):return x
        return y
    if loose and a and b and x.endswith(a) and a!=b and Lev.distance(bare(x),bare(y))==1 and len(bare(x))>=2:return x[:-len(a)]+b
    return x

def projection(t):
    t=checktext(t);d=ud.normalize("NFD",t)
    return dict(text=t,han=han29(t),other="".join(c for c in t if c not in HSET and c not in "[]，,。;；“”"),tones="".join(c for c in t if c in BARS),marks="".join(c for c in d if ud.combining(c)))

def checktext(text):return compact(text).replace("，",",").replace("；",";")

def han29(s):return "".join(c for c in s if c in HSET)

def active40(t,cfg,branch="tuned"):
    a=t["before"];z=zones37(a);seq=t[branch]
    if not z or not seq or any(c.isdigit() or c in CORN for c in a):return a
    result=[];k=0
    for i,(l,r) in enumerate(z):
        result.append(a[k:l]);k=r;span=a[l:r];x=span.strip();h=onset37(x);j=len(h)
        if not h or j>=len(x) or any(c in MARKS+"ʽʻʼ’ˈˀ" or c in HSET for c in x):result.append(span);continue
        def votes(paths,cut,pair):
            q=[]
            for view in paths:
                if len(view)!=len(z):continue
                y,p,local=view[i]
                if p>=cut and local>=pair:
                    new=edit37(x,y,cfg)
                    if new!=x:q.append(new)
            return q
        prop=votes(seq,cfg["cut"],cfg["joint"])
        if len(prop)<cfg["views"] or len(set(prop))>1:result.append(span);continue
        if x[j]=="、":
            # Do not treat punctuation in normal prose as aspiration. Require a reading inside a single phonetic syllable.
            if len(x)<=j+1 or not x[j+1].isalpha() or any(c in x[j+1:] for c in "、。，；,; "):result.append(span);continue
            if len(prop)<3:result.append(span);continue
        elif len(votes(t["orig"],.25,.12))<cfg["agree"]:result.append(span);continue
        result.append(span.replace(x,prop[0],1))
    out="".join(result)+a[k:];assert all(projection(a)[k]==projection(out)[k] for k in ("tones","marks","han")) and a.count(H)==out.count(H);return out

def edit37(x,y,policy):
    h=onset37(x);j=len(h)
    if not h or len(x)<=j or any(c in x for c in MARKS) or any(c.isspace() or c in HSET for c in x):return x
    if not y.startswith(h+A) or y.count(A)!=1 or len(y)<=j+1:return x
    if any(c in y for c in TRICK+H+U+X+"0123456789") or not y[j+1].isalpha() or y[j+1] in BARS:return x
    a=plain37(x[j:]);b=plain37(y[j+1:])
    if not a or not b:return x
    if a==b:return x[:j]+A+x[j:]
    if a[0] in policy["noise"] and a[1:]==b:return x[:j]+A+x[j+1:]
    return x

def onset37(t):return next((h for h in HEADS if t.startswith(h)),"")

def plain37(t):return re.sub("["+BARS+"]+$","",ud.normalize("NFC",t))

def zones37(t):
    if any(c in t for c in CORN):return []
    if "[" in t or "]" in t:
        bounds1=[m.span(1) for m in bounds(t)];return bounds1 if len(bounds1)==t.count("[")==t.count("]") else []
    if t.count("音")==1:
        a=t.index("音")+1;b=len(t.rstrip("。，；,; "))
        if a<b and b-a<=15 and not any(c in HSET for c in t[a:b]):return [(a,b)]
    return []

def evidence37(images,texts,base,net):
    keep=[];buf=[];res=[]
    for i,(g,old) in enumerate(zip(images,texts,strict=True)):
        q=dict(before=old,orig=[],tuned=[]);res.append(q);zones=zones37(old)
        if not zones or g.shape[1]>24*g.shape[0]:continue
        if not any(onset37(old[a:b]) and not any(c in old[a:b] for c in MARKS) for a,b in zones):continue
        keep.append(i);buf.extend(views(g))
    if buf:
        for k,m in [("orig",base),("tuned",net)]:
            if m is None:continue
            paths=decode31(m,buf)
            for j,i in enumerate(keep):res[i][k]=[extract37(p,"[" in texts[i]) for p in paths[3*j:3*j+3]]
    return res

def extract37(path,bracket):
    if bracket:
        seq=[];buf=None
        for tok,x,s in path:
            if tok=="[":
                if buf is not None:return []
                buf=[]
            elif tok=="]":
                if not buf:return []
                seq.append(buf);buf=None
            elif buf is not None:buf.append((tok,s))
        if buf is not None:return []
    else:
        j=max((i for i,(c,x,s) in enumerate(path) if c==U),default=-1)
        if j<0:return []
        q=[(c,s) for c,x,s in path[j+1:]]
        while q and q[-1][0] in "。，；,;":q.pop()
        seq=[q]
    def detail(buf):
        y=ud.normalize("NFC","".join(c for c,s in buf));pos=next((i for i,(c,s) in enumerate(buf) if c==A),None)
        if pos is None:return [y,0.,0.]
        return [y,buf[pos][1],min(s for c,s in buf[max(0,pos-2):pos+2])]
    return [detail(b) for b in seq]

def details41(p,bracket):
    a=spans(p) if bracket else tail35(p);b=extract37(p,bracket)
    if len(a)!=len(b):return []
    return [[x,minp,u,v] for (x,minp),(y,u,v) in zip(a,b) if x==y]

def bgr(g):return cv2.cvtColor(g,cv2.COLOR_GRAY2BGR) if g.ndim==2 else g

def apply44(t,cfg,net=2):
    a=t["base"];z=zones37(a);parts=[];p=0;rev=[]
    for i,(l,r) in enumerate(z):
        chunk=a[l:r];x=chunk.strip();ev=[[q[i] for q in t["zones"][k] if len(q)==len(z)] for k in (0,1,net)];y,flags=revise44(x,ev,cfg)
        if any(c.isdigit() for c in a):y=x
        if flags:rev.append([l,r,x,flags])
        parts.extend((a[p:l],chunk if y==x else chunk.replace(x,y,1)));p=r
    b="".join(parts)+a[p:];safe41(a,b);return b,rev

def revise44(x,ev,cfg):
    orig,past,now=ev;h=onset37(x);j=len(h);x0,flags=alter41(x,ev,dict(asp=1.01,cut=1.01,agree=3,third=True))
    if x0!=x or any(c.isdigit() or c in CORN or c in HSET for c in x) or not x or not now or len(x)>16:return x0,flags
    if h and not any(c in x for c in MARKS+"ʽʻʼ’ˈˀ") and j<len(x):
        sep=x[j] if x[j] in "、 “" else "";rest=x[j+len(sep):];body=plain37(rest)
        if body and body[0].isalpha() and all((c.isalpha() or ud.combining(c)) and c not in TRICK+CORN+U+X for c in body) and len(body)<=6:
            want=h+A+body;match=lambda q,p:sum(plain37(y)==want and s>=p and c>=.34 for y,_,s,c in q)
            # Only punctuation can be replaced; an explicit number or mark is never erased.
            punctuation=sep=="、" and match(now,.55)>=2 and match(past,.43)>=2 and match(now,.35)==3 and not any(s>=.85 and plain37(y) not in (want,h+body) for y,s,_,_ in orig)
            vacancy=not sep and match(now,.65)==3 and match(past,.55)>=2 and match(orig,.4)>=1
            space=sep in (" ","“") and match(now,cfg["space"])==3 and match(past,.55)>=2 and match(orig,.52)>=2
            if punctuation or vacancy or space:return h+A+rest,flags
    if any(c in x for c in TRICK) or re.search("["+BARS+"][^"+BARS+"]",x):return x,flags
    if len(now)!=3 or len(past)!=3:return x,flags
    y=now[0][0]
    if revise36(x,y,False)==x:return x,flags
    if not robust41(now,y,cfg["cut"]) or not robust41(past,y,cfg["floor"],2):return x,flags
    if any(z!=y and s>=.73 for z,s,_,_ in past):return x,flags
    return y,flags

def alter41(x,ev,cfg):
    raw,past,fresh=ev;h=onset37(x);j=len(h);review=[];y=fresh[0][0] if fresh else ""
    if not x or not y or len(x)>16 or H in x or any(c in HSET or c in CORN for c in x):return x,review
    if h and len(x)>j and y.startswith(h+A) and y.count(A)==1 and not A in x:
        gap=x[j];a=plain37(x[j:]);b=plain37(y[j+1:]);m=gap if a[1:]==b else "" if a==b else None
        if m is not None and b and b[0].isalpha() and not any(c in b for c in MARKS+TRICK+U+X):
            def count(seq,cut):return sum(plain37(u)==plain37(y) and prob>=cut and pair>=min(.42,cut) for u,_,prob,pair in seq)
            if count(fresh,.43)>=2 and count(past,.36)>=2:
                if m in ("", " ","“","、") and not any(c.isdigit() for c in x) and count(fresh,cfg["asp"])>=3 and count(past,.62)>=3 and count(raw,.55)>=2:
                    return x[:j]+A+x[j+int(bool(m)):],review
                if m in ("⁶","́","ʻ","ʽ","ˀ","ˈ","ʼ","’"):review.append([m,A])
    if any(c.isdigit() for c in x):return x,review
    if h and x[j:j+1]==A and x.count(A)==1:
        if y==x.replace(A,"ˈ") and robust41(fresh,y,.63) and robust41(past,y,.63):return y,review
    if revise36(x,y,False)!=x and robust41(fresh,y,cfg["cut"]) and robust41(past,y,.72,cfg["agree"]) and (not cfg["third"] or robust41(raw,y,.54,2)):
        if not any(c in x for c in TRICK) and not re.search("["+BARS+"][^"+BARS+"]",x):return y,review
    return x,review

def robust41(votes,y,cut,need=3):return sum(u==y and p>=cut for u,p,_,_ in votes)>=need

def safe41(a,b):
    if a==b:return True
    assert backbone41(a)==backbone41(b) and han29(a)==han29(b) and a.count(H)==b.count(H) and not anchored41(a)-anchored41(b),(a,b)
    assert [c for c in a if c.isdigit()]==[c for c in b if c.isdigit()];return True

def anchored41(t):return anchored("".join(c for c in t if c not in A+"、ˈ“" and not c.isspace()))

def backbone41(a):
    return "".join(c for c in bare(a) if c not in A+"、ˈ“" and not c.isspace())

def ink32(g):
    x=(255-g).astype(np.uint8);lo=int(np.percentile(x,5));hi=int(x.max());x=np.clip((x.astype(np.float32)-lo)*255/max(hi-lo,45),0,255).astype(np.uint8)
    _,b=cv2.threshold(x,0,255,cv2.THRESH_BINARY|cv2.THRESH_OTSU);n,idx,stats,_=cv2.connectedComponentsWithStats(b)
    if n<=1:return np.zeros((32,32),np.uint8)
    keep=stats[:,4]>=max(2,stats[1:,4].max()*.023);keep[0]=False;mask=cv2.dilate(keep[idx].astype(np.uint8),np.ones((3,3),np.uint8));return normink(x*mask)

def oldpaths(model,imgs):
    res=[None]*len(imgs);groups=collections.defaultdict(list)
    for j in sorted(range(len(imgs)),key=lambda i:imgs[i].shape[1]/imgs[i].shape[0]):groups[bucket(imgs[j])].append(j)
    for width,sel in groups.items():
        n=max(2,11520//width)
        for start in range(0,len(sel),n):
            sub=sel[start:start+n];data=np.stack([resized(imgs[j],width) for j in sub])
            ids,vals=model(data)
            for i,j in enumerate(sub):res[j]=vpath(ids[i],vals[i])
    return res

def predict(net,sym,imgs):
    out=[None]*len(imgs);groups=collections.defaultdict(list)
    for i,im in enumerate(imgs):groups[extent(im.shape[1])].append(i)
    for width,sel in groups.items():
        n=max(1,12288//width)
        for off in range(0,len(sel),n):
            sub=sel[off:off+n];x=np.zeros((len(sub),1,48,width),np.uint8)
            for i,j in enumerate(sub):x[i,0,:,:imgs[j].shape[1]]=imgs[j]
            probs=net(x);ix=probs.argmax(axis=-1);p=probs.max(axis=-1)
            for i,j in enumerate(sub):
                t=math.ceil(imgs[j].shape[1]/4);out[j]=decode(sym,ix[i,:t],p[i,:t])
    return out

def decode31(net,arr):return predict(net,SY,arr)

def verify(loaded,images,paths):
    net,sy=loaded;out=[[] for _ in images];pack=[];meta=[]
    for j,(im,seq) in enumerate(zip(images,paths)):
        if not any(c[0] in BARS for c,x,v in seq):continue
        for (l,r,u,d),a,_ in cuts(im):
            if not any(c[0] in BARS and l-9<=x<=r+9 for c,x,v in seq):continue
            meta.append((j,l,r));pack.append(a)
    if pack:
        p=run_prob(net,np.stack(pack),384)
        for (j,l,r),v in zip(meta,p):
            i=int(v.argmax());out[j].append([l,r,sy[i],round(float(v[i]),4),round(float(1-v[0]),4)])
    return out

class Vision:
    def __init__(self,nets):
        self.v=nets['rec']
        self.ph=nets['phon21'],SY
        self.h=nets['han'],nets['index']
        self.gate=nets['local'],RULES['tones']
    def forward(self,images):
        res=[[] for _ in images];groups=[(i,p) for i,a in enumerate(images) for p in pieces(a)];imgs=[p for i,p in groups]
        if not imgs:return res
        paths=oldpaths(self.v,imgs);prep=[norm(p[:,:,0]) for p in imgs];ha=hanread(self.h,prep)
        ph=predict(*self.ph,prep) if self.ph else [[] for _ in prep]
        extra=verify(self.gate,prep,ph)
        for j,(i,p) in enumerate(groups):res[i].append(dict(v=paths[j],h=ha[j],p=ph[j],tone=extra[j],w=prep[j].shape[1]))
        return res
