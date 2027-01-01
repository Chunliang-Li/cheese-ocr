"""Conservative image-only Mandarin tone suggestions (CPU, detached marks only)."""
from functools import lru_cache
from pathlib import Path
import re
import unicodedata as ud

import cv2
import numpy as np


_TONES = "̄́̌̀"
_HEADER = re.compile(r"(?:(?:现代|現代)?普通[话話](?:拼音)?|(?:汉语|漢語)?拼音)")
_HAN = re.compile(r"[㐀-鿿]{1,3}")
_SYLLABLE = re.compile(
    r"(?:[bpmfdtnlgkhjqxrywzcs]|[zcs]h)?"
    r"(?:a[ion]?|ang|e[in]?|eng|er|ou?|ong|i(?:a[on]?|ang|e|n|ng|ong|u)?|u(?:a[in]?|ang|e|i|n|o)?)"
)


def _parse(text):
    # Accept at most one existing tone, already on the orthographic nucleus.
    # Non-tone diacritics (including tilde and diaeresis) are never rewritten.
    raw = ud.normalize("NFD", text)
    base = "".join(c for c in raw if c not in _TONES)
    if not _SYLLABLE.fullmatch(base) or len(raw) > len(base) + 1:
        return None
    pos = next((base.index(v) for v in ("a", "e", "ou") if v in base), None)
    if pos is None:
        pos = max(base.rfind(v) for v in "iou")
    old = raw[pos + 1] if len(raw) > len(base) else ""
    if raw != base[:pos + 1] + old + base[pos + 1:] or (old and old not in _TONES):
        return None
    return base, pos, old


def _rows(ocr):
    data = []
    for i, (box, text) in enumerate(zip(ocr["rec_boxes"], ocr["rec_texts"])):
        x, y, r, b = map(int, box)
        if r > x and b > y and isinstance(text, str):
            data.append(((x+r)/2, (y+b)/2, b-y, r-x, i, text))
    han = [row for row in data if _HAN.fullmatch(row[-1])]
    for hx, hy, hh, hw, _, label in data:
        if not _HEADER.fullmatch("".join(label.split())):
            continue
        radius = max(.51*hw, .83*hh)
        if any(abs(cx-hx) < radius and 0 < hy-cy < 2.2*hh
               and re.search("方言|音标|音標|IPA", t, re.I) for cx, cy, *_, t in data):
            continue
        col = sorted((row for row in data if row[1] > hy + .55*hh
                      and abs(row[0]-hx) < radius), key=lambda row: row[1])
        group = []
        prev_y, prev_h = hy, hh
        for cx, cy, h, w, i, text in col:
            if not (.58*min(prev_h, h) < cy-prev_y < 2.85*max(prev_h,h)
                    and .45*hh < h < 1.8*hh and w <= 4.8*h):
                break
            # Do not let an uncertain accented row break a valid column; it
            # may support layout only, not a change to that row.
            stripped = "".join(c for c in ud.normalize("NFD", text) if not ud.combining(c))
            if not _SYLLABLE.fullmatch(stripped):
                break
            adjacent = [(abs(ax-cx), ax) for ax, ay, ah, aw, *_ in han
                        if abs(ay-cy) < .42*min(h, ah) and .55*h < ah < 1.8*h
                        and (w+aw)/2 < abs(ax-cx) < 10*h]
            if not adjacent:
                break
            ax = min(adjacent)[1]
            if group and (abs(group[0][0]-cx) > .85*h or abs(group[0][1]-ax) > .75*h):
                break
            group.append((cx, ax, i))
            prev_y, prev_h = cy, h
        if len(group) >= 3:
            yield from (i for _, _, i in group)


def _signature(mark):
    h, w = mark.shape
    n = max(w, h)
    square = np.zeros((n, n), np.float32)
    y, x = (n-h)//2, (n-w)//2
    square[y:y+h, x:x+w] = mark / max(float(mark.max()), .01)
    # Embed both the aspect ratio and ink distribution; soft edges reduce
    # sensitivity to one-pixel shifts in small scanned accents.
    square = cv2.resize(square, (12,12), interpolation=cv2.INTER_LINEAR)
    square = cv2.GaussianBlur(square, (3,3), .7)
    return (square / max(float(np.linalg.norm(square)), 1e-5)).ravel()


