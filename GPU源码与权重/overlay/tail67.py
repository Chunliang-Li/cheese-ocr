"""Conservative image recheck of an existing numerical IPA tone prefix only."""
from functools import lru_cache
from pathlib import Path
import re

import cv2
import numpy as np


_DIGITS = '⁰¹²³⁴⁵'
_TAIL = re.compile(
    r'\[[^\[\]\n]*[aeiouyAEIOUYɑɐɒæɛəɚɜɞɤɨɪɔœøɵʊʉɯʌʏɶɘɝɿʅɩɷɥ]'
    r'([¹²³⁴⁵]{1,3})([˥˦˧˨˩ŋ]?)\]')


@lru_cache(maxsize=1)
def _model():
    with np.load(Path(__file__).with_suffix('.npz'), allow_pickle=False) as data:
        return [(data['w'+str(i)], data['b'+str(i)]) for i in range(5)]


def _predict(crops):
    """Numpy forward pass. Output classes: pad, digits 1..5, reject."""
    weights = _model()
    x = np.stack([cv2.resize(c, (40, 16)) for c in crops]).astype(np.float32)
    x = x[:, None] / 255
    n = len(crops)
    for w, b in weights[:3]:
        padded = np.pad(x, ((0,0), (0,0), (1,1), (1,1)))
        tiles = np.lib.stride_tricks.sliding_window_view(padded, (3,3), axis=(2,3))
        # Arrange contiguous convolution patches; avoid launching large BLAS pools.
        tiles = tiles.transpose(0,2,3,1,4,5).copy().reshape(n, *x.shape[2:], -1)
        x = np.einsum('nhwk,ck->nhwc', tiles, w.reshape(len(b),-1)) + b
        _, h, width, channels = x.shape
        x = np.maximum(0, x.reshape(n,h//2,2,width//2,2,channels).max(axis=(2,4)))
        x = x.transpose(0,3,1,2)
    ratios = np.array([5*c.shape[1]/c.shape[0] for c in crops], np.float32)
    x = np.column_stack((x.reshape(n,-1), ratios))
    for w, b in weights[3:]:
        x = np.einsum('nk,ck->nc', x, w) + b
        if len(b) != 21:
            x = np.maximum(x, 0)
    x = x.reshape(n,3,7)
    p = np.exp(x - x.max(axis=2, keepdims=True))
    return p / p.sum(axis=2, keepdims=True)


def _bracket(ink):
    # Input mirrored for the left bracket so both hooks point left. Require
    # a continuous stem in the outer third and a visible bottom hook.
    h, w = ink.shape
    counts = ink.sum(axis=0)
    outer = np.flatnonzero(counts > h*.35)
    if not len(outer) or outer[-1] < w*.66:
        return None
    edge = int(outer[-1]) + 1
    start = max(0, edge-round(.12*h))
    x = start + int(counts[start:edge].argmax())
    col = np.flatnonzero(ink[:,x])
    y, z = int(col[0]), int(col[-1])+1
    size = z-y
    if size < 18 or len(col) < size*.94 or np.any(ink[y:z, edge+round(size*.12):]):
        return None
    bottom = ink[z-round(.16*size):z, :x+1].any(axis=0)
    gap = np.flatnonzero(~bottom)
    if not len(gap):
        return None
    tip = int(gap[-1])+1
    if not .11*size <= edge-tip <= .41*size:
        return None
    # A true bar can touch the bottom hook yet remain separate mid-stem.
    stem = ink[y+round(.49*size):y+round(.8*size), tip:edge].mean(axis=0) > .5
    if np.count_nonzero(stem[1:] & ~stem[:-1]) + int(stem[0]) != 1:
        return None
    return y, z, tip, edge-tip


def _crop(gray):
    """Estimate tone box by the two bracket stems, bottom hook and baseline.

    Do not look for connected digits: scans often join them to each other
    and to the top of the right bracket. Baseline ink blocks the crop,
    e.g. for an actual following consonant or full-height tone bar.
    """
    height, width = gray.shape
    if height < 22 or width < height or height > 768:
        return None
    _, mask = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    keep = stats[:, cv2.CC_STAT_AREA] >= max(4, height**2*.0013)
    keep[0] = False
    ink = keep[labels]
    right, left = _bracket(ink), _bracket(ink[:, ::-1])
    if not right or not left:
        return None
    y, z, end, reach = right
    h = z-y
    if abs(reach-left[3]) > max(1, .07*h):
        return None
    if max(abs(y-left[0]), abs(z-left[1])) > .16*h:
        return None
    # Last baseline glyph locates the start of the raised cluster. Reject
    # a narrow sliver after a descending letter, and avoid reading the stem.
    base = ink[y+round(.49*h):y+round(.80*h), :end]
    cols = np.flatnonzero(base.sum(axis=0) >= 2)
    if not len(cols):
        return None
    start = int(cols[-1])+1
    if not .36*h <= end-start <= 1.68*h:
        return None
    top = max(0, y-round(.36*h))
    band = ink[top:y+round(.49*h), start:end]
    rows = np.flatnonzero(band.any(axis=1))
    if not len(rows):
        return None
    u, v = int(rows[0])+top, int(rows[-1])+top+1
    if not (.30*h <= v-u <= .64*h and u <= y+.05*h and v <= y+.47*h):
        return None
    used = np.flatnonzero(ink[u:v, start:end].any(axis=0))
    l, r = start+int(used[0]), start+int(used[-1])+1
    if min(v-u, r-l) < 9 or max(l-start, end-r) > .27*h:
        return None
    if ink[v:y+round(.88*h), l:end].any():
        return None
    black = float(np.percentile(gray[ink], 12))
    white = float(np.percentile(gray, 85))
    if white-black < 75:
        return None
    # A thin bar can survive in the gray image even if Otsu removed it.
    lower = gray[v+round(.09*h):y+round(.82*h), l:end]
    if np.any((lower < white-.23*(white-black)).sum(axis=0) > .14*h):
        return None
    patch = gray[u:v, l:r].astype(np.float32)
    return np.clip((white-patch)*(255/(white-black)), 0, 255).astype(np.uint8)


def _read(patch):
    # Edge contamination from touching vowels or bracket tips must not decide
    # a reading. The posterior is an agreement score, not a calibrated rate.
    probes = [patch, patch[:,1:], patch[:,:-1], cv2.GaussianBlur(patch, (3,3), .55)]
    p = _predict(probes)
    labels = p.argmax(axis=2)
    if np.any(labels != labels[0]) or 6 in labels[0]:
        return None
    digits = ''.join(_DIGITS[int(c)] for c in labels[0]).rstrip('⁰')
    if len(digits) < 2 or '⁰' in digits or digits.endswith('¹'):
        return None  # a final thin 1 may itself be a tone stem
    h, w = patch.shape
    if not .48 <= w / (len(digits)*h) <= .91:
        return None
    confidence = p.max(axis=2)
    if confidence.min() < .99 or confidence.mean(axis=0).min() < .997:
        return None
    # Recheck the terminal shape in isolation: a joined letter (especially
    # Z or S) may look much more like a digit in the context of a run.
    split = round(w * (len(digits)-1) / len(digits))
    isolated = _predict([patch[:,split:], patch[:,split-1:]])
    expected = [_DIGITS.index(digits[-1]), 0, 0]
    if np.any(isolated.argmax(axis=2) != expected) or isolated.max(axis=2).min() < .995:
        return None
    return digits, float(min(confidence.min(), isolated.max(axis=2).min()))


def _clear_repetition(patch):
    # Replacing a transcribed bar is especially risky. A true bar joined
    # to an upper digit may score like a 1 or 4. Require TWO similar glyphs
    # with no continuous right stem, not just a convincing CNN score.
    h, w = patch.shape
    if h < 11:
        return False
    side = patch[round(.12*h):round(.88*h), -round(.23*h):]
    if np.any((side > 98).mean(axis=0) >= .9):
        return False
    a = patch[:, :w//2].astype(np.float32)
    b = patch[:, -(w//2):].astype(np.float32)
    if np.abs(a-b).mean() > 38:
        return False
    a -= a.mean()
    b -= b.mean()
    norm = np.sqrt((a*a).sum() * (b*b).sum())
    return (a*b).sum() > .75*norm


def propose(image, ocr, reader=None):
    """Propose full-line edits without mutating either argument or invoking OCR."""
    result = []
    if (not isinstance(image, np.ndarray) or image.ndim != 3 or image.shape[2] != 3
            or image.dtype != np.uint8):
        return result
    height, width = image.shape[:2]
    for i, (text, box) in enumerate(zip(ocr.get('rec_texts', []), ocr.get('rec_boxes', []))):
        match = _TAIL.fullmatch(text) if isinstance(text, str) else None
        if not match:
            continue
        prefix, extra = match.groups()
        if (len(prefix) == 3 and not extra) or (extra == 'ŋ' and len(prefix) != 2):
            continue
        try:
            x, y, r, b = map(int, box)
        except (ValueError, TypeError, OverflowError):
            continue
        if not (0 <= x < r <= width and 0 <= y < b <= height):
            continue
        patch = _crop(cv2.cvtColor(image[y:b, x:r], cv2.COLOR_BGR2GRAY))
        if patch is None:
            continue
        bar = bool(extra and extra != 'ŋ')
        if bar and not _clear_repetition(patch):
            continue
        reading = _read(patch)
        if not reading:
            continue
        digits, score = reading
        if bar and (len(digits) != 2 or digits[0] != digits[1]):
            continue
        # Keep every existing superscript. At most restore one missing digit,
        # or remove a spurious single bar after a complete multi-digit tone.
        if not digits.startswith(prefix):
            continue
        if digits == prefix:
            if not extra or extra == 'ŋ':
                continue
        elif len(digits) != len(prefix)+1:
            continue
        new = text[:match.start(1)] + digits + ']'
        result.append(dict(i=i, old=text, new=new, score=score))
    return result
