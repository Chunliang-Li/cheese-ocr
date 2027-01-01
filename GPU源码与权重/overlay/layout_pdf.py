"""Draw validated layout_v1 blocks on the visible text-only PDF, never the OCR overlay."""
from __future__ import annotations

from collections import defaultdict
import math
import re
import unicodedata

import pymupdf as pdf


def _attached(text, pos):
    # Keep marks, IPA tie bars and joined sequences with their base, even in vertical labels.
    return (0 < pos < len(text) and
            (unicodedata.category(text[pos]).startswith("M") or text[pos] == "\u200d" or
             text[pos - 1] in "\u035c\u0361\u200d"))


def _lines(runs, texts, slices):
    rows = defaultdict(list)
    for run in runs:
        i, row = run["i"], run.get("line", 0)
        if type(i) is not int or not 0 <= i < len(texts) or type(row) is not int or row < 0:
            raise ValueError("Invalid OCR reference")
        text = texts[i]
        a, b = run.get("a", 0), run.get("b", len(text))
        if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(text) or
                _attached(text, a) or _attached(text, b)):
            raise ValueError("Invalid OCR slice")
        slices[i].append((a, b))
        rows[row].append(text[a:b])
    return ["".join(rows[row]) for row in sorted(rows)]


def _complete(slices, texts, claimed):
    # An index handed back to book_tools suppresses the WHOLE original line.
    for i, parts in slices.items():
        end = 0
        for a, b in sorted(parts):
            if a != end:
                return False
            end = b
        if end != len(texts[i]) or i in claimed:
            return False
    return True


def _metrics(font):
    # Reserve room for the slightly taller fallback font used for IPA and tone letters.
    return max(font.ascender, 1.07), max(-font.descender, .30)


def _paragraph(block, texts, slices, matrix, page, em, font):
    lines = []
    size = em
    ascent, descent = _metrics(font)
    for line in block["lines"]:
        text, = _lines(line["runs"], texts, slices)
        x, y = pdf.Point(line["x"], line["baseline"]) * matrix
        right = line["right"] * matrix.a + matrix.e
        if not (page.x0 <= x < right <= page.x1 + .01 and page.y0 < y < page.y1):
            raise ValueError("Paragraph outside page")
        advance = font.text_length(text, fontsize=1)
        if advance > 0:
            size = min(size, (right - x) / advance)
        if lines:
            size = min(size, y - lines[-1][1])
        size = min(size, (y - page.y0) / ascent, (page.y1 - y) / descent)
        lines.append((x, y, text))
    if size <= 0:
        raise ValueError("Invalid paragraph baselines")
    # Fit the widest line once. Never stretch or independently resize shorter lines.
    return [(x, y, text, size) for x, y, text in lines]


def _stack(text):
    groups = []
    for i, ch in enumerate(text):
        if i and (_attached(text, i) or unicodedata.category(ch) == "Lm" or
                  "˥" <= ch <= "˩" or ch in "¹²³" or "\u2070" <= ch <= "\u209f"):
            groups[-1] += ch
        else:
            groups.append(ch)
    return groups


def _cell(cell, lines, rect, em, font):
    if not lines:
        return []
    if cell.get("diagonal"):
        # Keep the original runs together in a triangle, clear of the diagonal stroke.
        rect = pdf.Rect(rect.x0 + rect.width * .5, rect.y0, rect.x1, rect.y0 + rect.height * .5)
    pad = min(.12 * em, .06 * rect.width, .06 * rect.height)
    w, h = rect.width - 2 * pad, rect.height - 2 * pad
    ascent, descent = _metrics(font)
    vertical = cell.get("vertical")
    columns = [_stack(s) for s in lines] if vertical else [lines]
    widths = [[font.text_length(s, fontsize=1) for s in col] for col in columns]
    col_width = w / len(columns)
    pitch = 1.20
    size = min(em, h / (ascent + descent + pitch * (max(map(len, columns)) - 1)),
               col_width / max(1e-6, max(map(max, widths))))
    align = .5 if vertical else {"left": 0, "center": .5, "right": 1}[cell.get("align", "left")]
    out = []
    for c, col in enumerate(columns):  # upright vertical columns read right-to-left
        left = rect.x1 - pad - (c + 1) * col_width
        y = (rect.y0 + rect.y1 + size * (ascent - descent - pitch * (len(col) - 1))) / 2
        for text, advance in zip(col, widths[c]):
            x = left + align * (col_width - advance * size)
            out.append((x, y, text, size))
            y += pitch * size
    return out