def _extract(ink, base, pos, level):
    _, labels, stats, _ = cv2.connectedComponentsWithStats((ink >= level).astype(np.uint8))
    parts = [(j, *map(int, s)) for j, s in enumerate(stats[1:], 1)]
    if not parts or len(parts) > 24:
        return None
    tallest = max(c[4] for c in parts)
    bodies = sorted((c for c in parts if c[4] >= .50*tallest and c[5] >= .038*tallest**2),
                    key=lambda c: c[1] + c[3]/2)
    if len(bodies) != len(base):
        return None
    _, bx, by, bw, bh, _ = bodies[pos]
    if bh < 9 or not .16*bh <= bw <= 1.55*bh:
        return None
    if any(abs(y+h-by-bh) > .5*bh for _, x, y, w, h, a in bodies):
        return None
    above = [c for c in parts if c[2]+c[4] <= by and by-c[2] <= .95*bh
             and abs(c[1]+c[3]/2 - bx-bw/2) < .46*bh]
    if len(above) != 1:
        return None
    label, x, y, w, h, area = above[0]
    if (abs(x+w/2-bx-bw/2) > .31*bh or by-y-h > .39*bh
            or area < max(4, .016*bh**2) or w > .98*bh or h > .66*bh
            or max(w,h) < .24*bh or min(w,h) < 1):
        return None
    if x < 1 or y < 1 or x+w >= ink.shape[1]:
        return None
    region = labels[y:y+h, x:x+w] == label
    return ink[y:y+h, x:x+w] * region


@lru_cache(maxsize=1)
def _bank():
    with np.load(Path(__file__).with_suffix(".npz"), allow_pickle=False) as data:
        return data["features"].astype(np.float32), data["classes"]


def _guess(mark):
    h, w = mark.shape
    bank, targets = _bank()
    sims = np.einsum("ij,j->i", bank, _signature(mark))
    top = np.argpartition(sims, -7)[-7:]
    cls = int(targets[top[0]])
    score = float(sims[top].mean())
    if not cls or score < .921 or np.any(targets[top] != cls):
        return None
    # A smeared tilde can look almost as horizontal as a macron.
    if sims[top].max() - sims[targets != cls].max() < .02:
        return None
    yy, xx = np.nonzero(mark)
    if cls == 1:
        if w < max(5, 2.6*h):
            return None
    elif cls == 3:
        if w < 5 or h < 3:
            return None
        center = yy[(xx >= .35*w) & (xx <= .65*w)]
        if not center.size or center.mean() - max(yy[xx < .28*w].mean(), yy[xx >= .72*w].mean()) < .16*h:
            return None
    else:
        if min(h,w) < 2 or h < 3:
            return None
        corr = float(np.corrcoef(yy, xx)[0,1])
        if (corr if cls == 4 else -corr) < .34:
            return None
    return cls, min(score, 1.)


def _tone(gray, base, pos):
    # Oblique dots and genuine accents on narrow i are hard to distinguish.
    if base[pos] == "i":
        return None
    white, black = np.percentile(gray, [88,1])
    if white-black < 65:
        return None
    ink = np.clip((white-gray.astype(np.float32))/(white-black),0,1)
    evidence = []
    for level in (.42, .51, .60):
        mark = _extract(ink, base, pos, level)
        if mark is not None:
            guess = _guess(mark)
            if guess is not None:
                evidence.append(guess)
    if len(evidence) >= 2 and len({e[0] for e in evidence}) == 1:
        return _TONES[evidence[0][0]-1], min(e[1] for e in evidence)
    return None


def propose(image, ocr, reader=None):
    """Return proposals only. Scores are shape similarities, not probabilities."""
    out = []
    if image is None or not isinstance(ocr, dict) or not {"rec_boxes","rec_texts"} <= ocr.keys():
        return out
    for i in sorted(set(_rows(ocr))):
        old = ocr["rec_texts"][i]
        parsed = _parse(old)
        if parsed is None:
            continue
        base, pos, previous = parsed
        x, y, r, b = map(int, ocr["rec_boxes"][i])
        if not (0 <= x < r <= image.shape[1] and 0 <= y < b <= image.shape[0] and 12 <= b-y <= 512):
            continue
        gray = cv2.cvtColor(image[y:b,x:r], cv2.COLOR_BGR2GRAY)
        try:
            tone = _tone(gray, base, pos)
        except (OSError, KeyError, ValueError):
            # Missing/invalid optional model is not a reason to interrupt OCR.
            return []
        if tone and tone[0] != previous:
            new = base[:pos+1] + tone[0] + base[pos+1:]
            if not previous or previous not in old:
                new = ud.normalize("NFC", new)
            out.append(dict(i=i, old=old, new=new, score=tone[1]))
    return out
