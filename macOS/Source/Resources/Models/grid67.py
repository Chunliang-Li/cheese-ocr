"""Conservative, OCR-box-only recovery of open vocabulary grids.

No cuts in recognized strings: every nonempty detection stays a single run.
An ambiguous band is left to the existing paragraph/line layout.
"""
from bisect import bisect_right
from collections import namedtuple
from math import isfinite
from statistics import median
from unicodedata import category, east_asian_width, name


_Item = namedtuple("_Item", "left top right bottom i")
_Row = namedtuple("_Row", "items y height")


def _rows(items):
    # OCR may pad a phonetic transcription far more than its headword. Use
    # vertical overlap with the original anchor, not a growing union of boxes.
    band = []
    for q in sorted(items, key=lambda a: a.top + a.bottom):
        if band:
            a = band[0]
            overlap = min(q.bottom, a.bottom) - max(q.top, a.top)
            if overlap < .52 * min(q.bottom - q.top, a.bottom - a.top):
                yield _row(band)
                band = []
        band.append(q)
    if band:
        yield _row(band)


def _row(items):
    return _Row(sorted(items), median((q.top + q.bottom) / 2 for q in items),
                median(q.bottom - q.top for q in items))


def _groups(items):
    # Split on prose, titles or a large vertical break. Do not quantize to a
    # fixed pitch: sparse and close-set rows can occur in the same word list.
    group = []
    for row in _rows(items):
        parts = row.items
        split = any(b.left - a.right >= .72 * row.height for a, b in zip(parts, parts[1:]))
        if group and (not split or row.y - group[-1].y > 3.8 * max(row.height, group[-1].height)):
            yield group
            group = []
        if split:
            group.append(row)
    if group:
        yield group


def _matrix(rows, h):
    # A separator must be white space across *all* rows, including headings.
    # This leaves missing cells in their column rather than shifting a row.
    spans = []
    for q in sorted(q for row in rows for q in row.items):
        if spans and q.left - spans[-1][1] < .65 * h:
            spans[-1][1] = max(spans[-1][1], q.right)
        else:
            spans.append([q.left, q.right])
    cols = len(spans)
    if not 3 <= cols <= 2000 or cols * len(rows) > 50000:
        return
    starts = [left for left, _ in spans]
    matrix = []
    for row in rows:
        cells = [[] for _ in spans]
        for q in row.items:
            cell = cells[bisect_right(starts, q.left) - 1]
            # A large internal gap indicates a collapsed or staggered column.
            if cell and q.left - cell[-1].right >= h:
                return
            cell.append(q)
        occupied = sum(map(bool, cells))
        if occupied < max(2, .55 * cols):
            return
        matrix.append(cells)
    return spans, matrix


def _value(cell, texts):
    return "".join(texts[q.i] for q in cell).strip()


def _marker(s):
    # Numbered / bullet / lettered outlines are not multi-column word lists.
    token = s.split(maxsplit=1)[0]
    if not any(ch.isalpha() and not ch.isnumeric() for ch in token):
        return True
    if "BULLET" in name(token[0], "") or category(token[0]) == "No":
        return True
    # A marker and its text can share a single OCR box, with no space.
    if category(token[0]) == "Ps":
        token = token[1:]
    end = 0
    while end < len(token) and token[end].isnumeric():
        end += 1
    if end:
        return end < len(token) and category(token[end]).startswith("P")
    # Do not mistake consonant + apostrophe for a lettered list.
    return (len(token) >= 2 and token[0].isascii() and token[0].isalpha()
            and (category(token[1]) == "Pe" or
                 name(token[1], "").endswith(("FULL STOP", "IDEOGRAPHIC COMMA"))))


def _short(s):
    # Ignore combining marks in the length check. Never normalize the run.
    width = sum(2 if east_asian_width(ch) in "WF" else 1 for ch in s
                if not category(ch).startswith("M") and not ch.isspace())
    return width <= 24 and len(s.split()) <= 5


