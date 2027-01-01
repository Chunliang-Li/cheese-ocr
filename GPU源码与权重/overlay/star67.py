"""Conservative image-grounded correction of linguistic asterisk markers."""

from functools import lru_cache
from pathlib import Path
import unicodedata

import cv2
import numpy as np


_SIDE = 16
_ACCEPT = 0.985


@lru_cache(maxsize=1)
def _weights():
    with np.load(Path(__file__).with_suffix(".npz"), allow_pickle=False) as data:
        return tuple(data[k] for k in ("w0", "b0", "w1", "b1", "w2", "b2"))


def _feature(patch):
    """Tightly cropped, dark-on-light glyph expressed as ink strength."""
    method = cv2.INTER_AREA if max(patch.shape) > _SIDE else cv2.INTER_LINEAR
    glyph = cv2.resize(patch, (_SIDE, _SIDE), interpolation=method).astype(np.float32)
    glyph /= max(float(glyph.max()), 1.0)
    # Directional edge energy supplements the pixels. It keeps thin five-armed
    # asterisks legible when ink spread or scan blur changes their weight.
    dx = cv2.Sobel(glyph, cv2.CV_32F, 1, 0, scale=.25)
    dy = cv2.Sobel(glyph, cv2.CV_32F, 0, 1, scale=.25)
    directions = np.stack((dx, dy, (dx+dy)*.7071, (dx-dy)*.7071))
    energy = np.maximum(0, np.concatenate((directions, -directions)))
    cells = energy.reshape(8, 4, 4, 4, 4).mean(axis=(2, 4))
    return np.concatenate((glyph.ravel(), 3*cells.ravel()))


def _scores(features):
    w0, b0, w1, b1, w2, b2 = _weights()
    a = np.maximum(0, np.asarray(features, np.float32) @ w0 + b0)
    a = np.maximum(0, a @ w1 + b1)
    logits = (a @ w2 + b2).reshape(-1)
    return 1.0 / (1.0 + np.exp(-np.clip(logits, -40, 40)))


