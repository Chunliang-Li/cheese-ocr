"""Conservative OCR proposals for stacked, upright Chinese labels inside ruled tables."""

import unicodedata

import cv2
import numpy as np


def _han(ch):
    return 0x3400 <= ord(ch) <= 0x4DBF or 0x4E00 <= ord(ch) <= 0x9FFF


def _split(crop, count, matrix):
    """Keep even a one-row gap for tight stacks, but demand one square per token."""
    w = crop.shape[1]
    ink = (crop < 174).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    keep = stats[:, cv2.CC_STAT_AREA] >= max(3, .09 * w)
    keep[0] = False
    mask = keep[labels]
    bands = matrix.spans(mask.any(axis=1))
    if len(bands) != count:
        return
    pitch = np.diff([(a + b) / 2 for a, b in bands])
    if min(pitch) < .5 * w or max(pitch) > min(1.65 * w, 1.4 * min(pitch)):
        return
    for a, b in bands:
        xs = np.flatnonzero(mask[a:b].any(axis=0))
        width = xs[-1] - xs[0] + 1
        if not (.45 * w <= b - a <= w and .75 <= width / (b - a) <= 1.3):
            return
        if abs(xs[0] + xs[-1] + 1 - w) > .3 * w:
            return
    # Independent reading: put the actual printed glyphs left to right, not sideways.
    height = max(b - a for a, b in bands) + 6
    strip = np.full((height, count * w), 255, np.uint8)
    tiles = []
    for j, (a, b) in enumerate(bands):
        y = (height - (b - a)) // 2
        strip[y:y + b - a, j * w:(j + 1) * w] = crop[a:b]
        tiles.append(matrix.ink32(crop[max(0, a - 1):b + 1]))
    return cv2.cvtColor(strip, cv2.COLOR_GRAY2BGR), tiles


def propose(image, ocr, reader):
    """Return changes only; never alter image, OCR fields or reading order."""
    texts, boxes = ocr.get("rec_texts"), ocr.get("rec_boxes")
    if texts is None or boxes is None or len(texts) != len(boxes):
        return []
    h, w = image.shape[:2]
    possible = []
    for i, (old, box) in enumerate(zip(texts, boxes)):
        l, t, r, b = map(round, box)
        if not (0 <= l < r <= w and 0 <= t < b <= h and r - l >= 12):
            continue
        if not 1.6 <= (b - t) / (r - l) <= 4.5:
            continue
        token = "".join(old.split())
        # Do not reinterpret IPA, numbers, combining marks, symbols or singletons.
        if not 2 <= len(token) <= 5 or sum(map(_han, token)) < len(token) - 1:
            continue
        if all(_han(c) or unicodedata.category(c) == "Po" for c in token):
            possible.append((i, token, l, t, r, b))
    if not possible:
        return []

    from ling45 import matrix
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    table = matrix.grid(gray)
    if not table:
        return []
    rows, _, left, right = table
    pending = []
    for i, token, l, t, r, b in possible:
        if not (left <= l and r <= right and rows[0][0] <= t and b <= rows[-1][0]):
            continue
        # A spanning header straddles a row divider that stops outside its box.
        # Without that evidence these may be individual entries on separate lines.
        inside = [(x0, x1) for y, x0, x1 in rows if t < y < b]
        if not inside or any(x0 < r and x1 > l for x0, x1 in inside):
            continue
        pair = _split(gray[t:b, l:r], len(token), matrix)
        if pair:
            pending.append((i, token, *pair))
    if not pending:
        return []

    changes = []
    reread = reader.recognize([p[2] for p in pending])
    for (i, token, strip, tiles), value in zip(pending, reread):
        new = "".join(value.split())
        if new == token or len(new) != len(token) or not all(map(_han, new)):
            continue
        # A low-margin unchanged glyph must not veto or justify other edits.
        diff = [k for k, c in enumerate(new) if c != token[k]]
        label, scores = reader.base.layout.vertical([tiles[k] for k in diff])
        target = "".join(new[k] for k in diff)
        smoothed = False
        if len(scores) != len(diff):
            continue
        if label != target:
            # Binary PDF rasters can alias one densely printed glyph. Only retry
            # an undecided runner-up with two other strongly confirmed glyphs.
            bad = [j for j, s in enumerate(scores) if s[0] != target[j]]
            if len(diff) < 3 or len(bad) != 1:
                continue
            j = bad[0]
            if scores[j][3] != target[j] or scores[j][2] >= .032:
                continue
            if any(s[1] < .80 or s[2] < .06 for u, s in enumerate(scores) if u != j):
                continue
            crop = np.hsplit(strip[:, :, 0], len(tiles))[diff[j]]
            views = [crop, cv2.resize(crop, None, fx=.75, fy=.75, interpolation=cv2.INTER_AREA)]
            alt, checks = reader.base.layout.vertical([
                matrix.ink32(cv2.GaussianBlur(view, (3, 3), 1.0)) for view in views])
            if alt != target[j]*2 or len(checks) != 2 or any(s[1] < .70 or s[2] < .04 for s in checks):
                continue
            scores = scores[:j] + checks + scores[j+1:]
            smoothed = True
        score = min(v[1] for v in scores)
        gap = min(v[2] for v in scores)
        if score >= .70 and gap >= .04:
            reason = (f"upright-grid: {len(tiles)} glyphs, horizontal+Han agree; "
                      f"changed={len(diff)}, min_score={score:.4f}, min_gap={gap:.4f}, resampled={smoothed}")
            changes.append(dict(i=i, old=texts[i], new=new, reason=reason))
    return changes
