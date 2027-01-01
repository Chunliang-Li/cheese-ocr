"""Ling51: independent R2 classifiers, guarded local corrections, shared FP32 optical path."""
from pathlib import Path
import unicodedata as ud
import warnings
import cv2
import numpy as np
from rapidfuzz.distance import Levenshtein as Lev
import ling46
import ling49

ROOT = Path(__file__).resolve().parent

def points(g):
    h,w=g.shape;cut,mask=cv2.threshold(g,0,255,cv2.THRESH_BINARY_INV+cv2.THRESH_OTSU)
    n,lab,bb,cent=cv2.connectedComponentsWithStats(mask,8)
    # Candidate search is broad. Only a trained and calibrated verifier may remove a speck.
    wh=bb[:,2:4];tiny=np.flatnonzero((wh.max(1)<=max(3,.18*h)) & (bb[:,4]<.017*h*h+2) & (np.arange(n)>0))
    if not len(tiny):return [],lab
    text=np.flatnonzero((bb[:,3]>=.24*h)&(np.arange(n)>0))
    if not len(text):return [],lab
    ytop,ybot=np.median(bb[text,1]),np.median(bb[text,1]+bb[text,3]);eh=max(6.,ybot-ytop);output=[]
    left,top,bw,bh,area=bb[1:].T;rt=left+bw;bt=top+bh
    for j in tiny:
        x,y,dx,dy,a=bb[j].tolist();cx,cy=cent[j];r=x+dx;b=y+dy
        gapx=np.maximum(0,np.maximum(left-r,x-rt));gapy=np.maximum(0,np.maximum(top-b,y-bt));dist=gapx**2+gapy**2;dist[j-1]=1000000
        k=int(dist.argmin());near=float(dist[k])**.5
        # Context: vertical support protects the dots on i, tone marks, colons, and broken pieces of Han.
        up=np.min(np.where((gapx<.04*h)&(bt<=y),y-bt,h));down=np.min(np.where((gapx<.04*h)&(top>=b),top-b,h))
        lhs=np.min(np.where((gapy<.07*h)&(rt<=x),x-rt,h));rhs=np.min(np.where((gapy<.07*h)&(left>=r),left-r,h))
        own=lab[y:b,x:r]==j;v=g[y:b,x:r][own]
        feats=[dx/eh,dy/eh,a/eh**2,dx/dy,a/(dx*dy),min(y,h-b)/h,cy/h,(cy-ytop)/eh,(ybot-cy)/eh,near/eh,up/eh,down/eh,lhs/eh,rhs/eh,abs(cx-cent[k+1,0])/eh,abs(cy-cent[k+1,1])/eh,bh[k]/eh,bw[k]/eh,min(x,w-r)/eh,float(v.min())/255,float(v.mean())/255,float(cut)/255,dx,dy,a]
        output.append((int(j),(x,y,dx,dy,a),feats))
    return output,lab

def optical_features(g):
    recs,seg=points(g);out=[];H,W=g.shape
    for idx,box,features in recs:
        x,y,w,h,a=box;r=x+w;b=y+h;px=x+w//2;py=y+h//2
        # Relative density and local stem support distinguish accents and dotted letters from stray ink.
        radius=max(4,round(H*.37));u=max(0,py-radius);d=min(H,py+radius+1);l=max(0,px-radius);z=min(W,px+radius+1)
        sub=seg[u:d,l:z];other=(sub>0)&(sub!=idx);own=seg[y:b,x:r]==idx
        pad=max(1,round(H*.032));c0=max(0,x-l-pad);c1=min(z-l,r-l+pad)
        bands=[other[:y-u,c0:c1],other[b-u:,c0:c1],other[max(0,y-u-pad):b-u+pad,:x-l],other[max(0,y-u-pad):b-u+pad,r-l:]]
        extra=[float(v.mean()) if v.size else 0. for v in bands];extra.extend([float(other.mean()),float(own.mean()),float(np.mean(g[y:b,x:r]))/255])
        out.append((idx,box,features+extra))
    return out,seg

