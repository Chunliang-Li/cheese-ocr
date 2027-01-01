"""Ling47 symbol recognition and Ling48 aspiration correction on the Ling49 optical path."""
import json
import warnings
from copy import copy
import cv2
import numpy as np
from rapidfuzz.distance import Levenshtein as Lev
from ling45 import body as b
from . import ink47
from .ink47 import dark, runs
from .aspiration48 import candidates, components, single
from .groups49 import WidthGroups


def get_paths(reader,images,groups):
    """Record optical paths without rerunning recognition or mutating any files."""
    reader = copy(reader)
    reader.vis = vis = copy(reader.vis)
    if groups is not None:
        vis.readpieces = groups.readpieces
    paths=[];forward=vis.forward
    def capture(batch):
        data=forward(batch)
        for im,parts in zip(batch,data,strict=True):
            q=[]
            for piece,part in zip(b.pieces(im),parts,strict=True):
                h,w=piece.shape[:2];f=w/part["w"]
                q.append((piece,[(c,round(x*f,2),p) for c,x,p in part["v"] if c.strip()]))
            paths.append(q)
        return data
    valid=[i for i,im in enumerate(images) if im is not None and min(im.shape[:2])>1]
    vis.forward=capture
    try:out=reader.recognize(images)
    finally:del vis.forward
    aligned=[[] for _ in images]
    for i,ps in zip(valid,paths,strict=True):aligned[i]=ps
    return out,aligned

def bind(seq, text):
    """Align optical character centres with the unchanged full decoder, omitting whitespace."""
    xs=[i for i,c in enumerate(text) if c.strip()]
    a="".join(c for c,_,_ in seq);out="".join(text[i] for i in xs)
    anchor={}
    for op,i,j,k,l in Lev.opcodes(a,out):
        if op in ("replace","equal") and j-i==l-k:
            for offset in range(j-i):anchor[i+offset]=xs[k+offset]
    return anchor


def restore(text,pieces,hits):
    if not any(hits):return text
    seq=[token for im,stream in pieces for token in stream]
    anchor=bind(seq,text);offset=0;edits=[]
    for (im,stream),markers in zip(pieces,hits,strict=True):
        if markers:
            mask=ink47.dark(im)[1];total=cv2.countNonZero(mask)
        for (x,y,r,d),p in markers:
            c=.5*(x+r);half=.5*(r-x)
            if len(markers)==len(pieces)==1 and cv2.countNonZero(mask[y:d,x:r])>=.955*total:
                return "≠"
            around=[(abs(u-c),k+offset) for k,(ch,u,s) in enumerate(stream) if x<=u<r]
            inside=sorted(anchor[k] for delta,k in around if k in anchor)
            if inside:
                # Do not consume a neighbouring token on the edge of a wide symbol.
                nearest=min((delta,anchor[k]) for delta,k in around if k in anchor)[1]
                strong=[anchor[k] for delta,k in around if k in anchor and delta<.79*half]
                left,right=min(strong+[nearest]),max(strong+[nearest])
                if right-left<=2:edits.append((left,right+1))
            else:
                split=offset+sum(u<c for ch,u,s in stream)
                before=max([j for k,j in anchor.items() if k<split]+[-1])
                after=min([j for k,j in anchor.items() if k>=split]+[len(text)])
                gap=text[before+1:after]
                if "≠" in gap:continue
                if len(gap.strip())==1:edits.append((before+1,after))
                elif not gap.strip():edits.append((after,after))
        offset+=len(stream)
    for start,end in sorted(set(edits),reverse=True):
        text=text[:start]+"≠"+text[end:]
    return text


