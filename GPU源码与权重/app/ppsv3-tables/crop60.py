"""Optical repairs for scanned, mostly upright pages; no vocabulary or page ids."""
from collections import Counter
import unicodedata as ud

import cv2
import numpy as np

from ling45 import matrix
from static_front import crop_transform


def _han(c):
    return "㐀" <= c <= "䶿" or "一" <= c <= "鿿"


def _gray(image):
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def _pad(img, y, x):
    return cv2.copyMakeBorder(img, y, y, x, x, cv2.BORDER_CONSTANT, value=(255, 255, 255))


def _read(reader, views):
    values = reader.recognize(views)
    if len(views) != len(values) or any(not isinstance(s, str) for s in values):
        raise ValueError("复读结果和裁片不匹配")
    return [s.strip() for s in values]


def _upright_page(boxes, angles):
    w, h = (boxes[:, 2:] - boxes[:, :2]).T
    em = float(np.median(np.minimum(w, h)))
    long = (w >= 3.5*h) & (w >= 3*em) & (h >= .5*em)
    n = np.count_nonzero(long)
    if (em >= 14 and n >= 4 and 5*np.count_nonzero(long & np.asarray(angles, bool)) <= n
            and 3*np.count_nonzero(h >= 3.5*w) < n):
        return em


def _counters(ink):
    # A slash through a loop creates two diagonally offset enclosed white areas.
    _, _, stats, centres = cv2.connectedComponentsWithStats(np.pad((~ink).astype(np.uint8), 1, constant_values=1))
    ids = [i for i, (x, y, w, h, area) in enumerate(stats) if i and x and y and area >= 4]
    if len(ids) != 2:
        return False
    # Unlike a figure eight, the two cavities overlap vertically.
    bands = [(stats[i, 1], stats[i, 1]+stats[i, 3]) for i in ids]
    if min(b for a, b in bands) <= max(a for a, b in bands):
        return False
    top, bottom = sorted(centres[ids], key=lambda p: p[1])
    return bottom[0] - top[0] > 1 and bottom[1] - top[1] > 2


def _short(z, reader, em, cluster=False):
    """Read an isolated letter or compact group. Never flatten a stack or a detached accent."""
    h, w = z.shape[:2]
    ink = _gray(z) < 155
    y, x = np.where(ink)
    if not len(x) or min(x.min(), y.min(), w-1-x.max(), h-1-y.max()) < 1:
        return
    top, end, l, r = int(y.min()), int(y.max()+1), int(x.min()), int(x.max()+1)
    height = end - top
    max_width = min(2.1*em, 3.2*height) if cluster else min(1.05*em, 1.65*height)
    if not (.23*em <= height <= .94*em and .12*em <= r-l <= max_width):
        return
    if len(matrix.spans(ink.any(1))) != 1 or ink.mean() > .48:
        return
    a, b = max(1, round(h*.04)), max(1, round(h*.06))
    views = [z, _pad(z, a, b), _pad(z, 2*a, 0), _pad(z, 0, 2*a)]
    votes = _read(reader, views)
    if cluster:
        # A wider phonetic group must still be a single baseline. Never infer
        # a whole word by majority or strip off a spacing/combining symbol.
        value = votes[0]
        if (len(set(votes)) == 1 and 2 <= len(value) <= 4 and 1.2*height < r-l
                and all(ud.category(ch) in ("Ll", "Lm") for ch in value)):
            return value, votes
        return
    # Only choose a slashed form actually read by the recognizer. Never map a zero by spelling.
    if _counters(ink):
        if not any(s in ("ø", "Ø") for s in votes):
            pad = max(2, round(.12*h))
            votes += _read(reader, [_pad(z, a, 0), _pad(z, pad, pad), _pad(z, pad, 0)])
        slash = [s for s in votes if s in ("ø", "Ø")]
        if slash and len(set(slash)) == 1:
            return slash[0], votes
        if not slash:
            # A large change of leading and an independent downsample must agree.
            low = cv2.resize(z, None, fx=.65, fy=.65, interpolation=cv2.INTER_AREA)
            check = _read(reader, [_pad(z, round(.20*h), 0), low])
            if check[0] == check[1] and check[0] in ("ø", "Ø"):
                return check[0], votes + check
    value, count = Counter(votes).most_common(1)[0]
    if count <= 2 or (len(value) > 1 and sum(ud.category(c) in ("Ll", "Lu") for c in value) > 1):
        core = z[top:end, l:r]
        margins = [(.20, .25), (.35, .35), (.5, .35)]
        # A single connected letter can acquire a spurious trailing base letter.
        # Require it to survive two further changes in leading and side bearings.
        if len(value) > 1 and cv2.connectedComponents(ink.astype(np.uint8))[0] == 2:
            margins.extend(((.30, .20), (.40, .40)))
        views = [_pad(core, round(height*dy), round(height*dx)) for dy, dx in margins]
        votes += _read(reader, views)
        ranks = Counter(votes).most_common()
        value, count = ranks[0]
        if count < 3 or (len(ranks) > 1 and count == ranks[1][1]):
            return
        # Tight crops erase the original x-height. Do not let them decide case alone.
        if value.casefold() == votes[0].casefold() and votes[:4].count(votes[0]) >= 2:
            value = votes[0]
    if (1 <= len(value) <= 3 and value[0].isalpha() and
            all(not _han(c) and (c.isalpha() or ud.category(c).startswith("M")) for c in value)):
        return value, votes