def _segments(gray, x, y, r, b):
    """Column runs of ink. Group disconnected arms; discard isolated scan specks."""
    h = b - y
    # An OCR crop may start at the first consonant or end at the last vowel.
    margin = round(.72*h)
    left, top = max(0, x - margin), max(0, y - round(.08*h))
    cut = gray[top:b, left:r+margin]
    ink = cv2.bitwise_not(cut)
    level, _ = cv2.threshold(ink, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    hist = cv2.calcHist([ink], [0], None, [256], [0, 256]).ravel().cumsum()
    bg = int(hist.searchsorted(cut.size * .18))
    fg = int(hist.searchsorted(cut.size * .998))
    if fg - bg < 42:
        return
    thresh = bg + max(.29 * (fg - bg), .83 * (level - bg))
    _, labels, stats, _ = cv2.connectedComponentsWithStats((ink > thresh).astype(np.uint8))
    keep = stats[:, cv2.CC_STAT_AREA] >= max(2, round(.00061 * h*h))
    keep[0] = False
    mask = keep[labels]
    runs = []
    bounds = np.flatnonzero(np.diff(np.r_[False, mask.any(axis=0), False]))
    for a, z in bounds.reshape(-1, 2):
        rows = np.flatnonzero(mask[:, a:z].any(axis=1))
        runs.append((int(a)+left, int(rows[0])+top, int(z)+left, int(rows[-1])+top+1))
    if len(runs) < 2:
        return
    # Establish the printed height, not the (often heavily padded) OCR box height.
    row_mass = mask[:, x-left:r-left].sum(axis=1).cumsum()
    if row_mass[-1] < 12:
        return
    lo, hi = row_mass.searchsorted(row_mass[-1] * np.array([.008, .992])) + top
    span = int(hi - lo + 1)
    if span < 8:
        return
    # Ignore tiny residual specks, but retain brackets and narrow letters.
    runs = [(a, u, z, v) for a, u, z, v in runs if max(z-a, v-u) > .105*span
            and v > lo - .12*span and u <= hi + .10*span]
    inside = [j for j, (a, _, z, _) in enumerate(runs) if z > x and a < r]
    if not inside:
        return
    first, last = inside[0], inside[-1]
    patches, picks = [], []
    for j in range(max(0, first-1), min(len(runs), last+2)):
        a, u, z, v = runs[j]
        w, k = z - a, v - u
        if min(w, k) < 5 or not .63 <= w/k <= 1.53:
            continue
        # A small printed star sits above the baseline; reject large, centred
        # decorations and ordinary CJK radicals.
        if not .16*span <= k <= .72*span or w > .79*span:
            continue
        if u < lo - .36*span or (u+v)*.5 > lo + .55*span:
            continue
        if j <= first:
            if j >= last or runs[j+1][0] - z > .87*span or z < x - .67*span:
                continue
        elif j >= last:
            gap = a - runs[j-1][2]
            if gap > .49*span or a > r + .38*span:
                continue
            # The next word may own this candidate as its *prefix*.
            if j > last and j+1 < len(runs) and runs[j+1][0] - z <= gap:
                continue
        elif runs[j+1][0] - z > .87*span:
            continue
        crop = ink[u-top:v-top, a-left:z-left]
        if not .13 <= np.mean(crop > thresh) <= .91:
            continue
        patches.append(_feature(cv2.subtract(crop, bg)))
        picks.append(j)
    if not picks:
        return
    # One small forward pass for all plausible marks on this line.
    found = [(j, float(s)) for j, s in zip(picks, _scores(patches)) if s >= _ACCEPT]
    if found:
        # Keep the text and adjacent confirmed stars, not unrelated neighbours.
        start, stop = min(first, found[0][0]), max(last, found[-1][0]) + 1
        block = runs[start:stop]
        for j, score in found:
            yield block, j-start, span, score


# Only mistakes that can occupy a separate symbol slot. Phonetic modifiers,
# superscripts, combining accents, snowflakes and tone letters are not aliases.
_ALIASES = frozenset("×+＃#＋＊﹡∗⋆✱※·•‧∙†‡¤.xX")
_OPEN = frozenset('[［（({〔〈《【‘“「『/／"')
_CLOSE = frozenset(']］）)}〕〉》】’”」』/／"')


def _takes_suffix(text, offset):
    # Walk back over a closing bracket, combining accents or printed tone
    # digits without replacing them. Do not mark an isolated number or sign.
    for c in reversed(text[:offset]):
        kind = unicodedata.category(c)
        if c in _CLOSE or c.isspace() or kind[0] in "MN" or kind in ("Lm", "Sk"):
            continue
        return kind in ("Lu", "Ll", "Lt", "Lo")
    return False


def _takes_prefix(text, offset):
    while offset < len(text) and (text[offset].isspace() or text[offset] in _OPEN):
        offset += 1
    return offset < len(text) and unicodedata.category(text[offset]) in ("Lu", "Ll", "Lt", "Lo")


def _advance(c):
    # Used only as a spatial cross-check, never to classify the glyph.
    if unicodedata.category(c).startswith("M"):
        return 0.0
    if c.isspace() or c in "ilI!|.,:;'’‘":
        return .27
    if c in _ALIASES or c == "*":
        return .48
    if unicodedata.east_asian_width(c) in ("W", "F"):
        return 1.0
    if unicodedata.category(c) in ("Lm", "No", "Sk", "Ps", "Pe"):
        return .33
    return .55


def _locate(text, runs, j, span, remaining):
    """Return a single unambiguous (start, end) text edit, or abstain."""
    a, _, z, _ = runs[j]
    idx = [i for i, c in enumerate(text) if not c.isspace() and _advance(c)]
    if not idx:
        return None
    run_count = len(runs)
    if j == 0:
        first = idx[0]
        c = text[first]
        if c in _ALIASES and _takes_prefix(text, first+1):
            # x can itself be the first phoneme. Without count support, leave
            # this ambiguous case alone instead of deleting a consonant.
            if c in "xX":
                if run_count == len(idx) + 1:
                    return first, first
                if run_count != len(idx):
                    return None
            return first, first+1
        if _takes_prefix(text, first):
            return first, first
        return None

    if j == run_count - 1:
        # Do not consume a final letter (including IPA x or capital X). A
        # missing suffix needs a visibly additional run after the entire word.
        end = len(text.rstrip())
        tail = text[end-1]
        if tail in _ALIASES and not tail.isalpha():
            if _takes_suffix(text, end-1):
                return end-1, end
        elif run_count > len(idx) and _takes_suffix(text, end):
            return end, end
        return None

    left, right = runs[0][0], runs[-1][2]
    center = (a + z) / 2
    # If projection split no glyphs, there is a direct one-to-one mapping.
    # In all cases require the horizontal position to agree too.
    advances = np.array([_advance(c) for c in text])
    ends = np.cumsum(advances)
    width = right - left
    tol = min(.66*span, .032*width + .25*span)

    def near(i, inserting):
        pos = ends[i] - advances[i] + .24
        return abs(left + width*pos / (ends[-1] + .48*inserting) - center) <= tol

    aliases = [i for i in idx if text[i] in _ALIASES or text[i] == "*"]
    possible = [i for i in aliases if near(i, False)]
    if possible:
        if len(possible) != 1:
            return None
        i = possible[0]
        # A period at a token boundary is punctuation, even when OCR merged
        # the small mark into the beginning of the following word.
        if text[i] == "." and text[i-1].isalnum() and text[i+1:i+2].isspace():
            return None
        before_close = i+1 < len(text) and text[i+1] in _CLOSE and _takes_suffix(text, i)
        if i == idx[0] or text[i] == "*" or not (_takes_prefix(text, i+1) or before_close):
            return None
        if run_count == len(idx) and idx[j] != i:
            return None
        if text[i] in "xX." and (run_count != len(idx) or idx[j] != i):
            return None
        if text[i] in "xX" and (before_close or text[i+1].isspace() or text[i-1].isalpha()):
            return None
        return i, i+1

    # Brackets and real inter-word gaps are stronger anchors than an absolute
    # run count when a consonant touches its modifier or a CJK glyph has
    # detached radicals. Require both the optical and the textual boundary.
    def bracket(run):
        l, t, r, b = run
        return b-t >= .68*span and r-l <= .42*span

    prev_bracket = bracket(runs[j-1])
    next_bracket = bracket(runs[j+1])
    gap = a - runs[j-1][2]
    slots = []
    for i in idx[1:]:
        if not near(i, True):
            continue
        if text[i] in _CLOSE and next_bracket and _takes_suffix(text, i):
            slots.append(i)
        elif _takes_prefix(text, i) and text[i] not in _OPEN and (
                (prev_bracket and text[i-1] in _OPEN) or
                (text[i-1].isspace() and gap >= .22*span)):
            slots.append(i)
    if slots:
        return (slots[0], slots[0]) if len(slots) == 1 else None

    # An omitted inline star is riskier than a visibly misread symbol. Require
    # the extra run, agreement on position and a clear word/phrase boundary.
    if 1 <= run_count - len(idx) <= remaining and j < len(idx):
        i = idx[j]
        prev = text[i-1]
        if text[idx[j-1]] in _ALIASES or text[idx[j-1]] == "*":
            return None
        if text[i] in _CLOSE and _takes_suffix(text, i) and near(i, True):
            return i, i
        if (not prev.isalpha() or unicodedata.east_asian_width(prev) in ("W", "F")) and (
                _takes_prefix(text, i) and near(i, True)):
            return i, i
    return None


def propose(image, ocr, reader=None):
    """Non-mutating proposals in original OCR line order; reader is not needed."""
    if image is None or not image.size:
        return []
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    height, width = gray.shape
    boxes, texts = ocr.get("rec_boxes", ()), ocr.get("rec_texts", ())
    out = []
    for i, (box, old) in enumerate(zip(boxes, texts)):
        if not isinstance(old, str) or not old.strip() or len(box) != 4:
            continue
        x, y, r, b = (int(round(float(t))) for t in box)
        x, y, r, b = max(0, x), max(0, y), min(width, r), min(height, b)
        if b - y < 9 or r - x < 5:
            continue
        # Walk left to right so a recovered omission contributes to the width
        # and character-count checks for subsequent stars on the same line.
        new = old
        scores = []
        last = -1
        candidates = list(_segments(gray, x, y, r, b))
        for k, (runs, j, span, score) in enumerate(candidates):
            edit = _locate(new, runs, j, span, len(candidates)-k)
            if edit is None or edit[0] <= last:
                continue
            a, u, z, v = runs[j]
            if (a < x or z > r) and len(boxes) > 1:
                # A star between two adjacent OCR boxes may be either a suffix
                # or a prefix. Only the uniquely nearer box may claim it.
                cx, cy = (a+z)/2, (u+v)/2
                distance = max(x-cx, cx-r, 0)
                if any(n != i and len(other) == 4 and other[1] <= cy < other[3]
                       and max(other[0]-cx, cx-other[2], 0) <= distance + .07*span
                       for n, other in enumerate(boxes)):
                    continue
            last, end = edit
            new = new[:last] + "*" + new[end:]
            scores.append(score)
        if scores:
            out.append(dict(i=i, old=old, new=new, score=min(scores)))
    return out
