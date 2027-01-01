"""Conservative, image-backed repair of a legacy aspirated onset.

The classifier recognises an isolated raised sloping stroke, not a phone.
Only a unique stroke between two letter bodies at a plausible onset/rime
boundary can change the text. No re-decoding or tone normalisation here.
"""

from functools import lru_cache
from pathlib import Path
import re
import unicodedata

import cv2
import numpy as np


MARK = "′"
_MODEL = Path(__file__).with_suffix(".npz")
_MIN_SCORE, _STRICT_SCORE = .82, .86
_ONSETS = re.compile("ts|tɕ|tʂ|tʃ|ʈʂ|[ptkʈʦʧʨ]")
_VOWELS = "aeiouyüɐɑɒæɛœøɵəɘɤɚɜɞɝɨɪɔɯʊʉʌʏɶɿʅɷɩɥjw"
_NUM = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_TONE = "˥˦˧˨˩"
_PUNCT = "'‘’“”`´＇,，、.·:：;；\x22"
_SLASH = "/／∕⁄"
_ACUTE = ("\u0301", "\u0341")
_SPURIOUS = _NUM + _TONE + _PUNCT + _SLASH + "0123456789"
_CONTEXT = re.compile("[" + _NUM + _TONE + "ŋɲœæ\u0250-\u02af]")
_CLOSING = {"[": "]", "［": "］", "〔": "〕", "/": "/", "【": "】"}


def _slots(text):
    """Produce exclusive offsets into the original (not normalised) line."""
    for match in _ONSETS.finditer(text):
        start, left = match.span()
        if start and (text[start - 1].isalpha() and ord(text[start - 1]) < 0x3000
                      or unicodedata.combining(text[start - 1])):
            continue
        # Never reinterpret explicit ʰ, ʼ, stress or a prime. An isolated
        # acute or slash additionally requires a clear inter-letter gutter.
        right = left
        while right < len(text) and right - left < 5:
            c = text[right]
            if c not in _SPURIOUS + " \t\u2009\u3000" and not unicodedata.combining(c):
                break
            right += 1
        if right >= len(text) or text[right] not in _VOWELS:
            continue
        gap = text[left:right]
        stray = "".join(c for c in gap if c in _SPURIOUS)
        acute = gap.strip() in _ACUTE
        if len(stray) > 1 or (gap.strip() and not stray and not acute):
            continue
        if stray and gap.strip() != stray and stray not in _NUM + _TONE:
            continue
        before, tail = text[max(0, start-8):start].rstrip(), text[right:right + 16]
        slash = bool(stray) and stray in _SLASH
        if (acute or slash) and before.endswith(("ˈ", "ˌ", "ʼ", "ʻ")):
            continue
        if slash and stray in tail and not before.endswith(stray):
            continue  # possible opening slash of a separate transcription
        if stray and stray in _PUNCT:
            # A matching right mark is more likely a quotation than OCR noise.
            if any(c in tail for c in "'’”\x22＇"):
                continue
        bracket = before[-1:] in _CLOSING and _CLOSING[before[-1]] in tail
        raised = bool(stray) and stray in _NUM + _TONE
        if not (bracket or _CONTEXT.search(match[0] + tail.split()[0]) or
                raised and all(c in _VOWELS for c in tail.split()[0])):
            continue
        yield left, right


def _width(c):
    if unicodedata.combining(c):
        return 0.
    if c.isspace():
        return .25
    if c in _NUM + _TONE + "tilj[]()/":
        return .33
    if ord(c) >= 0x3000:
        return 1.
    return .52


def _anchors(text, slots, xmin, xmax):
    """Approximate horizontal priors, counting a lost mark as a narrow glyph."""
    prefix = 0.
    cursor = 0
    positions = []
    for left, right in slots:
        prefix += sum(map(_width, text[cursor:left]))
        gap = .26 + sum(_width(c) for c in text[left:right] if c.isspace())
        positions.append(prefix + gap/2)
        prefix += gap
        cursor = right
    scale = (xmax - xmin) / (prefix + sum(map(_width, text[cursor:])))
    return [xmin + p * scale for p in positions], scale


def _features(chip):
    """Shared train/inference descriptor for one tight, white-on-black glyph."""
    h, w = chip.shape
    a = cv2.resize(chip.astype(np.float32), (12, 12), interpolation=cv2.INTER_AREA)
    a /= max(1., float(a.max()))
    y = (np.arange(12, dtype=np.float32) - 5.5) / 12
    x = y * (w / h)
    rows = a.sum(axis=1)
    centers = (a @ x) / np.maximum(rows, 1.e-4)
    # The sign of the principal slant distinguishes a prime from a grave.
    slope = -float(y @ centers) / float(y @ y)
    residual = centers + slope * y - centers.mean()
    spread = ((a * (x - centers[:, None]) ** 2).sum(axis=1) / np.maximum(rows, 1.e-4)) ** .5
    stats = [slope, w/h, a.mean(), rows.max(), rows.std(), residual.std(),
             np.max(abs(residual)), spread.mean(), spread.max(), spread.std()]
    return np.concatenate((np.asarray(stats, np.float32), centers, residual,
                           spread, rows, a.sum(axis=0), a.ravel()))


