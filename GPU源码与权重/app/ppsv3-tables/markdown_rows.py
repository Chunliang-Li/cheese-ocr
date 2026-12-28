"""Rejoin OCR fragments on one baseline in Markdown only. Never change page coordinates."""
from html import escape
import math
import re
from typing import NamedTuple


class _Piece(NamedTuple):
    index: int
    text: str
    left: float
    top: float
    right: float
    bottom: float

    @property
    def cy(self):
        return (self.top + self.bottom) / 2

    @property
    def height(self):
        return self.bottom - self.top


def _piece(i, text, box):
    if not text or not text.strip() or not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in box):
        return None
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    return _Piece(i, text, *box)


def _same_line(a, b):
    small, large = sorted((a.height, b.height))
    shared = min(a.bottom, b.bottom) - max(a.top, b.top)
    return (small >= large * .52 and shared >= small * .6
            and abs(a.cy - b.cy) <= large * .36)


def _rows(pieces):
    # Compare against a fixed anchor, not the last piece: a staircase must not become one row.
    bands = []
    for p in sorted(pieces, key=lambda x: (x.cy, x.left)):
        if not bands or not _same_line(bands[-1][0], p):
            bands.append([p])
        else:
            bands[-1].append(p)
    for band in bands:
        ordered = sorted(band, key=lambda p: p.left)
        group = []
        for p in ordered:
            if group:
                prev = group[-1]
                h = max(prev.height, p.height)
                gap = p.left - prev.right
                # Do not stitch overlapping detections, vertical runs, or opposite prose columns.
                wide = min(prev.right-prev.left, p.right-p.left) >= 5*h
                prose = min(len(prev.text.strip()),len(p.text.strip())) >= 9
                split = (not _same_line(prev, p) or gap < -.18*h
                         or min(prev.right-prev.left, p.right-p.left) < .35*h
                         or (gap > .85*h and wide and prose)
                         or "\n" in prev.text or "\n" in p.text)
                if split:
                    yield group
                    group = []
            group.append(p)
        yield group


def _line(parts):
    out = [parts[0].text]
    for a, b in zip(parts, parts[1:]):
        # Approximate the original gap in half-em spaces; never butt two words together.
        spaces = max(1, min(8, round(4 * (b.left - a.right) / (a.height + b.height))))
        out.extend((" " * spaces, b.text))
    return "".join(out)


def _plain(texts, pieces):
    # Keep untouched lines in the input reading order. Only sort within a matched row.
    result = list(texts)
    for group in _rows(pieces):
        if len(group) < 2:
            continue
        first = min(p.index for p in group)
        for p in group:
            result[p.index] = None
        result[first] = _line(group)
    return "  \n".join(escape(s) for s in result if s is not None)


def _flat(text):
    return "".join(text.split())


def _inside(block, p):
    return (block.left <= (p.left + p.right) / 2 <= block.right
            and block.top <= p.cy <= block.bottom)


def _fix_block(block, pieces):
    """Only reflow text if it can be accounted for entirely by the original boxes."""
    inner = [p for p in pieces if _inside(block, p)]
    if len(inner) < 2:
        return block.text
    groups = list(_rows(inner))
    if not any(len(g) > 1 for g in groups):
        return block.text
    joined = "  \n".join(_line(g) for g in groups)
    if _flat(block.text) in (_flat(joined), _flat("".join(p.text for p in inner))):
        return joined
    return block.text


# Plain spans may not match content in tables, headings, captions or images.
_RICH = re.compile(r"<(html|table|div|pre|code|figure)\b[^>]*>.*?</\1\s*>|^!\[.*?$|"
                   r"^#{1,6} (?P<title>[^\n]*)$", re.I | re.S | re.M)
_TITLES = {"doc_title", "paragraph_title", "abstract_title", "content_title", "reference_title"}


def _headings(blocks, pieces, md):
    # An isolated row may be classified as a title. Keep its level, and insert
    # spaces only if the original heading accounts for every box on a single row.
    titles = iter(m for m in _RICH.finditer(md) if m["title"] is not None)
    for i, block in enumerate(blocks):
        if block.get("block_label") not in _TITLES:
            continue
        match = next(titles, None)
        if match is None:
            return
        content = (block.get("block_content") or "").strip()
        b = _piece(i, content, block.get("block_bbox"))
        if b is None or _flat(match["title"]) != _flat(content):
            continue
        joined = _fix_block(b, pieces)
        if joined != content and "\n" not in joined:
            yield (*match.span("title"), joined)


def _layout(blocks, pieces, md):
    shadow = _RICH.sub(lambda m: "\0" * len(m[0]), md)
    spans = {}
    items = []
    cursor = 0
    for i, block in enumerate(blocks):
        if block.get("block_label") not in ("text", "ocr"):
            continue
        body = (block.get("block_content") or "").strip()
        b = _piece(i, body, block.get("block_bbox"))
        if b is None:
            continue
        # PaddleX writes consecutive plain blocks verbatim, sometimes with no separator.
        start = shadow.find(body, cursor)
        if start < 0:
            continue
        end = start + len(body)
        before = start == 0 or shadow[start-1] == "\n" or (i-1 in spans and start == cursor)
        following = (blocks[i+1].get("block_content") or "").strip() if i+1 < len(blocks) else ""
        after = end == len(md) or shadow[end] == "\n" or (following and shadow.startswith(following, end))
        if not (before and after):
            continue
        cursor = end
        spans[i] = start, end
        items.append(b._replace(text=_fix_block(b, pieces)))

    # Replacements run backwards so that original span offsets remain valid.
    changes = list(_headings(blocks, pieces, md))
    for group in _rows(items):
        keys = sorted(p.index for p in group)
        adjacent = all(n == k+1 and not md[spans[k][1]:spans[n][0]].strip()
                       for k, n in zip(keys, keys[1:]))
        if adjacent:
            changes.append((spans[keys[0]][0], spans[keys[-1]][1], _line(group)))
        else:
            changes.extend((*spans[p.index], p.text) for p in group)
    for start, end, new in sorted(changes, reverse=True):
        if md[start:end] != new:
            md = md[:start] + new + md[end:]
    return md


def rebuild_markdown(data, md):
    """Use page geometry without modifying raw lines, coordinates or rich MD regions."""
    ocr = data.get("overall_ocr_res") or {}
    texts = ocr.get("rec_texts", [])
    boxes = ocr.get("rec_boxes", [])
    pieces = [p for i, (s, box) in enumerate(zip(texts, boxes)) if (p := _piece(i, s, box))]
    blocks = data.get("parsing_res_list") or []
    if not md.strip() and texts:
        return _plain(texts, pieces)
    if blocks:
        return _layout(blocks, pieces, md)
    if data.get("table_res_list") or len(pieces) < 2:
        return md
    if _RICH.search(md) and _flat(md) != _flat(escape("".join(texts))):
        return md
    return _plain(texts, pieces)
