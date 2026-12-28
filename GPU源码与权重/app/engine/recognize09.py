"""Shared image-only line processing for the private Kaggle runner."""
from collections import defaultdict
import math
import cv2
import numpy as np
from rapidfuzz.distance import Levenshtein as ED


def pieces(im):
    """Retain all pixels apart from a verified vertical gutter separating cells."""
    h, w = im.shape[:2]
    if w < 5*h:
        return [im]
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    level, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_OTSU | cv2.THRESH_BINARY)
    content = (gray < min(202, max(70, level + 15))).any(axis=0)
    xs = np.flatnonzero(content)
    if len(xs) < 2:
        return [im]
    cuts = np.flatnonzero(np.diff(xs) > 1.35*h)
    if not len(cuts):
        return [im]
    pad = max(2, round(.13*h))
    start = [0]+[max(0, int(xs[k+1])-pad) for k in cuts]
    end = [min(w, int(xs[k])+pad+1) for k in cuts]+[w]
    return [im[:,a:b].copy() for a,b in zip(start,end)]


def paper(im):
    """Normalize a weakly printed line and keep a consistent amount of context."""
    gray=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
    dark,light=np.percentile(gray,(1.,90.))
    if light-dark<25:return im
    a=np.clip((gray.astype('float32')-dark)*(235./(light-dark))+15.,0,255).astype('uint8')
    ys,xs=np.nonzero(a<150)
    if len(xs)<8:return im
    y0,y1,x0,x1=ys.min(),ys.max()+1,xs.min(),xs.max()+1
    h=y1-y0
    if h<8:return im
    # Keep diacritics and the whole ink extent. Never clip superscripts.
    area=a[max(0,y0-1):y1+1,max(0,x0-2):x1+2]
    edge=max(2,round(.16*h))
    area=cv2.copyMakeBorder(area,edge,edge,edge,edge,cv2.BORDER_CONSTANT,value=250)
    return cv2.cvtColor(area,cv2.COLOR_GRAY2BGR)


def gloss_cells(im):
    """Detect a repeated layout of square, separated characters, not IPA syllables.

    Collapse excess *image* gaps for recognition, but keep a map for restoring
    the intended separating spaces after exact CTC character-count agreement.
    """
    h,w=im.shape[:2]
    if w<3.3*h:return im,()
    gray=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
    t,_=cv2.threshold(gray,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)
    m=gray<max(65,min(204,t+12));ys,xs=np.nonzero(m)
    if len(ys)<10:return im,()
    height=int(ys.max()-ys.min()+1)
    if height<10:return im,()
    x=np.unique(xs)
    breaks=np.flatnonzero(np.diff(x)>.39*height)
    if len(breaks)<2:return im,()
    groups=np.split(x,breaks+1);counts=[];cells=[]
    for g in groups:
        a,b=int(g.min()),int(g.max())+1
        ratio=(b-a)/height
        local=np.flatnonzero(m[:,a:b].any(axis=1))
        if not len(local) or local[-1]-local[0]+1<.69*height or not .54<=ratio<=4.3:
            return im,()
        n=max(1,round((ratio+.11)/1.02))
        if abs(ratio-(1.02*n-.11))>.32:return im,()
        counts.append(n);cells.append(im[:,max(0,a-1):b+1])
    if counts.count(1)<2 or len(counts)<3 or sum(counts)>3*len(counts):return im,()
    gap=np.full((h,max(1,round(.09*height)),3),int(np.percentile(gray,90)),np.uint8)
    compact=np.hstack([gap]+[v for cell in cells for v in (cell,gap)])
    return compact,tuple(counts)


def spaced(text,counts):
    from score09 import han
    word=''.join(text.split())
    if not counts or len(word)!=sum(counts) or not all(han(c) for c in word):return text
    pos=0;words=[]
    for n in counts:
        words.append(word[pos:pos+n]);pos+=n
    return ' '.join(words)


def bucket(im, scale=1.):
    h,w = im.shape[:2]
    width = 48*w/h*scale
    return next((k for k in (320, 640, 960, 1280, 1600, 1920) if width <= k),1920)


