"""Conservative U+201C -> U+2018 repair using raw letter positions, not OCR text alone."""
import unicodedata as ud
import cv2
from .ink47 import dark

# Longest first. A Latin word ending in a consonant is not an onset.
ONSETS = ("ts", "tɕ", "tʂ", "tʃ", "ʈʂ", "p", "t", "k", "ʈ", "ʦ", "ʧ", "ʨ")
RIME = frozenset("aeiouyüɐɑɒæɛœøɵəɘɤɚɜɞɝɨɪɔɯʊʉʌʏɶɿʅɹɻɕŋɲmnljwɥɰɣɭɷ")
END = frozenset("]〕）】〉)/,，、;；。:：.≠=＝≡≈≢≅÷±→←<>～~")


def candidates(text):
    """Return offsets in the original string. Do not normalize its spaces or combining marks."""
    if "“" not in text:
        return []
    out = []
    for i, char in enumerate(text):
        if char != "“":
            continue
        left = text[:i].rstrip()
        onset = next((s for s in ONSETS if left.endswith(s)), None)
        if not onset:
            continue
        prefix = left[:-len(onset)]
        if prefix and prefix[-1].isalpha() and ord(prefix[-1]) < 0x3000:
            continue
        tail = text[i+1:].lstrip()
        # Reserve a closing quote for a preceding opening quote only if it
        # directly encloses this syllable, as in “k“i”. Protect nested pairs.
        if "”" in tail.partition("“")[0]:
            if not prefix.rstrip().endswith("“") or tail.count("”") > tail.count("“") + 1:
                continue
        if tail and tail[0] not in RIME and tail[0] not in END:
            if not (ud.category(tail[0]) == "Mn" and len(tail) > 1 and tail[1].isalpha() and ord(tail[1]) < 0x3000):
                continue
        out.append(i)
    return out


def components(image):
    gray, mask = dark(image)
    stats = cv2.connectedComponentsWithStats(mask, connectivity=8)[2]
    return gray, mask, stats[1:].tolist()


def companion(gray, mask, box):
    """Detect the second arm even when attached to a tall letter or broken into specks."""
    l, top, w, height, area = box
    h, width = mask.shape
    end = l+w
    radius = min(round(.35*h),round(1.45*height))
    center = l + .5*w
    right = min(width, round(center+radius))
    left = max(0, round(center-radius))
    own = gray[top:top+height, l:end]
    lo = cv2.minMaxLoc(own)[0]
    paper = cv2.minMaxLoc(gray)[1]
    if height <= 3 and cv2.countNonZero(cv2.bitwise_not(mask)^gray) == 0:
        return True
    # A fused double stroke can retain two dark peaks separated by a gray valley.
    if w >= 3:
        energy = paper - own.mean(axis=0)
        for i in range(1,w-1):
            shoulder = min(energy[:i].max(),energy[i+1:].max())
            if shoulder > .29*(paper-lo) and energy[i] < .73*shoulder:
                return True
    # Count rows, not connected components: a neighbour can touch the following letter.
    cut = paper - .41*(paper-lo)
    for start, stop in ((left, l),(end, right)):
        if stop <= start:
            continue
        strip = gray[top:top+height, start:stop]
        darkrows = strip.min(axis=1) < cut
        if darkrows.sum() >= .60*height and darkrows[height//2:].any():
            return True
    return False


def single(strokes, stream, j):
    """Find one elevated, narrow, independent stroke; veto a similar neighbouring stroke."""
    gray, mask, boxes = strokes
    h, width = mask.shape
    char, x, _ = stream[j]
    if char != "“" or not j:
        return None
    before = stream[j-1][1]
    after = stream[j+1][1] if j+1 < len(stream) else width
    near = []
    for b in boxes:
        l, top, w, height, area = b
        mid = l + .5*w
        if abs(mid-x) > .15*h or not (before+.065*h < mid < after):
            continue
        if not (.095*h <= height <= .375*h and top <= .395*h and top+height <= .65*h):
            continue
        if height < 3 or not (.22 <= w/height <= .86) or area < max(3, .25*w*height):
            continue
        near.append((abs(mid-x),b))
    if not near:
        return None
    _, chosen = min(near)
    l, top, w, height, area = chosen
    mid = l + .5*w
    # An i or j dot, an accent or a broken ascender often has ink directly below.
    bottom = top+height
    below = mask[bottom:min(h,bottom+round(.31*h)), l+w//4:l+w-w//4]
    if cv2.countNonZero(below) > max(1, area*.15):
        return None
    for b in boxes:
        if b == chosen:
            continue
        u, y, a, d, ink = b
        distance = abs(u+.5*a-mid)
        if distance > min(.40*h, 1.65*height+.5) or abs(y+.5*d-(top+.5*height)) > .38*height+.5:
            continue
        if .50*height <= d <= 1.85*height and ink >= area*.26:
            return None
    if companion(gray,mask,chosen):
        return None
    return (l, top, l+w, bottom)
