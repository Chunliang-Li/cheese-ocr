"""Conservative, image-space reconstruction of single-column Chinese prose.

Only return confident paragraphs. A rejected row stays in the source line layer,
and is a break, not whitespace that can be skipped while fitting a paragraph.
"""

from __future__ import annotations

import math
import re
import unicodedata
from statistics import median
from typing import NamedTuple

import cv2
import numpy as np


# Approximate printed Han ink height and ideographic centre relative to the
# alphabetic baseline in ems. The actual font advances are measured downstream.
_INK_PER_EM = .86
_BASELINE_OFFSET = .35

_HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
_LABEL = re.compile(
    r"^(?:[①-⑳❶-❿※*]|注[：:]|第[一二三四五六七八九十百〇零0-9]+[章节篇部]"
    r"|[一二三四五六七八九十]+[、\s]|[（(][一二三四五六七八九十]+[)）]|[a-zA-Z]\.\s|\d+[)）])"
)
_OTHER = re.compile(
    r"table|chart|image|picture|figure|title|heading|header|footer|footnote|caption|"
    r"formula|equation|gloss|example|reference|annotation|sidebar|page_number|^note$"
)


class _Row(NamedTuple):
    i: int
    x: int
    y: int
    right: int
    bottom: int
    center: float
    ink: float
    units: float

    @property
    def advance(self):
        return (self.right - self.x) / self.units


def _units(text):
    # Sanity check, not a font engine: the renderer will fit the whole paragraph
    # once using its actual glyph advances. Combining marks take no extra space.
    return sum(0 if unicodedata.category(c).startswith("M") else
               1 if unicodedata.east_asian_width(c) in "WF" else
               .3 if c.isspace() else .52 for c in text)


