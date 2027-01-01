"""Ruled matrix detection and reading. Only the image, boxes and predicted text are used."""

from bisect import bisect_right
from collections import defaultdict
import cv2
import numpy as np
from .body import HAN, RULES, ink32
from .kernels import run_prob, embed, search
CLASSES = RULES['marks']
CUT = RULES['cut']

def spans(mask):
    x=np.flatnonzero(np.diff(np.r_[False,mask,False].astype(np.int8)))
    return [(int(a),int(b)) for a,b in x.reshape(-1,2)]

def rules(b,vertical=False):
    if vertical:b=b.T.copy()
    h,w=b.shape;step=max(36,w//12);bridge=max(3,round(w/240))
    closed=cv2.morphologyEx(b,cv2.MORPH_CLOSE,np.ones((1,bridge),np.uint8))
    m=cv2.morphologyEx(closed,cv2.MORPH_OPEN,np.ones((1,step),np.uint8));hits=m.sum(1);out=[]
    for a,z in spans(hits>w*.16):
        xs=np.nonzero(m[a:z].any(0))[0];left=int(xs[0]);right=int(xs[-1]);at=(a+z-1)//2
        if len(xs)>.2*w and z-a<=max(12,h//60):out.append((at,left,right))
    return out

def grid(g):
    if g is None or min(g.shape)<180:return
    b=(g<180).astype(np.uint8);v=rules(b,True);h=rules(b)
    if len(h)<5 or len(v)<4:return
    # Reject page rules and short partial header partitions: require several real intersections.
    h=[q for q in h if sum(q[1]-4<=x<=q[2]+4 and u-4<=q[0]<=d+4 for x,u,d in v)>=4]
    if len(h)<5:return
    typical=np.percentile([r-l for y,l,r in h],80);h=[q for q in h if q[2]-q[1]>.69*typical]
    if len(h)<5:return
    top,bot=h[0][0],h[-1][0];lx=min(l for _,l,r in h);rx=max(r for _,l,r in h)
    xs=[x for x,u,d in v if lx-4<=x<=rx+4 and min(bot,d)-max(top,u)>.35*(bot-top)]
    if len(xs)<4 or min(np.diff([q[0] for q in h]))<7:return
    return h,xs,lx,rx

def segments(crop):
    # Only split a tall stack when distinct, near-square ink clusters and regular gaps agree.
    h,w=crop.shape;b=(crop<174).astype(np.uint8);n,idx,stats,_=cv2.connectedComponentsWithStats(b)
    keep=stats[:,4]>=max(3,w*.09);keep[0]=False;b=keep[idx];span=spans(b.any(1));boxes=[]
    for a,z in span:
        if boxes and a-boxes[-1][1]<=max(1,round(w*.065)):boxes[-1][1]=z
        else:boxes.append([a,z])
    boxes=[(a,z) for a,z in boxes if z-a>=.23*w]
    if not 2<=len(boxes)<=12:return []
    centers=np.array([(a+z)/2 for a,z in boxes]);pitch=np.diff(centers);median=float(np.median(pitch))
    if not .48*w<=median<=1.55*w or max(pitch)>1.42*min(pitch):return []
    result=[]
    for a,z in boxes:
        xx=np.nonzero(b[a:z].any(0))[0];width=int(xx[-1]-xx[0]+1)
        if not .33*median<=z-a<=1.16*median or not .33*median<=width<=1.28*median:return []
        result.append(ink32(crop[max(0,a-1):z+1]))
    return result

class TableReader:
    def __init__(self,nets):
        self.cell=nets['cell']
        self.han=nets['han']
        self.bank=nets['index']

    def vertical(self,tiles):
        if not tiles:return "",[]
        val,ix=search(embed(self.han,np.stack(tiles)),self.bank,12);allv=[]
        for scores,ids in zip(val,ix,strict=True):
            alt=next((k for k in range(1,len(ids)) if ids[k]!=ids[0]),None)
            if alt is None:return "",[]
            allv.append([HAN[int(ids[0])],round(float(scores[0]),5),round(float(scores[0]-scores[alt]),5),HAN[int(ids[alt])]])
        if any(s<.53 or gap<.032 for ch,s,gap,alt in allv):return "",allv
        return "".join(q[0] for q in allv),allv

    def infer(self,image,boxes,text,*,rotated=False):
        assert len(boxes)==len(text) and all(isinstance(s,str) for s in text)
        orig=list(text);order=list(range(len(boxes)));unchanged=dict(order=order,marks=orig,final=orig,active=False,changed=[],glyphs=[],stacks=[])
        if image is None or len(boxes)<8:return unchanged
        g=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY) if image.ndim==3 else image;info=grid(g)
        if not info:return unchanged
        hs,xs,left,right=info;ys=[t[0] for t in hs];pos={};small=[];tall=[];images=[]
        for i,(l,u,r,d) in enumerate(boxes):
            x=(l+r)/2;y=(u+d)/2;w=r-l;h=d-u
            if not (left<x<right and ys[0]<y<ys[-1] and min(w,h)>5):continue
            row=bisect_right(ys,y)-1;col=bisect_right(xs,x);vertical=h>=2.1*w
            if vertical:
                # A row-spanning label belongs to the first row delimited at its own x.
                while row and not hs[row][1]-3<=x<=hs[row][2]+3:row-=1
                if rotated or len(orig[i].strip())<=1:tall.append(i)
            if .56<=w/h<=1.54 and len(orig[i].strip())<=1 and h<.91*(ys[row+1]-ys[row]):
                small.append(i);images.append(ink32(g[u:d,l:r]))
            pos[i]=(row,col,y,x,vertical)
        if len(images)<5:return unchanged
        prob=run_prob(self.cell,np.stack(images));hits={};glyphs=[]
        for i,probs in zip(small,prob,strict=True):
            k=int(probs.argmax());p=float(probs[k]);glyphs.append([i,CLASSES[k],round(p,6)])
            if k<2 and p>=CUT:hits[i]=CLASSES[k]
        if len(hits)<5 or len({pos[i][1] for i in hits})<2 or len({pos[i][0] for i in hits})<3:return unchanged
        marks=orig.copy();stacks=[]
        for i,ch in hits.items():
            if orig[i].strip() in ("","井","十","#","+"):marks[i]=ch
        final=marks.copy()
        for i in tall:
            l,u,r,d=boxes[i];value,evid=self.vertical(segments(g[u:d,l:r]));stacks.append([i,value,evid])
            # The CPU cropper turns tall boxes sideways. A horizontal multi-letter
            # reading can only be replaced if every upright glyph is confident.
            if value and (len(orig[i].strip())<=1 or min(v[1] for v in evid)>=.8):
                final[i]=value
        # Align line stacks by row centre. Horizontal multi-line headers retain the detector order.
        rows=defaultdict(lambda:defaultdict(list));first=min(pos[i][0] for i in hits)
        for i,(row,col,cy,cx,is_stack) in pos.items():
            if row>=first:rows[row][col].append(i)
        result=[];touched=[]
        for row,cols in sorted(rows.items()):
            depth=max(map(len,cols.values()));items=[]
            for col,group in sorted(cols.items()):
                for j,i in enumerate(sorted(group,key=lambda k:pos[k][2:4])):
                    rank=0 if pos[i][-1] else (depth-len(group))//2+j
                    items.append((rank,col,pos[i][3],i));touched.append(i)
            result.extend(t[-1] for t in sorted(items))
        for slot,i in zip(sorted(touched),result,strict=True):order[slot]=i
        assert sorted(order)==list(range(len(orig)))
        return dict(order=order,marks=marks,final=final,active=True,changed=[i for i in order if orig[i]!=final[i]],glyphs=glyphs,stacks=stacks,grid=[hs,xs])
