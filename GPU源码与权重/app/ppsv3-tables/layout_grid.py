"""Recover ruled tables, retaining only references into the immutable OCR lines."""

from bisect import bisect_right
from dataclasses import dataclass
from statistics import median
import unicodedata

import cv2
import numpy as np


def _spans(mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return edges.reshape(-1, 2).tolist()


def _kernel(length):
    return np.ones((1, max(1, round(length)) | 1), np.uint8)


def _strokes(bw, bridge, length):
    # As in ling45.matrix, close small interruptions before removing short ink.
    joined = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, _kernel(bridge))
    return cv2.morphologyEx(joined, cv2.MORPH_OPEN, _kernel(length))


def _gray(image):
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image


def _bands(mask, em):
    # A skewed rule occupies several consecutive scan lines. Count positions
    # covered by their union, not the height of the highest projection peak.
    size, length = mask.shape
    hits = cv2.reduce(mask, 1, cv2.REDUCE_SUM, dtype=cv2.CV_32S).ravel()
    bands = []
    gap = max(2, min(size * .05, em * .36))
    for a, b in _spans(hits >= max(6, length * .055)):
        if bands and a - bands[-1][1] <= gap:
            bands[-1][1] = b
        else:
            bands.append([a, b])
    return [(a, b) for a, b in bands if b - a <= max(9, em * .92)
            and np.count_nonzero(mask[a:b].any(0)) >= length * .24]