class Optical:
    def __init__(self, ort, assets):
        root = assets / "ling49"
        spec = json.loads((root / "cpu.json").read_bytes())
        model = root / "symbol.onnx"
        options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
        options.add_session_config_entry("session.intra_op.allow_spinning","0")
        self.cnn=ort.InferenceSession(str(model),sess_options=options,providers=["CPUExecutionProvider"])
        if self.cnn.get_modelmeta().custom_metadata_map["source_sha256"]!=spec["source"]:
            raise ValueError("符号权重来源不符。")
        self.threshold=spec["threshold"];self.model=spec["weights"]
    def scan(self,images):
        pool=[];links=[];hits=[[] for _ in images]
        def flush():
            prob,=self.cnn.run(None,{"img":np.asarray(pool,np.float32)})
            for (row,box),p in zip(links,prob[:,1],strict=True):
                if p>=self.threshold:hits[row].append((box,float(p)))
            pool.clear();links.clear()
        for i,im in enumerate(images):
            for box,a in ink47.proposals(im):
                links.append((i,box));pool.append(a)
                if len(pool)==256:flush()
        if pool:flush()
        return [ink47.filter_hits(items,self.threshold) for items in hits]


def independent(mask,box):
    x,y,r,d=box
    trim=(r-x)//6
    column=mask[:,x+trim:r-trim]
    own=cv2.countNonZero(column[y:d])
    outside=cv2.countNonZero(column)-own
    # Reject radicals with substantial attached ink above/below. Ignore side bearings.
    return own>0 and outside*2<=own

class Guarded(Optical):
    def scan(self,images):
        result=super().scan(images)
        for i,hits in enumerate(result):
            if hits:
                _,mask=dark(images[i])
                result[i]=[(b,p) for b,p in hits if independent(mask,b)]
        return result


def before_dotted(strokes, stream, j):
    """Treat a detached point as part of i/j only if its stem and a clear gutter agree."""
    if j+1 >= len(stream) or stream[j+1][0] not in ("i", "j"):
        return None
    gray, mask, boxes = strokes
    h, width = mask.shape
    x, ref = stream[j][1], stream[j+1][1]
    for u, y, a, d, ink in boxes:
        axis = u + .5*a
        if not (x+.12*h < axis and abs(axis-ref) < .15*h and a <= .27*h):
            continue
        if not (.23*h <= y <= .58*h and .23*h <= d <= .62*h and y+d >= .56*h):
            continue
        for l, t, w, height, area in boxes:
            center = l+.5*w
            if abs(center-axis) > .08*h or abs(center-ref) > .15*h or not (center > x+.11*h):
                continue
            if not (w <= .19*h and height <= .15*h and t+height < y and y-t <= .30*h):
                continue
            # Only cut in white space. Never mask half a connected quote.
            limit = min(l,u)
            for stop in range(limit-1, max(int(x),limit-int(.1*h)-2), -1):
                if cv2.countNonZero(mask[:round(.66*h),stop:stop+1]):
                    continue
                left = [b for b in boxes if b[0]+b[2] <= stop]
                box = single((gray[:,:stop],mask[:,:stop],left),stream,j)
                if box is None:
                    break
                p, q, r, b = box
                # A connected pair may be above the gutter. Require a slender, single stem.
                if height > .72*(b-q) or r-p > .71*(b-q):
                    break
                ink_rows = mask[q:b, p:r] > 0
                if ((ink_rows[:,1:] & ~ink_rows[:,:-1]).sum(axis=1) + ink_rows[:,0] > 1).sum() >= 2:
                    break
                if center - .5*(p+r) >= .16*h:
                    # An italic stem may lean left of its dot. Do not lose a quote
                    # stroke by cutting in the gap between the two arms.
                    if cv2.countNonZero(mask[:y, stop:l]):
                        return None
                    return box
                break
    return None


def split_mark(strokes, box):
    """Two comparably dark arms can be joined at the base. Ignore a pale shadow."""
    gray, mask, _ = strokes
    left, top, right, bottom = box
    if right-left < 3:
        return False
    white = cv2.minMaxLoc(gray)[1]
    separate = 0
    for y in range(top, bottom):
        segments = runs(mask[y, left:right] > 0)
        if len(segments) != 2:
            continue
        ink = [white - int(gray[y, left+a:left+b].min()) for a,b in segments]
        if min(ink) >= .70*max(ink):
            separate += 1
            if separate >= 2:
                return True
    return False