def _grid(image, boxes, texts):
    grid = matrix.grid(_gray(image))
    if grid:
        return grid
    # The layout reader can recover broken rules or a table confined to part of a page.
    from layout_grid import detect_tables
    tables, _ = detect_tables(image, boxes, texts)
    if len(tables) == 1:
        xs, ys = tables[0]["xs"], tables[0]["ys"]
        if len(ys) >= 5 and len(xs) >= 4:
            return [(y, xs[0], xs[-1]) for y in ys], xs, xs[0], xs[-1]


def _inside(box, grid, em):
    l, t, r, b = box
    rows, xs, left, right = grid
    margin = .11*em
    if not (left <= l and r <= right and rows[0][0]-margin <= t and b <= rows[-1][0]+margin):
        return False
    # Also skip dividers that stop short of the column: they signal a spanning header.
    return not (any(t+margin < y < b-margin for y, *_ in rows) or
                any(l+margin < x < r-margin for x in xs))


def _bands(z, em):
    """Validate complete, similarly centred ink bands at the page type size."""
    h, w = z.shape[:2]
    ink = (_gray(z) < 155).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    keep = stats[:, 4] >= max(3, em*.07)
    keep[0] = False
    for i, (x, y, dx, dy, area) in enumerate(stats[1:], 1):
        # A rule on the outermost scanline can be broken into several thin dashes.
        edge = min(y, h-y-dy)
        if (edge == 0 and dy == 1) or (dx >= .55*w and dy <= max(2, .07*em) and edge < .1*em):
            keep[i] = False
    mask = keep[labels]
    rows = matrix.spans(mask.any(1))
    if not 2 <= len(rows) <= 4 or rows[0][0] < 2 or rows[-1][1] > h-2:
        return
    steps = np.diff([(a+b)/2 for a, b in rows])
    if steps.min() < .53*em or steps.max() > min(1.35*em, 1.55*steps.min()):
        return
    for a, b in rows:
        xs = np.flatnonzero(mask[a:b].any(0))
        if not (.28*em <= b-a <= .89*em and .14*em <= xs[-1]-xs[0]+1 <= 2.45*em):
            return
        if xs[0] == 0 or xs[-1] == w-1 or abs(xs[0]+xs[-1]+1-w) > .43*w:
            return
    return rows