def _regions(image, em):
    """Only a small mask is used on non-table pages; connect nearby junctions."""
    height, width = image.shape[:2]
    scale = min(1., 1500 / max(height, width))
    small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else image
    bw = cv2.threshold(_gray(small), 211, 1, cv2.THRESH_BINARY_INV)[1]
    h, w = bw.shape
    # Do not let a column of repeated glyphs join an adjacent rule.
    minimum = max(19, 1.55 * em * scale)
    hm = _strokes(bw, 3, max(minimum, w / 36))
    vm = _strokes(bw.T, 3, max(minimum, h / 36))
    joint = cv2.bitwise_or(cv2.dilate(hm, np.ones((3, 13), np.uint8)),
                           cv2.dilate(vm, np.ones((3, 13), np.uint8)).T)
    contours = cv2.findContours(joint, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    for x, y, rw, rh in map(cv2.boundingRect, contours):
        if min(rw, rh) < max(32, 2 * em * scale):
            continue
        hs = _bands(hm[y:y+rh, x:x+rw], em * scale)
        vs = _bands(vm[x:x+rw, y:y+rh], em * scale)
        if len(hs) >= 3 and len(vs) >= 2 and len(hs) * len(vs) <= 12000:
            yield (round(x / scale), round(y / scale), min(width, round((x+rw) / scale)),
                   min(height, round((y+rh) / scale))), hs, vs, scale


@dataclass
class _Rule:
    at: int
    ink: np.ndarray
    trace: np.ndarray

    def near(self, pos, reach):
        return self.ink[max(0, pos-reach):pos+reach+1].any()

    def missing(self, start, stop):
        # A partial stroke is evidence *against* merging; ignore the crossing
        # itself and check for fragments shorter than the main opening kernel.
        pad = max(2, round(.11 * (stop - start)))
        area = slice(start + pad, stop - pad)
        if self.ink[area].mean() >= .12:
            return False
        bits = self.trace[area]
        # A glyph near the middle is not a broken rule. Short traces must
        # approach *both* junctions, along the previously fitted centre line.
        return not (bits[:pad].any() and bits[-pad:].any() and bits.mean() > .2)


def _measure(bw, bands, scale, em, pitch):
    rules = []
    pad = max(3, round(em * .29))
    for a, b in bands:
        lo = max(0, round(a / scale) - pad)
        strip = bw[lo:round(b / scale) + pad]
        long = _strokes(strip, max(2, em * .12), min(em * 1.15, pitch * .48))
        hits = cv2.reduce(long, 1, cv2.REDUCE_SUM, dtype=cv2.CV_32S).ravel()
        # Use the dominant peaks for the position, but keep fainter segments
        # as evidence when testing whether a separator is really absent.
        hits[hits < max(.035 * bw.shape[1], .4 * hits.max())] = 0
        if not hits.any():
            continue
        at = lo + int(round(np.average(np.arange(len(hits)), weights=hits)))
        center = bw[max(0, at-2):at+3]
        trace = cv2.morphologyEx(center, cv2.MORPH_OPEN, _kernel(max(3, em * .26)))
        rules.append(_Rule(at, long.any(0), trace.any(0)))
    return rules


def _pitch(bands, scale):
    return median([(c + d - a - b) / (2 * scale) for (a, b), (c, d) in zip(bands, bands[1:])])


def _grid(image, region, em):
    (x, y, right, bottom), hb, vb, scale = region
    bw = cv2.threshold(_gray(image[y:bottom, x:right]), 205, 1, cv2.THRESH_BINARY_INV)[1]
    dx, dy = _pitch(vb, scale), _pitch(hb, scale)
    hs = _measure(bw, hb, scale, em, dx)
    vs = _measure(bw.T, vb, scale, em, dy)
    if len(hs) < 3 or len(vs) < 2:
        return
    # Check crossings in both directions. Scans can stop just short of the
    # other rule, so allow a small part of a cell around the junction.
    rx, ry = max(3, round(.24 * dx)), max(3, round(.24 * dy))
    cross = np.array([[h.near(v.at, rx) and v.near(h.at, ry) for v in vs] for h in hs])
    rows, cols = cross.sum(1) >= 2, cross.sum(0) >= 2
    if rows.sum() < 3 or cols.sum() < 2 or cross[rows][:, cols].mean() < .48:
        return
    hs = [h for h, keep in zip(hs, rows) if keep]
    vs = [v for v, keep in zip(vs, cols) if keep]
    # An open side must be witnessed by endpoints of at least two rules.
    start = sorted(int(h.ink.argmax()) for h in hs)[1]
    end = sorted(len(h.ink) - 1 - int(h.ink[::-1].argmax()) for h in hs)[-2]
    xs, ys = [v.at for v in vs], [h.at for h in hs]
    open_sides = []
    edge_tol = max(5, min(dx * .4, em * .7))
    if xs[0] - start > edge_tol:
        xs.insert(0, start)
        vs.insert(0, None)
        open_sides.append("left")
    if end - xs[-1] > edge_tol:
        xs.append(end)
        vs.append(None)
        open_sides.append("right")
    if len(xs) < 3 or min(np.diff(xs).min(), np.diff(ys).min()) < max(6, em * .5):
        return
    owners = _rectangles(xs, ys, hs, vs)
    return [x + p for p in xs], [y + p for p in ys], owners, open_sides


def _rectangles(xs, ys, hs, vs):
    # Fuse equal horizontal spans only, so a noisy L-shaped gap cannot turn
    # into an overlapping or non-rectangular cell. Each slot points to its owner.
    owners = []
    for r, (top, bottom) in enumerate(zip(ys, ys[1:])):
        row = []
        for c in range(len(xs) - 1):
            if c and vs[c].missing(top, bottom):
                row[-1]["cs"] += 1
                row.append(row[-1])
            else:
                row.append(dict(r=r, c=c, rs=1, cs=1, runs=[], align="center"))
        if r:
            for c, cell in enumerate(row):
                previous = owners[-1][c]
                if c != cell["c"] or c != previous["c"] or cell["cs"] != previous["cs"]:
                    continue
                stop = c + cell["cs"]
                if all(hs[r].missing(xs[k], xs[k+1]) for k in range(c, stop)):
                    previous["rs"] += 1
                    row[c:stop] = [previous] * cell["cs"]
        owners.append(row)
    return owners


def _bounds(cell, xs, ys):
    r, c = cell["r"], cell["c"]
    return xs[c], ys[r], xs[c + cell["cs"]], ys[r + cell["rs"]]


def _diagonal(image, rect):
    x, y, right, bottom = rect
    gray = _gray(image[y:bottom, x:right])
    h, w = gray.shape
    lines = cv2.HoughLinesP(cv2.threshold(gray, 175, 255, cv2.THRESH_BINARY_INV)[1],
                            1, np.pi / 180, max(10, min(h, w) // 4),
                            minLineLength=int(.45 * max(w, h)), maxLineGap=max(3, min(h, w) // 10))
    if lines is not None:
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            if abs(x2-x1) > .32*w and abs(y2-y1) > .5*h and (x2-x1)*(y2-y1) > 0:
                return True
    return False


def _starts(text):
    """Offsets of visible clusters, excluding whitespace (kept in original slices)."""
    return [i for i, char in enumerate(text)
            if not char.isspace() and not unicodedata.category(char).startswith("M")
            and char != "‍" and not (i and text[i-1] in "‍͜͡")
            and not 0x1F3FB <= ord(char) <= 0x1F3FF]


def _glyph_count(crop, em, vertical):
    ink = _gray(crop) < 180
    if vertical:
        ink = ink.T
    if ink.sum() < em * em * .018 or ink.any(1).sum() < .22 * em:
        return 0
    groups = []
    for a, b in _spans(ink.sum(0) >= max(1, round(em * .045))):
        if groups and a - groups[-1][1] < max(2, em * .075):
            groups[-1][1] = b
        elif b - a >= .055 * em:
            groups.append([a, b])
    return len(groups)


def _pieces(image, box, grid, em):
    """Intersect a text line along its reading axis; ignore mere edge overruns."""
    xs, ys, owners, _ = grid
    x, y, right, bottom = box
    vertical = bottom - y > 1.55 * (right - x)
    row = bisect_right(ys, (y + bottom) / 2) - 1
    col = bisect_right(xs, (x + right) / 2) - 1
    axis, start, stop = (ys, y, bottom) if vertical else (xs, x, right)
    first, last = max(0, bisect_right(axis, start)-1), min(len(axis)-2, bisect_right(axis, stop)-1)
    if first == last:
        return []
    margin = max(2, round(em * .13))
    parts = []
    for k in range(first, last+1):
        cell = owners[k][col] if vertical else owners[row][k]
        if parts and cell is parts[-1][0]:
            continue
        l, t, r, b = _bounds(cell, xs, ys)
        l, t = max(x, l + margin), max(y, t + margin)
        r, b = min(right, r - margin), min(bottom, b - margin)
        if min(r-l, b-t) < .24 * em:
            continue
        crop = image[t:b, l:r]
        count = _glyph_count(crop, em, vertical)
        if count:
            parts.append((cell, (l, t, r, b), crop, count))
    return parts


def _cut_points(text, parts, readings=None):
    starts = _starts(text)
    if len(starts) < len(parts):
        return
    if readings is not None:
        # A reread votes only for boundaries, never for replacement characters.
        clean = ["".join(s.split()) for s in readings]
        if not all(clean) or "".join(clean) != "".join(text.split()):
            return
        counts = [len(_starts(s)) for s in clean]
    elif len(starts) == len(parts):
        counts = [1] * len(parts)
    else:
        counts = [part[3] for part in parts]
    if sum(counts) != len(starts) or min(counts) < 1:
        return
    cuts = [0]
    offset = 0
    for count in counts[:-1]:
        offset += count
        index = starts[offset]
        if readings is None and unicodedata.category(text[index]) in ("Lm", "No"):
            return
        cuts.append(index)
    return cuts + [len(text)]


def _put_parts(i, parts, cuts):
    for (cell, box, _, _), a, b in zip(parts, cuts, cuts[1:]):
        cell["runs"].append((box, dict(i=i, a=a, b=b)))


def _resolve(pending, texts, reread, warnings):
    crops = []
    for i, box, cell, parts in pending:
        if len(crops) + len(parts) > 12:
            break
        crops.extend(np.ascontiguousarray(p[2]) for p in parts)
    readings = []
    if crops and reread is not None:
        try:
            proposed = reread(crops)
            if len(proposed) == len(crops) and all(isinstance(s, str) for s in proposed):
                readings = proposed
        except Exception:
            warnings.append("局部复读失败，保留原始文字。")
    unresolved = 0
    for i, box, cell, parts in pending:
        n = len(parts)
        cuts = _cut_points(texts[i], parts, readings[:n]) if len(readings) >= n else None
        readings = readings[n:]
        if cuts:
            _put_parts(i, parts, cuts)
        else:
            unresolved += 1
            cell["review"] = True
            cell["runs"].append((box, dict(i=i)))
    if unresolved:
        warnings.append("%d 个跨格文字框暂不能可靠切分，已保留原文，请复核。" % unresolved)


def _format_cell(cell, texts, rect, em):
    """Order fragments on a shared baseline before estimating the alignment."""
    items = cell["runs"]
    if not items:
        return
    items.sort(key=lambda pair: pair[0][1] + pair[0][3])
    lines = []
    for box, run in items:
        if lines:
            _, y, _, b = lines[-1][0][0]
            overlap = min(b, box[3]) - max(y, box[1])
            if overlap >= .42 * min(b-y, box[3]-box[1]):
                lines[-1].append((box, run))
                continue
        lines.append([(box, run)])
    cell["runs"] = []
    for number, line in enumerate(lines):
        for box, run in sorted(line, key=lambda pair: pair[0][0]):
            run["line"] = number
            cell["runs"].append(run)
    if cell.get("diagonal"):
        return
    if len(items) == 1:
        (x, y, r, b), run = items[0]
        value = texts[run["i"]][run.get("a", 0):run.get("b")]
        if b - y > 1.6 * (r - x) and len(_starts(value)) > 1:
            cell["vertical"] = True
            return
        if len(_starts(value)) <= 1:
            return
    left = min(box[0] for box, _ in items) - rect[0]
    right = rect[2] - max(box[2] for box, _ in items)
    if min(left, right) < .56 * em and abs(left-right) > .62 * em:
        cell["align"] = "left" if left < right else "right"


def _select(grid, boxes, texts, used):
    xs, ys, owners, _ = grid
    entries = []
    occupied = set()
    for i, box in boxes:
        if i in used:
            continue
        l, t, r, b = box
        x, y = (l + r) / 2, (t + b) / 2
        if not (xs[0] <= x < xs[-1] and ys[0] <= y < ys[-1]):
            continue
        if (min(xs[-1], r) - max(xs[0], l)) * (min(ys[-1], b) - max(ys[0], t)) < .55 * (r-l)*(b-t):
            continue
        cell = owners[bisect_right(ys, y)-1][bisect_right(xs, x)-1]
        entries.append((i, box, cell))
        if texts[i].strip():
            occupied.add((cell["r"], cell["c"]))
    if (len(occupied) >= max(3, (len(xs)-1) * (len(ys)-1) * .04)
            and len({r for r, c in occupied}) >= max(2, (len(ys)-1) * .2)
            and len({c for r, c in occupied}) >= max(2, (len(xs)-1) * .2)):
        return entries


def _em(boxes):
    return round(.8 * median(r-l if b-t > 1.8*(r-l) else b-t for l, t, r, b in boxes), 2)


def detect_tables(image, boxes, texts, reread=None):
    """Return geometry tables and review warnings. Never rewrite a source string."""
    if (not isinstance(image, np.ndarray) or image.ndim not in (2, 3)
            or image.dtype != np.uint8 or min(image.shape[:2]) < 32
            or (image.ndim == 3 and image.shape[2] not in (3, 4))
            or boxes is None or texts is None or len(boxes) != len(texts)):
        return [], []
    lines = []
    for i, raw in enumerate(boxes):
        try:
            x, y, r, b = map(int, raw)
        except (ValueError, TypeError, OverflowError):
            continue
        if r > x and b > y and isinstance(texts[i], str):
            lines.append((i, (x, y, r, b)))
    if len(lines) < 3:
        return [], []
    em = max(6, _em(box for i, box in lines))
    tables, warnings, pending, used = [], [], [], set()
    for region in _regions(image, em):
        grid = _grid(image, region, em)
        if grid is None:
            continue
        entries = _select(grid, lines, texts, used)
        if not entries:
            continue
        xs, ys, owners, sides = grid
        cells = [cell for r, row in enumerate(owners) for c, cell in enumerate(row)
                 if (cell["r"], cell["c"]) == (r, c)]
        header_rows = 2 if (any(cell["rs"] == 2 for cell in owners[0])
                            and any(cell["cs"] > 1 for cell in owners[0])) else 0
        size = max(6, _em(box for i, box, cell in entries))
        corner = cells[0]
        if _diagonal(image, _bounds(corner, xs, ys)):
            corner["diagonal"] = True
        for i, box, cell in entries:
            used.add(i)
            # Empty detections inform grid geometry, but are not text slices.
            # Keep their original indices and boxes in the OCR arrays only.
            if not texts[i].strip():
                continue
            parts = [] if cell.get("diagonal") else _pieces(image, box, grid, size)
            if len(parts) <= 1:
                owner = parts[0][0] if parts else cell
                owner["runs"].append((box, dict(i=i)))
                continue
            cuts = _cut_points(texts[i], parts)
            if cuts:
                _put_parts(i, parts, cuts)
            else:
                pending.append((i, box, cell, parts))
        tables.append(dict(kind="table", source="geometry", box=[xs[0], ys[0], xs[-1], ys[-1]],
                           xs=xs, ys=ys, cells=cells, header_rows=header_rows, em=size,
                           borderless_sides=sides))
    _resolve(pending, texts, reread, warnings)
    for table in tables:
        for cell in table["cells"]:
            _format_cell(cell, texts, _bounds(cell, table["xs"], table["ys"]), table["em"])
    tables.sort(key=lambda table: (table["box"][1], table["box"][0]))
    return tables, warnings