def _ink(crop, advance):
    """Measure local ink bands; one projection of a sloping line is too tall."""
    if crop.ndim == 3:
        crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h, w = crop.shape
    _, mask = cv2.threshold(crop, 0, 1, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    # A single OCR rectangle can span two columns or a spaced-out gloss.
    # Ignore tiny speckles when looking for an internal gutter.
    cols = np.flatnonzero(mask.sum(axis=0, dtype=np.int32) >= .05 * advance)
    if cols.size < 2 or np.diff(cols).max() > 1.8 * advance:
        return None
    n = max(1, round(w / (1.25 * advance)))
    step = w // n
    proj = mask[:, :step*n].reshape(h, n, step).sum(axis=2, dtype=np.int32)
    mass = proj.sum(axis=0)
    # Ignore speckle and sparse strips (punctuation), not whole connected glyphs:
    # strokes within one ideograph need not be connected.
    cut = np.maximum(1, mass * .008)
    top = (proj.cumsum(axis=0) >= cut).argmax(axis=0)
    bottom = h - (proj[::-1].cumsum(axis=0) >= cut).argmax(axis=0)
    heights = bottom - top
    usable = ((mass >= .04 * advance * step) & (mass <= .9 * advance * step)
              & (heights > .46 * advance))
    if np.count_nonzero(usable) < max(1, n // 3):
        return None
    size = float(np.median(heights[usable]))
    body = usable & (heights >= .78 * size) & (heights <= 1.24 * size)
    if not body.any():
        return None
    return size, float(np.median((top + bottom)[body])) / 2


def _candidate(image, rect, text, protected):
    i, x, y, r, b = rect
    cx, cy = (x + r) / 2, (y + b) / 2
    if any(l <= cx < right and t <= cy < bot for l, t, right, bot in protected):
        return None
    if not text or _LABEL.match(text):
        return None
    han = _HAN.findall(text)
    if not han or len(text.split()) > max(3, len(han) // 3):
        return None
    # IPA examples, including those with an inline translation, are not prose.
    if len(re.findall(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]", text.split(han[0], 1)[0])) >= 4:
        return None
    units = _units(text)
    if len(han) < .42 * units:
        return None
    advance = (r - x) / units
    if advance < 4 or not .44 * (b - y) <= advance <= 1.45 * (b - y):
        return None
    measured = _ink(image[y:b, x:r], advance)
    if measured is None:
        return None
    size, mid = measured
    if not .64 * advance <= size <= 1.14 * advance:
        return None
    return _Row(i, x, y, r, b, y + mid, size, units)


def _fits(group, row):
    prev = group[-1]
    em = prev.ink / _INK_PER_EM
    delta = row.center - prev.center
    if not (1.08 * em <= delta <= 2.05 * em and .85 <= row.ink / group[0].ink <= 1.17):
        return False
    # An outdent is only legal *after* the first line. An indent begins a new
    # paragraph, even when the previous line happens to fill its measure.
    if not (-.44 * em <= prev.x - row.x <= (3.15 if len(group) == 1 else .44) * em):
        return False
    if len(group) > 1:
        pitch = (prev.center - group[0].center) / (len(group) - 1)
        if abs(delta - pitch) > .21 * em:
            return False
    return True


def _paragraph(group, width, height):
    n = len(group)
    if n < 2:
        return None
    # Least squares in source pixels. The observations are ink midlines;
    # the alphabetic baseline is ~0.35 em below the CJK visual centre.
    mid = (n - 1) / 2
    mean = sum(row.center for row in group) / n
    pitch = sum((j - mid) * (row.center - mean) for j, row in enumerate(group))
    pitch = round(pitch * 12 / (n * (n*n - 1)), 3)
    full = [row for row in group if row.units >= 8]
    if not full:
        return None
    em = round(min(median(row.ink for row in full) / _INK_PER_EM,
                   median(row.advance for row in full) * 1.02, pitch * .86), 3)
    lines = []
    for j, row in enumerate(group):
        center = mean + (j - mid) * pitch
        baseline = round(center + _BASELINE_OFFSET * em, 3)
        if abs(row.center - center) > .22 * em or not row.y < baseline < row.bottom:
            return None
        if baseline < .85 * em or baseline + .16 * em > height:
            return None
        # Borrow at most one character of empty space, e.g. for punctuation
        # cropped close to the ink. Never justify a short last line.
        extra = min(.95 * em, max(0, row.units * em + .08 * em - (row.right-row.x)))
        right = min(width, math.ceil(row.right + extra))
        lines.append({"x": row.x, "right": right, "baseline": baseline, "runs": [{"i": row.i}]})
    box = [min(row.x for row in group), group[0].y,
           max(line["right"] for line in lines), group[-1].bottom]
    return {"kind": "paragraph", "role": "body", "box": box,
            "em": em, "pitch": pitch, "lines": lines}


def group_paragraphs(image, boxes, texts, exclude, hints):
    """Return only reconstructed paragraphs; keep original OCR indices intact."""
    height, width = image.shape[:2]
    protected = []
    for hint in hints or ():
        if not isinstance(hint, dict) or not _OTHER.search(str(hint.get("block_label", "")).lower()):
            continue
        b = hint.get("block_bbox")
        if isinstance(b, (tuple, list)) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b):
            protected.append(b)

    rects = []
    for i, box in enumerate(boxes):
        try:
            x, y, r, b = map(int, box)
        except (TypeError, ValueError, OverflowError):
            continue
        if 0 <= x < r <= width and 0 <= y < b <= height:
            rects.append((i, x, y, r, b))
    rects.sort(key=lambda rect: rect[2] + rect[4])
    rows = []
    for k, rect in enumerate(rects):
        i, x, y, r, b = rect
        row = None
        if (i not in exclude and i < len(texts) and isinstance(texts[i], str)
                and r-x >= b-y and b-y >= 5):
            # Parallel columns, fragmented examples and same-band neighbours
            # stay in their individual boxes. Never concatenate across a gutter.
            near = rects[max(k-1, 0):k] + rects[k+1:k+2]
            if all(abs(t + bot - y - b) >= max(b - y, 1.4 * min(b - y, bot - t))
                   for _, _, t, _, bot in near):
                row = _candidate(image, rect, texts[i].strip(), protected)
        rows.append(row)

    # Estimate the common measure from long lines, never from a short heading
    # or the last line. No reliable single-column span means no reconstruction.
    wide = [r for r in rows if r and r.right - r.x >= .5 * width and r.units >= 8]
    if not wide:
        return []
    edge = sorted(r.right for r in wide)[int(.8 * len(wide))]
    starts = {r.i for r in wide if r.right >= edge - 1.4 * r.ink}
    paragraphs, group = [], []
    for row in rows + [None]:
        if group and (row is None or group[-1].i not in starts or not _fits(group, row)):
            block = _paragraph(group, width, height)
            if block:
                paragraphs.append(block)
            group = []
        if row and (group or row.i in starts):
            group.append(row)
    return paragraphs