def gray(a):return cv2.cvtColor(a,cv2.COLOR_BGR2GRAY) if a.ndim==3 else a
def bgr(a):return cv2.cvtColor(a,cv2.COLOR_GRAY2BGR) if a.ndim==2 else a
class Classifier:
    def __init__(self, filename="speck53.npz", cutoff=0.999):
        self.cut = cutoff
        with np.load(ROOT / filename, allow_pickle=False) as f:
            self.nodes, self.roots = f["nodes"], f["trees"]

    def predict(self,x):
        x=np.asarray(x,np.float32);ind=np.tile(self.roots,(len(x),1));row=np.arange(len(x))[:,None]
        for _ in range(19):
            v=self.nodes[ind];col=v[:,:,0].astype(np.int32);leaf=col<0
            if leaf.all():return v[:,:,4].mean(1)
            ind=np.where(leaf,ind,np.where(x[row,col]<=v[:,:,1],v[:,:,2],v[:,:,3])).astype(np.int32)
        raise ValueError("Tree traversal")

def shape(inside):
    h,w=inside.shape;mid=inside[round(.22*h):round(.78*h)]
    if not len(mid):return 0.
    # The upright is on the right. Both terminal strokes must extend left of it.
    stem=float(mid[:,round(.58*w):].any(1).mean());empty=float(1-mid[:,:max(1,round(.4*w))].mean())
    head=float(inside[:max(1,round(.2*h))].any(0).mean());foot=float(inside[round(.8*h):].any(0).mean())
    return round(min(stem,empty,head,foot),4)
def shapes(a,show=False):
    g=gray(a);height=len(g);_,m=cv2.threshold(g,0,255,cv2.THRESH_BINARY_INV+cv2.THRESH_OTSU)
    _,seg,bb,_=cv2.connectedComponentsWithStats(m,8);result=[]
    for i,(x,y,w,h,count) in enumerate(bb[1:].tolist(),1):
        if h<max(10,.38*height) or not .14<=w/h<=.64 or w<4:continue
        ink=seg[y:y+h,x:x+w]==i;left=shape(ink[:,::-1]);right=shape(ink)
        if max(left,right)<(.44 if show else .81):continue
        result.append(("[" if left>right else "]",x+w*.5,y,w,h,max(left,right)))
    return sorted(result,key=lambda q:q[1])

def patch_right(text,parts):
    # Only insert where the line itself has drawn a distinct square pair. No textual auto-balancing.
    if "[" not in text or text.count("[")<=text.count("]"):return text,[]
    seq=[q for _,stream in parts for q in stream];anchor=ling49.bind(seq,text);offset=0;edits=[]
    for im,stream in parts:
        if not any(c=="[" for c,_,_ in stream):offset+=len(stream);continue
        shapes_here=shapes(im);h=len(im)
        for left,right in zip(shapes_here,shapes_here[1:]):
            s,x,y,w,ht,p=left;c,z,t,v,dh,q=right
            if (s,c)!=("[","]") or not .76<ht/dh<1.28 or abs(y-t)>.22*ht or not .5<w/v<2:continue
            if not .58*ht<z-x<9*ht:continue
            a=[j for j,(ch,u,pr) in enumerate(stream) if ch=="[" and abs(u-x)<.34*ht and pr>.22]
            if len(a)!=1:continue
            start=a[0];key=anchor.get(offset+start)
            if key is None or text[key]!="[":continue
            if any(abs(u-z)<max(v*.55,dh*.216) for ch,u,pr in stream):continue
            if any(ch in "[]〔〕()（）【】" and abs(u-z)<.43*dh for ch,u,pr in stream):continue
            end=sum(u<z for ch,u,pr in stream)-1
            if not start<end<=start+13:continue
            last=anchor.get(offset+end);nxt=anchor.get(offset+end+1,len(text))
            if last is None or not key<last<nxt or text[last+1:nxt].strip():continue
            inner=text[key+1:last+1].strip()
            if not inner or any(ch in ling46.BRACKETS+"。、？！；：，" or ch in ling49.b.HSET for ch in inner):continue
            if text[nxt:nxt+1] and text[nxt] in ling46.RIGHT:continue
            if any(ch in ling46.RIGHT for ch in text[last+1:].split("[",1)[0]):continue
            edits.append((last+1,tuple(left),tuple(right)))
        offset+=len(stream)
    for k in sorted({a[0] for a in edits},reverse=True):text=text[:k]+"]"+text[k:]
    return text,edits