def _header(rows, matrix, texts):
    first = matrix[0]
    if not first[0] and all(first[1:]):
        return 1
    if len(rows) < 4 or not all(first):
        return 0
    # A full first row needs extra evidence: typography, gap, or at least
    # two columns switching from wide-script labels to narrow-script data.
    pitch = median(b.y - a.y for a, b in zip(rows[1:], rows[2:]))
    if (rows[1].y - rows[0].y > 1.35 * pitch or
            rows[0].height > 1.2 * median(row.height for row in rows[1:])):
        return 1

    def wide(cell):
        return any(east_asian_width(ch) in "WF" and ch.isalpha() for ch in _value(cell, texts))

    changes = sum(wide(col[0]) and not any(wide(c) for c in col[1:]) for col in zip(*matrix))
    return int(changes >= 2)


def _regular(body, texts, h):
    if len(body) < 3 or sum(all(row) for row in body) < 2:
        return False
    keys = [_value(row[0], texts) for row in body if row[0]]
    if sum(_marker(key) for key in keys) * 2 >= len(keys):
        return False
    # Test each column independently for left, centre or right alignment.
    # Width alone cannot distinguish short text from a list of fragments.
    widths = []
    for col in zip(*body):
        extents = [(c[0].left, max(q.right for q in c)) for c in col if c]
        if len(extents) < .65 * len(body):
            return False
        positions = [(l, (l + r) / 2, r) for l, r in extents]
        if min(max(p) - min(p) for p in zip(*positions)) > .85 * h:
            return False
        widths.extend(r - l for l, r in extents)
    return max(widths) <= 10 * h and median(widths) <= 4.5 * h


def _edges(spans, limit, pad):
    return ([max(0, spans[0][0] - pad)] +
            [(a[1] + b[0]) / 2 for a, b in zip(spans, spans[1:])] +
            [min(limit, spans[-1][1] + pad)])


def _table(rows, texts, width, height, protected):
    if not 3 <= len(rows) <= 2000:
        return
    h = median(row.height for row in rows)
    if h < 1 or any(not .55 * h <= row.height <= 1.8 * h for row in rows):
        return
    if any(not .72 * h <= b.y - a.y <= 3.8 * h for a, b in zip(rows, rows[1:])):
        return
    grid = _matrix(rows, h)
    if not grid:
        return
    spans, matrix = grid
    header = _header(rows, matrix, texts)
    if not _regular(matrix[header:], texts, h):
        return
    if not all(_short(_value(c, texts)) for row in matrix for c in row if c):
        return
    bands = [(min(q.top for q in row.items), max(q.bottom for q in row.items)) for row in rows]
    if any(a[1] - b[0] > .32 * h for a, b in zip(bands, bands[1:])):
        return
    xs = _edges(spans, width, .5 * h)
    ys = _edges(bands, height, .2 * h)
    # Reject the entire candidate, even if a reserved figure only falls in
    # a gutter. Never repurpose a subset of a model or ruled table.
    if any(l < xs[-1] and r > xs[0] and t < ys[-1] and b > ys[0] for l, t, r, b in protected):
        return
    cells = [dict(r=r, c=c, rs=1, cs=1, align="center",
                  runs=[dict(i=q.i, line=0) for q in cell])
             for r, row in enumerate(matrix) for c, cell in enumerate(row)]
    return dict(kind="table", source="geometry", borderless=True,
                borderless_sides=["left", "right"], header_rows=header,
                box=[xs[0], ys[0], xs[-1], ys[-1]], xs=xs, ys=ys, cells=cells,
                em=round(.78 * h, 2))


def detect(image, boxes, texts, protected=()):
    """Return extra tables only. Coordinates and run indices refer to the page."""
    if (not hasattr(image, "shape") or len(image.shape) < 2 or boxes is None
            or texts is None or len(boxes) != len(texts)):
        return []
    height, width = map(int, image.shape[:2])
    items = []
    try:
        reserved = [tuple(map(float, rect)) for rect in protected if rect is not None]
        if any(len(rect) != 4 or not all(map(isfinite, rect)) for rect in reserved):
            return []
        for i, (box, text) in enumerate(zip(boxes, texts)):
            if not isinstance(text, str) or not text.strip():
                continue
            l, t, r, b = map(float, box)
            if not (0 <= l < r <= width and 0 <= t < b <= height):
                return []
            items.append(_Item(l, t, r, b, i))
    except (TypeError, ValueError, OverflowError):
        return []
    result = []
    for group in _groups(items):
        grid = _table(group, texts, width, height, reserved)
        if grid:
            result.append(grid)
            reserved.append(grid["box"])
    return result