def _axis(values, scale, offset, low, high):
    points = [v * scale + offset for v in values]
    if (len(points) < 2 or not low <= points[0] < points[-1] <= high + .01 or
            not all(a < b for a, b in zip(points, points[1:]))):
        raise ValueError("Invalid table axis")
    return points


def _table(block, texts, slices, matrix, page, em, font):
    xs = _axis(block["xs"], matrix.a, matrix.e, page.x0, page.x1)
    ys = _axis(block["ys"], matrix.d, matrix.f, page.y0, page.y1)
    rows, cols = len(ys) - 1, len(xs) - 1
    # A per-column cursor checks spans without expanding merged cells into a dense grid.
    next_row = [0] * cols
    edges, out = [], []
    open_cells = []
    sides = block.get("borderless_sides", ())
    for cell in block["cells"]:
        r, c, rs, cs = cell["r"], cell["c"], cell["rs"], cell["cs"]
        if (not all(type(v) is int for v in (r, c, rs, cs)) or
                not 0 <= r < r + rs <= rows or not 0 <= c < c + cs <= cols or
                any(n != r for n in next_row[c:c + cs])):
            raise ValueError("Invalid table span")
        next_row[c:c + cs] = [r + rs] * cs
        rect = pdf.Rect(xs[c], ys[r], xs[c + cs], ys[r + rs])
        # Own the top and left edge, plus the two outside edges. No interior lines in spans.
        edges.append((rect.tl, rect.tr))
        if c or "left" not in sides:
            edges.append((rect.tl, rect.bl))
        if r + rs == rows:
            edges.append((rect.bl, rect.br))
        if c + cs == cols and "right" not in sides:
            edges.append((rect.tr, rect.br))
        if cell.get("diagonal"):
            edges.append((rect.tl, rect.br))
        lines = _lines(cell["runs"], texts, slices)
        out.extend(_cell(cell, lines, rect, em, font))
        if block.get("borderless"):
            open_cells.append((cell, lines, rect))
    if any(n != rows for n in next_row):
        raise ValueError("Incomplete table")
    if block.get("borderless"):
        # One physical em for every cell; recompute alignments with that same em.
        common = min((pos[3] for pos in out), default=em)
        out = [pos for cell, lines, rect in open_cells for pos in _cell(cell, lines, rect, common, font)]
        return out, []
    return out, edges


class SupplementaryHan:
    """Use a local Windows fallback only for missing supplementary ideographs.
    Keep the glyph IDs but give them a UTF-16BE ToUnicode map: MuPDF writes
    non-BMP scalars as five hex digits, which a PDF reader decodes incorrectly.
    """
    def __init__(self):
        self.font = None
        self.checked = False
        self.chars = {}

    def _load(self):
        from pathlib import Path
        import os
        self.checked = True
        if not os.environ.get("WINDIR"):
            return
        path = Path(os.environ["WINDIR"]) / "Fonts" / "simsunb.ttf"
        if path.is_file():
            try:
                candidate = pdf.Font(fontfile=str(path))
                if candidate.flags.get("embed") and not candidate.flags.get("never-embed"):
                    self.font = candidate
            except (RuntimeError, ValueError, OSError):
                pass

    def append(self, writer, point, text, base, size):
        start = 0
        for m in re.finditer(r"[\U00020000-\U000323af]", text):
            ch = m[0]
            if base.has_glyph(ord(ch), fallback=True):
                continue
            if not self.checked:
                self._load()
            gid = self.font.has_glyph(ord(ch)) if self.font else 0
            if not gid or gid > 65535:
                continue
            if start < m.start():
                _, point = writer.append(point, text[start:m.start()], font=base, fontsize=size)
            self.chars[gid] = ch
            _, point = writer.append(point, ch, font=self.font, fontsize=size)
            start = m.end()
        if start < len(text):
            _, point = writer.append(point, text[start:], font=base, fontsize=size)
        return point

    def finish(self, doc):
        if not self.chars:
            return
        pairs = [f"<{k:04X}> <{v.encode('utf-16be').hex()}>" for k, v in sorted(self.chars.items())]
        cmap = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
                "/CIDSystemInfo <</Registry (Adobe) /Ordering (UCS) /Supplement 0>> def",
                "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def",
                "1 begincodespacerange", "<0000> <FFFF>", "endcodespacerange"]
        for a in range(0, len(pairs), 100):
            batch = pairs[a:a+100]
            cmap.extend([f"{len(batch)} beginbfchar", *batch, "endbfchar"])
        cmap.extend(["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end", ""])
        refs = {f[0] for i in range(len(doc)) for f in doc.get_page_fonts(i)
                if f[3].split("+")[-1] == self.font.name and f[5] == "Identity-H"}
        for ref in refs:
            kind, target = doc.xref_get_key(ref, "ToUnicode")
            if kind == "xref":
                doc.update_stream(int(target.split()[0]), "\n".join(cmap).encode("ascii"))