def resized(im, width, scale=1.):
    h,w = im.shape[:2]
    true_w = min(width, max(1, math.ceil(48*w/h*scale)))
    out = np.zeros((3,48,width), dtype=np.float32)
    z=cv2.resize(im,(true_w,48),interpolation=cv2.INTER_LINEAR)
    out[:,:,:true_w] = z.transpose(2,0,1).astype('float32')/127.5-1.
    return out


def transform(im, rng):
    # Weakly simulate variable detector margins, old print, and resampling.
    if rng.random() < .28:
        top, bottom = rng.randint(0,4), rng.randint(0,4)
        im=cv2.copyMakeBorder(im,top,bottom,rng.randint(0,5),rng.randint(0,5),
                              cv2.BORDER_CONSTANT,value=(250,250,250))
    if rng.random() < .36:
        h,w=im.shape[:2]
        ratio=rng.uniform(.60,.96)
        im=cv2.resize(im,(max(2,int(w*ratio)),max(2,int(h*ratio))),interpolation=cv2.INTER_AREA)
    p = rng.random()
    if p < .09:
        im=cv2.erode(im, np.ones((1,2),np.uint8))
    elif p < .25:
        im=cv2.GaussianBlur(im,(3,3),rng.uniform(.28,.75))
    if rng.random()<.32:
        im=cv2.convertScaleAbs(im,alpha=rng.uniform(.76,1.04),beta=rng.uniform(0,19))
    return im


def voted(options):
    # CTC medoid. Neither score nor references enter decoding.
    if len(options) == 1:
        return options[0]
    return min(options,key=lambda pair:(sum(ED.distance(pair[0],x) for x,_ in options), -pair[1]))


def infer(model, cs, images, mode='adaptive'):
    import paddle
    from ocr_common import greedy_decode
    model.eval()
    groups = defaultdict(list)
    pieces_per_line = []
    opts = defaultdict(list)
    spacing={}
    for i,im in enumerate(images):
        if mode=='print':
            im=paper(im)
            small,spans=gloss_cells(im)
            if spans:
                spacing[i,0]=spans
                cells=[small]
            else:cells=pieces(im)
        else:cells = [im] if mode=='original' else pieces(im)
        pieces_per_line.append(len(cells))
        for j,cell in enumerate(cells):
            for scale in ((1., .88, 1.12) if mode=='vote' else (1.,)):
                width=960 if mode=='original' else max(960 if mode=='print' else 320,bucket(cell, scale))
                groups[width].append((i,j,cell,scale))
    with paddle.no_grad():
        for w, group in groups.items():
            n=max(2, 960*12//w)
            for pos in range(0,len(group),n):
                batch=group[pos:pos+n]
                data=np.stack([resized(im,w,s) for _,_,im,s in batch])
                probs=model(paddle.to_tensor(data))
                ids=paddle.argmax(probs, axis=2).numpy()
                conf=paddle.max(probs, axis=2).numpy()
                for (i,j,_,_), path, post in zip(batch,ids,conf,strict=True):
                    text=greedy_decode(path.tolist(), cs.characters)
                    if (i,j) in spacing:text=spaced(text,spacing[i,j])
                    mask=(path!=0) & (path!=np.r_[-1,path[:-1]])
                    score=float(post[mask].mean()) if mask.any() else 0.
                    opts[i,j].append((text,score))
                del probs
    return [' '.join(voted(opts[i,j])[0] for j in range(n)) for i,n in enumerate(pieces_per_line)]


def predict_pages(model,cs,detected,mode):
    ims=[line['image'] for p in detected.values() for line in p['lines']]
    preds=iter(infer(model,cs,ims,mode))
    out={}
    for key,p in detected.items():
        out[key]={'rotation':int(p['rotation']), 'lines':[next(preds) for _ in p['lines']],
                  'boxes':[[int(v) for v in x['box']] for x in p['lines']]}
    assert next(preds,None) is None
    return out