def correct(text, pieces, bind):
    indices = set(candidates(text))
    if not indices:
        return text, []
    seq = [token for im, stream in pieces for token in stream]
    anchor = bind(seq, text)
    result, edits = list(text), []
    offset = 0
    for k, (im, stream) in enumerate(pieces):
        strokes = None
        for j, (ch, x, prob) in enumerate(stream):
            i = anchor.get(offset+j)
            if i not in indices or ch != "“" or not j:
                continue
            if strokes is None:
                strokes = components(im)
            box = single(strokes, stream, j)
            if box is None:
                box = before_dotted(strokes, stream, j)
            if box is None:
                continue
            if split_mark(strokes, box):
                continue
            result[i] = "‘"
            edits.append(dict(index=i, piece=k, box=box))
        offset += len(stream)
    return "".join(result), edits


class Reader48(Guarded):
    def predict(self, reader, images, groups):
        raw, paths = get_paths(reader, images, groups)
        markers = self.scan([im for pieces in paths for im, stream in pieces])
        baseline, updated, edits = [], [], []
        offset = 0
        for text, pieces in zip(raw, paths, strict=True):
            old = restore(text, pieces, markers[offset:offset+len(pieces)])
            offset += len(pieces)
            new, changes = correct(old, pieces, bind)
            baseline.append(old)
            updated.append(new)
            edits.append(changes)
        return baseline, updated, edits


class Reader49:
    def __init__(self, base, sessions, assets):
        self.base = base
        self.cfg = base.cfg
        self.optical = Reader48(sessions, assets)
        self.groups = WidthGroups(base, sessions, assets)
        self.refine = base.refine
        self.align = base.align

    def recognize(self, images):
        if self.base is None:
            raise RuntimeError("Ling49 已经关闭")
        try:
            return self.optical.predict(self.base, images, self.groups)[1]
        except Exception as err:
            if self.groups is None:
                raise
            # Finish pending calls before retrying at the original width.
            self.groups.close()
            self.groups = None
            self.cfg["dynamic_width"] = False
            self.cfg["device_note"] = "动态宽度失败，已回到原始行宽"
            warnings.warn(f"{self.cfg['device_note']}：{err}")
            return self.optical.predict(self.base, images, None)[1]

    def isolated(self, image, ocr):
        boxes, texts = ocr["rec_boxes"], ocr["rec_texts"]
        net = self.optical
        # An isolated operator may never reach the line recognizer. Recover from the actual image.
        h,w=image.shape[:2]
        if len(boxes)<=1 and h<=320 and w<=2400 and not any("≠" in s for s in texts):
            markers=net.scan([image])[0]
            if len(markers)==1:
                (x,y,r,d),p=markers[0];mask=ink47.dark(image)[1]
                if cv2.countNonZero(mask[y:d,x:r])>=.955*cv2.countNonZero(mask):
                    return [[x,y,r,d]],["≠"]
            if markers:
                # A large left or right gap can truncate a detected equation. Only retry a single band.
                mask=ink47.dark(image)[1];ys=np.flatnonzero(mask.max(axis=1))
                if len(ys) and ys[-1]-ys[0]+1 <= 2.8*max(b[3]-b[1] for b,_ in markers):
                    new=self.recognize([image])
                    if new[0].count("≠")==len(markers):
                        x,y,dx,dy=cv2.boundingRect(mask)
                        return [[x,y,x+dx,y+dy]],new
        return None

    def close(self):
        if self.base is not None:
            if self.groups is not None:
                self.groups.close()
            self.base.close()
            self.base = self.groups = self.optical = None
            self.align = self.refine = None
