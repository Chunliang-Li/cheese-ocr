"""Local optical proposals. Inputs are pixels only. All rectangle ends are exclusive."""
import cv2
import numpy as np


def dark(gray):
    if gray.ndim == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    if cv2.countNonZero(mask) > mask.size * .62:
        return 255 - gray, 255 - mask
    return gray, mask


def runs(view):
    indices = np.flatnonzero(np.diff(np.r_[False, view, False].astype(np.int8)))
    return indices.reshape(-1, 2).tolist()


def iou(a, b):
    x0, y0, x1, y1 = a
    l, t, r, d = b
    m = max(0, min(x1, r) - max(x0, l)) * max(0, min(y1, d) - max(y0, t))
    return m / max(1, (x1-x0)*(y1-y0) + (r-l)*(d-t) - m)


def patch(gray, box):
    l, t, r, b = box
    w, h = r-l, b-t
    z = 255 - gray[t:b,l:r]
    lo = int(z.min()); hi = int(z.max())
    if hi - lo < 24:
        return np.zeros((2,32,32), np.uint8)
    z = cv2.normalize(z, None, 0, 255, cv2.NORM_MINMAX)
    s = 28. / max(w,h)
    sx, sy = max(1,round(w*s)), max(1,round(h*s))
    x, y = (32-sx)//2, (32-sy)//2
    a = np.zeros((2,32,32), np.uint8)
    a[0,y:y+sy,x:x+sx] = cv2.resize(z, (sx,sy), interpolation=cv2.INTER_AREA if s<1 else cv2.INTER_LINEAR)
    # The second plane includes nearby strokes. Reject pieces of Han and cropped hash marks.
    pad = max(1,round(.23*max(w,h)))
    ctx = gray[max(t-pad,0):b+pad,max(l-pad,0):r+pad]
    a[1] = cv2.resize(cv2.normalize(255-ctx,None,0,255,cv2.NORM_MINMAX), (32,32), interpolation=cv2.INTER_AREA)
    return a


def proposals(image):
    if image is None or min(image.shape[:2]) < 5:
        return
    gray, mask = dark(image)
    height, width = mask.shape
    # Full projected islands cover broken strokes; connected ink separates touching neighbours.
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    boxes = {}
    limit = max(5, round(.145*height)) if width>1.8*height else 5
    for x,y,w,h,n in stats[1:].tolist():
        if h>=limit and w>=5 and .46*h<=w<=2.25*h and .08*w*h<=n<=.90*w*h:
            boxes[x,y,x+w,y+h] = None
    for x,r in runs(mask.max(axis=0)>0):
        if not 5<=r-x<=2.25*height:
            continue
        ys = np.flatnonzero(mask[:,x:r].max(axis=1))
        if len(ys):
            y,b = int(ys[0]),int(ys[-1])+1
            h = b-y
            if h>=limit and .46*h<=r-x<=2.25*h:
                boxes[x,y,r,b] = None
    for box in boxes:
        x,y,r,b = box
        w,h = r-x,b-y
        z = mask[y:b,x:r]
        # A low-recall cutoff here is irreversible. Admit sloping and ink-spread bars too.
        hist = cv2.reduce(z, 1, cv2.REDUCE_SUM, dtype=cv2.CV_32S).ravel()
        spans = np.flatnonzero(hist >= 255*w*.47)
        if len(spans)<2 or spans[-1]-spans[0] < .13*h:
            continue
        yield box, patch(gray, box)


def filter_hits(candidates, threshold):
    hits = []
    for box,p in sorted(candidates, key=lambda a: -a[1]):
        if p>=threshold and not any(iou(box,b)>.25 for b,_ in hits):
            hits.append((box,p))
    return sorted(hits)