def _split(z, em, reader):
    bands = _bands(z, em)
    if not bands:
        return
    h, w = z.shape[:2]
    cuts = [0] + [(p[1]+q[0])//2 for p, q in zip(bands, bands[1:])] + [h]
    views = []
    for i, (a, b) in enumerate(bands):
        strip = z[cuts[i]:cuts[i+1]].copy()
        strip[:a-cuts[i]] = 255
        strip[b-cuts[i]:] = 255
        views.extend((strip, _pad(strip, max(1, round(.04*em)), max(1, round(.06*em))),
                      _pad(strip, 0, max(1, round(.08*em)))))
    votes = _read(reader, views)
    texts, checks = [], []
    for i, (a, b) in enumerate(bands):
        value, count = Counter(votes[3*i:3*i+3]).most_common(1)[0]
        if count < 2 or not (1 <= len(value) <= 5 and value[0].isalpha()):
            return
        if not all(c.isalpha() or ud.category(c).startswith("M") for c in value):
            return
        if any(map(_han, value)) and (not all(map(_han, value)) or len(value)*(b-a) > 1.2*w):
            return
        # A much shorter letter in a stack may have lost its x-height cue in isolation.
        # Do not change case without two actual readings of the same lowercase glyph.
        if (len(bands) >= 3 and len(value) == 1 and value.isupper()
                and b-a < .75*np.median([end-top for top, end in bands])):
            strip = views[3*i]
            case = _read(reader, [_pad(strip, max(1, round(em*p)), 0) for p in (.08, .13)])
            checks.extend(case)
            if case[0] == case[1] == value.lower():
                value = case[0]
        texts.append(value)
    if any(_han(v[0]) != _han(texts[0][0]) for v in texts[1:]):
        return
    if all(len(v) == 1 and _han(v) for v in texts):
        tiles = [matrix.ink32(_gray(z[a:b])) for a, b in bands]
        label, _ = reader.base.layout.vertical(tiles)
        if label != "".join(texts):
            return
    return cuts, texts, votes + checks


def _project(matrix_to_crop, width, top, bottom, shape):
    rect = np.float32([[0, top], [width, top], [width, bottom], [0, bottom]])
    p = cv2.perspectiveTransform(rect[None], np.linalg.inv(matrix_to_crop))[0]
    h, w = shape[:2]
    if not np.isfinite(p).all() or p.min() < -.5 or (p > [w+.5, h+.5]).any():
        raise ValueError("复核框超出页边界")
    return np.rint(p).clip(0, (w, h)).astype(np.int16)


def _edge(image, z, transform, old, reader):
    """Change one missing/ambiguous slot only if the real ink wins an equal-size control."""
    h, w = z.shape[:2]
    s = "".join(old.split())
    if (h < 20 or w < 6*h or sum(map(_han, s)) < 5 or
            any((c.isalpha() and not _han(c)) or ud.category(c).startswith("M") for c in s)):
        return
    if (_gray(z[[0, -1]]) < 155).sum() < 2:
        return
    dy = max(3, round(.12*h))
    shift = np.array([[1., 0., 0.], [0., 1., dy], [0., 0., 1.]])
    wide = cv2.warpPerspective(image, shift @ transform, (w, h+2*dy), flags=cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))
    # Forbid neighbouring lines, fragments, table rules, and ink still cut at the new edge.
    ink = _gray(wide) < 155
    if ink[[0, -1]].any() or ink.sum(1).max() > .64*w:
        return
    band = np.r_[:dy, h+dy:h+2*dy]
    # A thin interpolation fringe is not enough to pay for a full line retry.
    depth = max(2, round(.065*h))
    if not (ink[:dy-depth+1].any() or ink[dy+h+depth-1:].any()):
        return
    _, ids, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8))
    for idx in np.unique(ids[band]):
        if not idx:
            continue
        x, y, cw, ch, size = stats[idx]
        if cw > 1.8*h or min(h+dy, y+ch)-max(dy, y) < .14*h:
            return
    # Keep every original pixel. A change in scale alone cannot count as new evidence.
    wide[dy:dy+h] = z
    real = "".join(_read(reader, [wide])[0].split())
    if real == s or len(real)-len(s) not in (0, 1):
        return
    j = next((i for i, (a, b) in enumerate(zip(s, real)) if a != b), len(s))
    k = j + (len(real) == len(s))
    if (j == len(s) or k == len(s) or real[j+1:] != s[k:] or not _han(real[j])
            or (k > j and s[j] not in "|｜/／") or (j and not _han(s[j-1])) or not _han(s[k])
            or (j == 0 and k == 0) or (k == j and real[j] in s[j-1:j+1])):
        return
    widths = [1. if ord(c) > 255 or c in "|/" else .5 for c in real]
    pitch = w/sum(widths)
    if not .73*h < pitch < 1.46*h:
        return
    x = (sum(widths[:j])+.5)*pitch
    a, b = max(0, round(x-.67*pitch)), min(w, round(x+.67*pitch))
    if ink[band, a:b].sum() < 2:
        return
    # A local counterfactual: restore just this slot, not the remaining line margin.
    control = _pad(z, dy, 0)
    patch = control.copy()
    patch[band, a:b] = wide[band, a:b]
    blank, local = ("".join(v.split()) for v in _read(reader, [control, patch]))
    if blank == real or local != real:
        return
    offsets = [i for i, c in enumerate(old) if not c.isspace()]
    updated = old[:offsets[j]] + real[j] + old[offsets[k]:]
    top, bottom = np.flatnonzero(ink.any(1))[[0, -1]] - dy
    evidence = dict(added_pixels=int(ink[band, a:b].sum()), pad=dy, slot=[a, b], control=blank)
    return updated, min(0, int(top)), max(h, int(bottom)+1), evidence


def _touches(box, boxes, i, image=None, margin=0):
    x, y, r, b = box
    overlap = ((boxes[:, 0] < r) & (boxes[:, 1] < b) & (boxes[:, 2] > x) & (boxes[:, 3] > y))
    overlap[i] = False
    for l, t, right, bottom in boxes[overlap]:
        # Adjacent detector boxes can share blank leading, but never share ink.
        a, z = max(y, t), min(b, bottom)
        if image is None or z-a > margin or image[a:z, max(x, l):min(r, right)].min() < 175:
            return True
    return False