def _write_text(sheet, positions, font, supplementary):
    writer = pdf.TextWriter(sheet.rect)
    for x, y, text, size in positions:
        pen, start = pdf.Point(x, y), 0
        # TextWriter emits U+0000 for missing Extension A glyphs. Route only those
        # characters through UniGB; the viewer supplies the non-embedded CJK font.
        for match in re.finditer(r"[\u3400-\u4dbf]", text):
            if font.has_glyph(ord(match[0]), fallback=True):
                continue
            if start < match.start():
                pen = supplementary.append(writer, pen, text[start:match.start()], font, size)
            if writer.last_point:  # flush before switching fonts to preserve extraction order
                writer.write_text(sheet)
                writer = pdf.TextWriter(sheet.rect)
            sheet.insert_text(pen, match[0], fontname="china-s", fontsize=size)
            pen = pen + (size, 0)
            start = match.end()
        if start < len(text):
            supplementary.append(writer, pen, text[start:], font, size)
    if writer.last_point:
        writer.write_text(sheet)


def draw_layout(sheet, layout, ocr, matrix, font, supplementary=None) -> set[int]:
    """Draw complete paragraphs and tables; return claimed zero-based rec_texts indices.

    The caller draws unclaimed OCR lines via _write_line, including old records,
    ordinary line blocks and rejected blocks. The matrix is canvas.torect(sheet.rect).
    """
    claimed = set()
    if not isinstance(layout, dict) or layout.get("version") != 1:
        return claimed
    page = sheet.rect
    texts = ocr.get("rec_texts", [])
    blocks = layout.get("blocks")
    if not isinstance(blocks, list):
        return claimed
    for key, scale, extent in (("width", matrix.a, page.width), ("height", matrix.d, page.height)):
        n = layout.get(key)
        if type(n) is not int or n <= 0 or not math.isclose(n * scale, extent, abs_tol=.01):
            return claimed

    text = []
    grid = sheet.new_shape()
    has_grid = False
    for block in blocks:
        if not isinstance(block, dict) or block.get("kind") not in ("paragraph", "table"):
            continue
        slices = defaultdict(list)
        edges = []
        # Stage each block before touching the page, so bad metadata cannot duplicate text.
        try:
            em = block["em"] * matrix.d
            if not math.isfinite(em) or em <= 0:
                continue
            if block["kind"] == "paragraph":
                positions = _paragraph(block, texts, slices, matrix, page, em, font)
            else:
                positions, edges = _table(block, texts, slices, matrix, page, em, font)
            if not _complete(slices, texts, claimed):
                continue
        except (AttributeError, IndexError, KeyError, TypeError, ValueError, OverflowError):
            continue
        text.extend(positions)
        claimed.update(slices)
        if edges:
            for start, end in edges:
                grid.draw_line(start, end)
            grid.finish(width=max(.25, min(.9, .044 * em)), closePath=False)
            has_grid = True
    if has_grid:
        grid.commit()
    if text:
        _write_text(sheet, text, font, supplementary or SupplementaryHan())
    return claimed