def invalid_marks(s):
    # A detached mark AFTER punctuation is suspect, not a mark on an IPA vowel.
    return [j for j,ch in enumerate(s) if j and ud.category(ch)=="Mn" and ud.category(s[j-1]).startswith("P")]
def confirmed_marks(text,parts,recs):
    targets=set(invalid_marks(text));out=[]
    if not targets or len(parts)!=1:return out
    piece,seq=parts[0];anchor=ling49.bind(seq,text);height=len(piece)
    for j,(ch,u,pr) in enumerate(seq):
        pos=anchor.get(j)
        if pos not in targets or text[pos]!=ch:continue
        for ident,box,p in recs:
            x,y,w,h,area=box
            if p>=.8 and area<=.005*height**2 and max(w,h)<=.095*height and abs(x+w/2-u)<.18*height and y+h<.46*height:
                out.append((pos,ident,box,p))
    return out
def whiten(a,seg,ids):
    g=gray(a);out=a.copy();m=np.isin(seg,ids).astype(np.uint8);edge=cv2.dilate(m,np.ones((3,3),np.uint8));edge[(seg!=0)&(m==0)]=0
    out[edge!=0]=np.percentile(g,92);return out

class Guard54(Classifier):
    def __init__(self):
        super().__init__("forest54b.npz", 0.98)
        self.legacy = Classifier()

    def scan(self,images):
        info=[];features=[]
        for im in images:
            recs,seg=optical_features(gray(im));info.append((len(features),recs,seg));features.extend(f for j,b,f in recs)
        if not features:return [([],seg) for _,_,seg in info]
        v=np.asarray(features,np.float32);new=self.predict(v);old=self.legacy.predict(v[:,:25]);out=[]
        for start,recs,seg in info:
            out.append(([(j,box,float(new[start+i]),float(old[start+i])) for i,(j,box,f) in enumerate(recs)],seg))
        return out
def extra_proposal(raw,shadow):
    if not shadow or raw==shadow:return None
    # The shadow may be very different. Only a single unsupported combining mark may be dropped.
    # Reject changes to numbers, letters, tone symbols, spacing, precomposed vowels and their decompositions.
    edits=[(op,i,j,k,l) for op,i,j,k,l in Lev.opcodes(raw,shadow) if op!="equal"]
    if len(edits)!=1:return None
    op,i,j,k,l=edits[0]
    if op!="delete" or j!=i+1 or ud.category(raw[i])!="Mn":return None
    if i and (raw[i-1].isalpha() and raw[i-1] not in ling49.b.HSET or ud.category(raw[i-1]).startswith("M")):return None
    if i and raw[i-1].isspace() and raw[:i].strip() and raw[:i].strip()[-1].isalpha():return None
    if i and ud.normalize("NFC",raw[i-1:i+1])!=raw[i-1:i+1]:return None
    if j<len(raw) and ud.category(raw[j]).startswith("M"):return None
    return i
def select54(model,im,base,info):
    recs,seg=info;chosen=[];small=[]
    for j,box,y,z in recs:
        x,t,w,h,n=box;H=len(im)
        if y>=model.cut and z>=.90 and n<=H*H*.012:chosen.append(j)
        if invalid_marks(base) and max(y,z)>=.8 and n<=.005*H**2 and max(w,h)<=.095*H and t+h<.46*H:small.append(j)
    ids=set(chosen+small);votes=[(box,y,z) for j,box,y,z in recs if j in ids]
    return (whiten(im,seg,list(ids)) if ids else None),votes
def adjudicate(base,paired,shadow,votes):
    if not shadow or shadow==base:return paired,[]
    # Never use alternate letters, tone values, punctuation or a whole re-read line.
    if paired!=base:return paired,[]
    pos=extra_proposal(base,shadow)
    if pos is not None and len(votes)==1 and min(votes[0][1:])>=.96:return shadow,[(pos,ord(base[pos]))]
    return paired,[]