def _trim_pairs(image, boxes, polys, texts, angles, grid, em, reader):
    """Two correctly read lines can still share so much padding they render as one."""
    candidates = []
    for i, (x, y, r, b) in enumerate(boxes.tolist()):
        if angles[i] or not (em < r-x <= 3.2*em and .65*em <= b-y <= 1.4*em):
            continue
        if not (texts[i].strip() and all(map(_han, texts[i].strip()))):
            continue
        if len(set(polys[i][:, 0])) == 2 and len(set(polys[i][:, 1])) == 2:
            candidates.append(i)
    if len(candidates) > 160:
        return {}
    trims = {}
    for i in candidates:
        x, y, r, b = boxes[i].tolist()
        for j in candidates:
            l, t, right, bottom = boxes[j].tolist()
            if not (y < t < b < bottom and .45*em <= (t+bottom-y-b)/2 <= em):
                continue
            if (max(abs(l-x), abs(r-right)) > .2*em or b-t < .42*min(b-y, bottom-t)
                    or i in trims or j in trims):
                continue
            a, z = min(l, x), max(r, right)
            if not _inside((a, y, z, bottom), grid, em):
                continue
            pair = _split(image[y:bottom, a:z], em, reader)
            if not pair or pair[1] != [texts[i].strip(), texts[j].strip()]:
                continue
            cut = y + pair[0][1]
            if not t < cut < b:
                continue
            trims[i] = cut, True
            trims[j] = cut, False
    return trims


def review(image, polys, angles, crops, texts, reader):
    """Build a replacement tuple atomically; indices recorded here are detector indices."""
    original = polys, angles, texts, None
    if len(polys) < 5:
        return original
    boxes = np.array([np.r_[p.min(0), p.max(0)] for p in polys], dtype=np.int32)
    em = _upright_page(boxes, angles)
    if not em:
        return original
    out, turns, words, changes = [], [], [], []
    dims = boxes[:, 2:] - boxes[:, :2]
    stacks = ((dims[:, 1] >= 1.34*em) & (dims[:, 1] <= 4.7*em) &
              (dims[:, 0] >= .56*em) & (dims[:, 0] <= 3.2*em))
    grid = _grid(image, boxes, texts) if stacks.any() else None
    trims = _trim_pairs(image, boxes, polys, texts, angles, grid, em, reader) if grid else {}
    for i, (p, flip, crop, old) in enumerate(zip(polys, angles, crops, texts, strict=True)):
        l, t, r, b = boxes[i].tolist()
        ps, values, evidence, method = [p], [old], None, None
        small = min(r-l, b-t) >= .31*em and max(r-l, b-t) <= 1.48*em
        cluster = flip and 1.48*em < r-l <= 2.6*em and .56*em <= b-t <= 1.33*em
        stack = stacks[i]
        edge = r-l >= 6*(b-t) and .65*em <= b-t <= 1.36*em and not flip
        if i in trims:
            cut, upper = trims[i]
            q = p.copy()
            q[q[:, 1] == (b if upper else t), 1] = cut
            ps, side, method, evidence = [q], False, "trim", dict(seam=cut)
        elif (small and (flip or b-t >= 1.4*(r-l))) or cluster or stack or edge:
            w, h, transform = crop_transform(p)
            side = h >= 1.5*w
            if (stack and grid and _inside((l, t, r, b), grid, em)
                    and not _touches((l, t, r, b), boxes, i, image, .22*em)):
                z = _undo(crop, flip, side)
                split = _split(z, em, reader)
                if split:
                    cuts, values, votes = split
                    ps = [_project(transform, w, a, end, image.shape) for a, end in zip(cuts, cuts[1:])]
                    method, evidence = "split", dict(cuts=cuts, views=votes)
            if method is None and (cluster or (small and (flip or side))):
                read = _short(_undo(crop, flip, side), reader, em, cluster)
                if read:
                    value, votes = read
                    method, evidence, values = "upright", dict(views=votes), [value]
            if edge and t >= .15*h and b+.15*h <= image.shape[0]:
                pad = max(3, round(.12*h))
                if not _touches((l, t-pad, r, b+pad), boxes, i):
                    extended = _edge(image, crop, transform, old, reader)
                    if extended:
                        value, top, bottom, evidence = extended
                        ps = [_project(transform, w, top, bottom, image.shape)]
                        method, values = "extend", [value]
        if method:
            changes.append(dict(source=i, poly=p.tolist(), side=bool(side), flip=int(flip), old=old,
                                method=method, parts=[q.tolist() for q in ps], texts=values, evidence=evidence))
        out.extend(ps)
        turns.extend([0]*len(ps) if method else [flip])
        words.extend(values)
    if not changes:
        return original
    return out, turns, words, dict(source_count=len(polys), em=em, changes=changes)


def _undo(crop, flip, side):
    if flip:
        crop = cv2.rotate(crop, cv2.ROTATE_180)
    return cv2.rotate(crop, cv2.ROTATE_90_CLOCKWISE) if side else crop
