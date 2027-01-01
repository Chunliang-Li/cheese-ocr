"""Conservative three-stroke repair. Read-only inputs, local Reader51 crops only."""
from collections import defaultdict
import unicodedata as ud

import cv2
import numpy as np


_BARS = "|/｜／"


def _han(c):
    return "\u3400" <= c <= "\u4dbf" or "\u4e00" <= c <= "\u9fff"


def _triples(image, box):
    # Independent tall strokes: hooked left, shorter middle, straight right.
    x, y, r, b = map(int, box)
    h = b - y
    if h < 16 or r - x < 3 * h:
        return
    x, y = max(0, x - h // 8), max(0, y - h // 8)
    patch = image[y:b + h // 8, x:r + h // 8]
    if not patch.size:
        return
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    slim = sorted((u, v, w, t, area, i) for i, (u, v, w, t, area) in enumerate(stats.tolist())
                  if i and .45*h < t < 1.18*h and w < .42*h)
    for left, mid, right in zip(slim, slim[1:], slim[2:]):
        l, ly, lw, lh, la, _ = left
        m, my, mw, mh, ma, _ = mid
        z, ty, rw, ht, ra, _ = right
        end = z + rw
        if not (.73*h < ht and .74*ht < end-l < 1.09*ht and
                .88*ht < lh < 1.08*ht and abs(ly-ty) < .10*ht and
                .58*ht < mh < .84*ht and .02*ht < my-ty < .22*ht and
                .19*ht < lw < .39*ht and max(mw, rw) < .22*ht and
                .37*ht < m-l < .59*ht and .21*ht < z-m < .44*ht and
                min(m-l-lw, z-m-mw) > .07*ht):
            continue
        thickness = (la/lh, ma/mh, ra/ht)
        if min(thickness) < .045*ht or max(thickness) > min(thickness)*1.7:
            continue
        if np.count_nonzero(mask[:, l:end]) > la+ma+ra + .02*ht*ht:
            continue
        def bend(stroke):
            u, v, w, t, _, label = stroke
            yy, xx = np.where(labels[v:v+t, u:u+w] == label)
            return xx[yy < .3*t].mean() - xx[yy >= .8*t].mean()
        if bend(left) > .075*ht and max(abs(bend(mid)), abs(bend(right))) < .065*ht:
            yield x+l, x+end, y+ty, ht


def _slots(s, box, shape):
    # Check relative advance (half-width numbers, full-width ideographs).
    l, r, _, h = shape
    pos = ((l+r)/2 - box[0]) / (box[2] - box[0])
    widths = [1 if c in _BARS or ord(c) > 255 else .5 for c in s]
    n, total, start = len(s), sum(widths), 0
    for j, c in enumerate(s):
        k = j + int(c in _BARS)
        em = total + (k == j)
        error = abs(pos*em - (start+.5))
        start += widths[j]
        if error > .68 or k == n or not _han(s[k]):
            continue
        if j == 0:
            if k == j or l-box[0] > .4*h:
                continue
        elif not _han(s[j-1]):
            continue
        yield j, k


def _crops(image, shape, j, k, n, retry):
    left, right, top, h = shape
    pitch, space, pad = round(1.15*h), round(.1*h), round(.2*h)
    # Prefer the longest matching context. Only widen the three components.
    windows = [(min(3, j), min(3, n-k))]
    if retry:
        windows = [(a,b) for a,b in ((1, 3), (3, 1)) if (a,b) not in windows]
    for a, b in windows:
        if j < a or n-k < b or a+b < 3 or (j == k and not a*b):
            continue
        x, r = max(0, left-a*pitch-space), right+b*pitch+space
        patch = image[max(0,top-pad):top+h+pad, x:r]
        for width in sorted({max(2, round(h*ratio)) for ratio in (.075, .1)}):
            tile = patch.copy()
            sl = tile[:, max(0,left-x-space//2):right-x+space//2]
            kernel = np.ones((1, width), np.uint8)
            sl[:] = cv2.erode(sl, kernel)
            yield a, b, tile


def propose(image, ocr, reader):
    """Return original-index proposals without mutating image or OCR."""
    work = []
    for i, (old, box) in enumerate(zip(ocr["rec_texts"], ocr["rec_boxes"])):
        offsets = [j for j, ch in enumerate(old) if not ch.isspace()]
        s = "".join(old[j] for j in offsets)
        if sum(map(_han, s)) < 4 or any((c.isalpha() and not _han(c)) or
                                        ud.category(c).startswith("M") or c in "[]ˈˌː" for c in s):
            continue
        for shape in _triples(image, box):
            slots = list(_slots(s, box, shape))
            if len(slots) != 1:
                continue
            j, k = slots[0]
            work.append((i, offsets, j, k, shape, s))
            if len(work) > 48:
                return []  # Pathological page; fail closed.
    votes = defaultdict(list)
    for retry in (False, True):
        crops, keys = [], []
        for idx, (_, _, j, k, shape, s) in enumerate(work):
            if len(votes[idx]) >= 2:
                continue
            for a, b, tile in _crops(image, shape, j, k, len(s), retry):
                keys.append((idx, s[j-a:j], s[k:k+b]))
                crops.append(tile)
        for start in range(0, len(crops), 32):
            batch = reader.recognize(crops[start:start+32])
            for (idx, pre, post), text in zip(keys[start:start+32], batch):
                t = "".join(text.split())
                if len(t) == len(pre)+1+len(post) and t.startswith(pre) and t.endswith(post):
                    c = t[len(pre)]
                    if _han(c):
                        votes[idx].append(c)
    edits = defaultdict(list)
    for idx, chars in votes.items():
        if len(chars) < 2 or len(set(chars)) != 1:
            continue
        i, offsets, j, k, shape, s = work[idx]
        if j == k and chars[0] in s[j-1:j+1]:
            continue
        start = offsets[j-1]+1 if j else offsets[j]
        reason = f"三笔独立、左弯中短右直 x={shape[0]} h={shape[3]}，邻字一致复读 {chars[0]} ×{len(chars)}"
        edits[i].append((start, offsets[k], chars[0], reason))
    result = []
    for i, changes in sorted(edits.items()):
        old = new = ocr["rec_texts"][i]
        if len({a for a, *_ in changes}) != len(changes):
            continue
        for a, b, c, _ in sorted(changes, reverse=True):
            new = new[:a] + c + new[b:]
        result.append(dict(i=i, old=old, new=new, reason="；".join(t[3] for t in changes)))
    return result