def confirm_punctuation(base, paired, parts, image, recs, seg, legacy_cut, second_pass):
    if len(parts) != 1 or parts[0][0].shape != image.shape:
        return None
    checks = confirmed_marks(base, parts, recs)
    if not checks:
        return None
    ids = {j for j, _, p in recs if p >= legacy_cut} | {j for _, j, _, _ in checks}
    clean = second_pass([whiten(image, seg, list(ids))])[0]
    if clean == base:
        return None
    for pos, _, _, _ in checks:
        ch = base[pos]
        if clean.count(ch) >= base.count(ch) or base.count(ch) != 1:
            continue
        keys = [k for k in invalid_marks(paired) if paired[k] == ch]
        if len(keys) != 1:
            continue
        end = base[pos+1:pos+3]
        left = base[max(0, pos-3):pos-1]
        prefixes = tuple(left + c for c in "，。、；：！？,.!?:;")
        if end and any(clean[u:u+len(end)] == end and clean[:u].endswith(prefixes) for u in range(len(clean))):
            k = keys[0]
            return paired[:k] + paired[k+1:]
    return None


class Reader51(ling49.Reader49):
    """Run the optical path once; second passes bypass this review layer."""
    def __init__(self, base, sessions, assets):
        self.guard = Guard54()
        super().__init__(base, sessions, assets)

    def _baseline(self, images, groups):
        raw, paths = ling49.get_paths(self.base, images, groups)
        marks = self.optical.scan([p for parts in paths for p, _ in parts])
        result, off = [], 0
        for text, parts in zip(raw, paths, strict=True):
            prior = ling49.restore(text, parts, marks[off:off+len(parts)])
            off += len(parts)
            result.append(ling49.correct(prior, parts, ling49.bind)[0])
        return result, paths

    def _review(self, images, base, paths):
        result = list(base)
        # R2 only adds a supported ] or removes a detached combining mark.
        candidates = []
        for i, (text, parts) in enumerate(zip(base, paths, strict=True)):
            if not parts or not text:
                continue
            if text.count("[") > text.count("]"):
                result[i] = patch_right(text, parts)[0]
            if any(ud.category(c) == "Mn" for c in text):
                candidates.append(i)
        plain = super().recognize
        for offset in range(0, len(candidates), 32):
            ids = candidates[offset:offset+32]
            imgs = [bgr(images[i]) for i in ids]
            pending, records = [], []
            for i, im, info in zip(ids, imgs, self.guard.scan(imgs), strict=True):
                text = base[i]
                if invalid_marks(text):
                    recs, seg = info
                    old = [(j, box, p) for j, box, _, p in recs]
                    fixed = confirm_punctuation(text, result[i], paths[i], im, old, seg, self.guard.legacy.cut, plain)
                    if fixed is not None:
                        result[i] = fixed
                        continue
                if result[i] != text:
                    continue
                probe, votes = select54(self.guard, im, text, info)
                if probe is not None and len(votes) == 1 and min(votes[0][1:]) >= .96:
                    pending.append(probe)
                    records.append((i, votes))
            if pending:
                for (i, votes), alt in zip(records, plain(pending), strict=True):
                    text = base[i]
                    result[i] = adjudicate(text, text, alt, votes)[0]
        return result

    def recognize(self, images):
        if self.base is None:
            raise RuntimeError("Ling51 已经关闭")
        if not len(images):
            return []
        try:
            base, paths = self._baseline(images, self.groups)
        except Exception as exc:
            if self.groups is None:
                raise
            self.groups.close()
            self.groups = None
            self.cfg["dynamic_width"] = False
            self.cfg["device_note"] = "动态宽度失败，已回到原始行宽"
            warnings.warn(f"{self.cfg['device_note']}：{exc}")
            base, paths = self._baseline(images, None)
        try:
            return self._review(images, base, paths)
        except Exception as exc:
            self.cfg["review_fallbacks"] += 1
            warnings.warn(f"Ling51 局部复核失败，本批保留原识别：{exc}")
            return base

    def close(self):
        super().close()
        self.guard = None
