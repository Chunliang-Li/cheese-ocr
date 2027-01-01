"""Conservative image hints for BGR uint8 pages. Boxes are xyxy with exclusive ends."""

import cv2
import numpy as np


_SIDE = 480  # Fixed preview resolution; the original bounds always come from image.shape.


def _sparse_boxes(image, ocr):
    """Return normalized geometry only for sparse, well-formed OCR input."""
    if (not isinstance(image, np.ndarray) or image.dtype != np.uint8 or
            image.ndim != 3 or image.shape[2] != 3 or min(image.shape[:2]) < 128 or
            not isinstance(ocr, dict)):
        return None
    h, w = image.shape[:2]
    raw = ocr.get("rec_boxes", ())
    texts = ocr.get("rec_texts", ())
    try:
        if len(raw) > 28 or (len(texts) and len(texts) != len(raw)):
            return None
        if sum(len(t) for t in texts) > 200:
            return None
        boxes = np.asarray(raw, dtype=np.float32).reshape(len(raw), 4) / (w, h, w, h)
    except (TypeError, ValueError, OverflowError):
        return None
    size = boxes[:, 2:] - boxes[:, :2]
    if not ((boxes >= 0).all() and (boxes <= 1).all() and (size > 0).all()):
        return None
    # Veto paragraphs, long vertical columns and dense tables before pixel work.
    if (size.max(axis=1) > .56).sum() >= 3 or (size[:, 0] * size[:, 1]).sum() > .33:
        return None
    return boxes


def _barcode(gray):
    # Stable light/dark stripes spanning 4% of the page, densely grouped.
    kernel = np.ones((_SIDE // 25, 1), np.uint8)
    for view in (gray, gray.T):
        dark = cv2.dilate(view, kernel) < 155
        light = cv2.erode(view, kernel) > 195
        edges = (dark[:, 1:] & light[:, :-1]) | (dark[:, :-1] & light[:, 1:])
        counts = cv2.boxFilter(edges.astype(np.uint8), cv2.CV_16U, (_SIDE // 3, 1),
                               normalize=False, borderType=cv2.BORDER_CONSTANT)
        if counts.max() >= 16:
            return True
    return False


def _photo(gray):
    # Require continuous tones and texture throughout, not a few isolated strokes.
    if cv2.countNonZero(cv2.inRange(gray, 25, 230)) < .74 * gray.size:
        return False
    # Flat gradients have no detail; random noise loses nearly all variance
    # at thumbnail scale; line art and checkerboards have too few occupied tones.
    contrast = cv2.meanStdDev(gray)[1].item()
    if contrast < 19 or cv2.mean(cv2.absdiff(gray, cv2.blur(gray, (5, 5))))[0] < 2:
        return False
    coarse = cv2.resize(gray, (20, 20), interpolation=cv2.INTER_AREA)
    if cv2.meanStdDev(coarse)[1].item() < .30 * contrast:
        return False
    hist = cv2.calcHist([gray], [0], None, [32], [0, 256])
    if np.count_nonzero(hist > .01 * gray.size) < 9:
        return False
    tiles = cv2.resize(gray, (320, 320)).astype(np.float32).reshape(10, 32, 10, 32)
    return (tiles.std(axis=(1, 3)) > 7).mean() >= .72


def classify(image, ocr):
    """Whole-page hint or None. Keep original OCR for review, even on a hit."""
    boxes = _sparse_boxes(image, ocr)
    if boxes is None:
        return None
    h, w = image.shape[:2]
    sizes = boxes[:, 2:] - boxes[:, :2]
    large_title = ((sizes.min(axis=1) >= .10) & (sizes.max(axis=1) >= .45) &
                   (sizes.max(axis=1) >= 1.8 * sizes.min(axis=1))).any()
    preview = cv2.resize(image, (_SIDE, _SIDE))
    b, g, r = cv2.split(preview)
    chroma = cv2.max(cv2.max(b, g), r) - cv2.min(cv2.min(b, g), r)
    gray = cv2.cvtColor(preview, cv2.COLOR_BGR2GRAY)
    if (chroma > 36).mean() >= .65 and (large_title or _barcode(gray)):
        reason = "大面积彩色底图、稀疏文字与" + ("超大标题框" if large_title else "密集条码纹理")
        return {"kind": "cover", "box": [0, 0, w, h], "reason": reason}
    if len(boxes) > 1 or (sizes > .12).any() or any(len(t) > 4 for t in ocr.get("rec_texts", ())):
        return None
    if _photo(gray):
        return {"kind": "image", "box": [0, 0, w, h],
                "reason": "几乎无文字，连续灰阶与局部纹理覆盖全页"}
    return None


def suggest_image(image, ocr):
    """Optional additive photo on sparse mixed pages. Never replace text with it."""
    boxes = _sparse_boxes(image, ocr)
    if boxes is None or not len(boxes):
        return None
    h, w = image.shape[:2]
    gray = cv2.cvtColor(cv2.resize(image, (_SIDE, _SIDE)), cv2.COLOR_BGR2GRAY)
    density = cv2.blur(cv2.inRange(gray, 0, 211), (7, 7))
    mask = cv2.morphologyEx((density > 191).astype(np.uint8), cv2.MORPH_OPEN,
                            np.ones((9, 9), np.uint8))
    regions = cv2.connectedComponentsWithStats(mask)[2][1:]
    for x, y, dx, dy, n in sorted(regions.tolist(), key=lambda row: -row[-1]):
        if not (.06 <= dx * dy / gray.size <= .48 and n >= .86 * dx * dy):
            continue
        if min(dx, dy) < .15 * _SIDE or not _photo(gray[y:y + dy, x:x + dx]):
            continue
        # Pad back the opening margin and reject even small overlaps with OCR.
        x1, y1 = max(0, (x - 2) * w // _SIDE), max(0, (y - 2) * h // _SIDE)
        x2 = min(w, ((x + dx + 2) * w + _SIDE - 1) // _SIDE)
        y2 = min(h, ((y + dy + 2) * h + _SIDE - 1) // _SIDE)
        if any(a * w < x2 and c * w > x1 and b * h < y2 and d * h > y1 for a, b, c, d in boxes):
            continue
        return {"kind": "image", "box": [x1, y1, x2, y2],
                "reason": "矩形连续调照片区，与文字框无交叠；仅附图，保留原文"}
    return None