@lru_cache(maxsize=1)
def _model():
    with np.load(_MODEL, allow_pickle=False) as data:
        return tuple(data[k] for k in ("root", "feature", "threshold", "left", "right", "prob"))


def _predict(features):
    """Evaluate the exported forest with NumPy only; leaf transitions are self-loops."""
    root, feature, threshold, left, right, prob = _model()
    features = np.asarray(features, np.float32)
    rows = np.arange(len(features))[:, None]
    nodes = root[None, :]
    for _ in range(32):  # exported depth is 13; reject cyclic data
        below = features[rows, feature[nodes]] <= threshold[nodes]
        new = np.where(below, left[nodes], right[nodes])
        if np.array_equal(new, nodes):
            return prob[new].mean(axis=1)
        nodes = new
    raise ValueError("Invalid aspiration model tree depth")


def _chip(ink, labels, label, box):
    x, y, w, h, _ = box
    patch = ink[y:y+h, x:x+w].copy()
    ids = labels[y:y+h, x:x+w]
    patch[(ids != 0) & (ids != label)] = 0
    return patch


def _flanked(box, boxes, mask, em, gutter, dotted, spaced):
    """The stroke must stand alone above a gap, never over a letter."""
    x, y, w, h, area = box
    cx, cy = x + w/2, y + h/2
    below = mask[y+h:y+h+round(.52*em), x+w//4:x+w-w//4]
    if cv2.countNonZero(below) > max(1, area * .22):
        return False
    reach = (1.55 if spaced else 1.1)*em
    left = right = None
    for other in boxes:
        u, v, a, d, ink = other
        center = u + a/2
        if other == box or abs(center - cx) > reach:
            continue
        if d >= .27 * em and v+d > y+h+.09*em and v < cy+.44*em:
            if center < cx and (left is None or u+a > left[0]+left[2]):
                left = other
            elif center > cx and (right is None or u < right[0]):
                right = other
        # Veto two arms of a double quote, including the case where a
        # spurious digit has been recognised in place of *both* arms.
        elif (abs(center-cx) < min(.48*em, 1.5*h) and abs(v+d/2-cy) < .44*h
              and d >= .53*h and ink >= .3*area):
            # A dot belonging to the next /i/ is backed by its own stem.
            if dotted and center > cx and d < .24*em and any(
                abs(z+b/2-center) < .09*em and 0 < k-v-d < .22*em and j > .30*em
                for z, k, b, j, _ in boxes
            ):
                continue
            return False
    if left is None or right is None:
        return False
    l, t, lw, lh, _ = left
    r, q, _, rh, _ = right
    # Separate sorts in old type can have substantial side bearings. The
    # mark should lie in the gap between the *nearest* letter bodies; in a
    # wide gap require evidence on both sides rather than a fixed pitch.
    near, far = sorted((cx-l-lw, r-cx))
    if near < -.08*em or far > max(.50*em, 3*near + .30*em):
        return False
    if cy > q+.25*rh or y+h > q+.70*rh or h > min(lh, rh)*1.02:
        return False
    if gutter:
        if x <= l+lw or x+w > r or cv2.countNonZero(mask[y+h:y+h+lh, x:x+w]) > 1:
            return False  # genuine accent, not wholly inside the gap
        if any(l <= u+a/2 <= l+lw and v+d <= t+1 and ink >= 2
               for u, v, a, d, ink in boxes):
            return False  # there is a second, genuine diacritic over the base
    return True


def _strokes(gray, text, slots):
    # Keep an original grayscale chip for classification, even for faint ink.
    if int(gray.max()) - int(gray.min()) < 30:
        return []
    ink = cv2.subtract(int(gray.max()), gray)
    # Do not resegment just the dark cores: a full slash can break into
    # several apparent primes when a low-contrast stroke loses pixels.
    _, mask = cv2.threshold(ink, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    return _components(ink, mask, text, slots)


def _joined(boxes, labels, top, em):
    """Keep both halves of a broken raised mark, including a real digit 7.

    Classifying only its diagonal fragment could manufacture aspiration.
    Reunite vertically adjacent ink without drawing any missing pixels.
    """
    high = [(i, box) for i, box in boxes if box[1]+box[3] < top+.66*em]
    removed = set()
    for i, box in high:
        if i in removed:
            continue
        x, y, w, h, area = box
        matches = [(j, b) for j, b in high if j not in removed and
                   0 <= b[1]-y-h <= .16*em and b[1]+b[3]-y <= .58*em and
                   max(x, b[0])-min(x+w, b[0]+b[2]) <= .05*em]
        if not matches:
            continue
        # In a broken double quote, rejoin the best horizontal overlap
        # first. The two resulting arms are then vetoed by _flanked.
        j, (u, v, a, d, ink) = max(
            matches, key=lambda hit: min(x+w, hit[1][0]+hit[1][2])-max(x, hit[1][0])
        )
        region = labels[v:v+d, u:u+a]
        region[region == j] = i
        box[:] = [min(x, u), y, max(x+w, u+a)-min(x, u), v+d-y, area+ink]
        removed.add(j)
    return [(i, b) for i, b in boxes if i not in removed]


def _chisel_view(chip, desc):
    """Normalize the slant of a straight tapered prime, not a curled apostrophe.

    A slash is typically uniform in weight. Reject broken ink or a hook, and
    require a much thinner lower end before trying the same forest a second time.
    """
    slope, ratio, density, _, _, curve, _, spread, _, variation = desc[:10]
    if not (chip.shape[0] >= 8 and .18 < slope < .44 and ratio > .40 and density > .37
            and curve < .015 and spread > .075 and variation < .028):
        return None
    if chip.max(axis=1).min() < .35 * chip.max():
        return None
    ink = (desc[-144:].reshape(12, 12) * 255).astype(np.uint8)
    weight = ink.sum(axis=1)
    if not .40 * weight[1:5].sum() < weight[7:11].sum() < .75 * weight[1:5].sum():
        return None
    # Work in em coordinates, then restore the physical aspect ratio for scoring.
    shift = 12 * .22 / ratio
    affine = np.float32([[1, -shift / 12, shift], [0, 1, 0]])
    slant = cv2.warpAffine(ink, affine, (12 + round(shift), 12))
    projected = cv2.resize(slant, (round(slant.shape[1] * ratio * 2), 24), interpolation=cv2.INTER_CUBIC)
    return _features(projected)


def _components(ink, mask, text, slots):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    boxes = [(i, box) for i, box in enumerate(stats.tolist()[1:], 1) if box[4] >= 2]
    bodies = [b for _, b in boxes if b[3] >= .18*ink.shape[0] and b[4] >= 4]
    if len(bodies) < 2:
        return []
    xmin, xmax = min(b[0] for b in bodies), max(b[0]+b[2] for b in bodies)
    top, bottom = min(b[1] for b in bodies), max(b[1]+b[3] for b in bodies)
    em = bottom - top
    boxes = _joined(boxes, labels, top, em)
    anchors, scale = _anchors(text, slots, xmin, xmax)
    radius = min(.55*em, .44*scale + .018*(xmax-xmin))
    parts = [b for _, b in boxes]
    hits = []
    for label, box in boxes:
        x, y, w, h, area = box
        if not (max(4, .10*em) <= h <= .58*em and 2 <= w <= 1.62*h
                and area >= max(5, .11*w*h) and y+h/2 < top+.49*em):
            continue
        near = [j for j, p in enumerate(anchors) if abs(p - x-w/2) < radius]
        if len(near) != 1:
            continue
        left, right = slots[near[0]]
        gap = text[left:right]
        gutter = any(unicodedata.combining(c) or c in _SLASH for c in gap)
        spaced = any(c.isspace() for c in gap)
        if not _flanked(box, parts, mask, em, gutter, text[right] in "ij", spaced):
            continue
        chip = _chip(ink, labels, label, box)
        desc = _features(chip)
        if desc[0] < .15:
            continue
        # In particular, do not regularise ordinary apostrophes from a
        # marginal or tiny image. Lost marks also need stronger evidence.
        strict = gutter or not gap.strip() or any(c in _PUNCT for c in gap)
        hits.append((left, right, _STRICT_SCORE if strict else _MIN_SCORE, desc, _chisel_view(chip, desc)))
    return hits


def propose(image, ocr, reader=None):
    """Return whole-line proposals without mutating image, OCR data or reader."""
    if image is None or not MARK or not ocr:
        return []
    height, width = image.shape[:2]
    texts = ocr.get("rec_texts", ())
    pending = []
    for i, (text, box) in enumerate(zip(texts, ocr.get("rec_boxes", ()))):
        if not isinstance(text, str) or not text:
            continue
        slots = list(_slots(text))
        if not slots:
            continue
        x, y, r, b = map(round, box)
        x, y, r, b = max(0, x), max(0, y), min(width, r), min(height, b)
        if b-y < 9 or r-x < 9:
            continue
        crop = image[y:b, x:r]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
        for left, right, threshold, features, alternate in _strokes(gray, text, slots):
            pending.append((i, left, right, threshold, features, alternate))
    if not pending:
        return []
    scores = _predict([p[4] for p in pending])
    retry = [j for j, p in enumerate(pending) if p[5] is not None and .35 < scores[j] < p[3]]
    if retry:
        for j, score in zip(retry, _predict([pending[j][5] for j in retry])):
            if score >= .94:
                scores[j] = score
    accepted = {}
    for (i, left, right, threshold, _, _), score in zip(pending, scores):
        if score >= threshold:
            accepted.setdefault(i, []).append((left, right, float(score)))
    result = []
    for i, changes in accepted.items():
        if len({l for l, _, _ in changes}) != len(changes):
            continue  # ambiguous alignment: more than one stroke for a slot
        old = new = texts[i]
        for left, right, _ in sorted(changes, reverse=True):
            new = new[:left] + MARK + new[right:]
        if new != old:
            result.append(dict(i=i, old=old, new=new, score=min(c[2] for c in changes)))
    return result
