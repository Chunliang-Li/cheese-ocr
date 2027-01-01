"""Compose page Markdown from layout_v1 without editing the original OCR or model results."""
from collections import Counter, defaultdict
from html import escape, unescape
import math
import re
from typing import NamedTuple
import unicodedata

from markdown_rows import rebuild_markdown


_TABLE = re.compile(r"<table\b[^>]*>.*?</table\s*>", re.I | re.S)
_CELL = re.compile(r"<t[dh]\b[^>]*>.*?</t[dh]\s*>", re.I | re.S)
_IMAGE = re.compile(r"<div\b[^>]*>\s*<img\b[^>]*>\s*</div\s*>|<img\b[^>]*>|"
                    r"!\[[^\]\n]*\]\(([^)\n]*)\)", re.I)
_SRC = re.compile(r"\bsrc\s*=\s*[\"']([^\"']+)[\"']", re.I)
_LOCAL = re.compile(r"images/page-[0-9]{5,19}-[0-9]{2,19}\.png")
_FIGURES = {"image", "chart", "figure", "seal", "flowchart", "header_image", "footer_image"}
_RICH = re.compile(r"<(html|table|div|pre|code|figure|h[1-6])\b[^>]*>.*?</\1\s*>|"
                   r"<[^>]+>|!\[[^\]\n]*\]\([^)\n]*\)|^#{1,6} [^\n]*", re.I | re.S | re.M)


class _Grid(NamedTuple):
    block: dict
    indexes: set
    html: str


def _cell_text(cell, texts, cuts):
    parts = []
    previous = None
    for run in cell["runs"]:
        i = run["i"]
        if not 0 <= i < len(texts):
            raise ValueError("原文字框不存在")
        s = texts[i]
        a, b = run.get("a", 0), run.get("b", len(s))
        if not 0 <= a <= b <= len(s) or (a == b and s):
            raise ValueError("原文字切片无效")
        if 0 < a < len(s) and (unicodedata.category(s[a]).startswith("M") or "\u200d" in s[a-1:a+1]):
            raise ValueError("切片跨过组合字符")
        cuts[i].append((a, b))
        line = run.get("line", 0)
        if previous is not None and line != previous:
            parts.append("<br>")
        previous = line
        value = escape(s[a:b])
        parts.append(re.sub(r"\r\n?|\n", "<br>", value))
    # Some exporters expand Markdown images before parsing HTML, even across runs.
    return "".join(parts).replace("![", "&#33;[")


def _grid(block, texts):
    xs, ys = block["xs"], block["ys"]
    for axis in (xs, ys):
        if len(axis) < 2 or not all(math.isfinite(x) and x < y and math.isfinite(y)
                                  for x, y in zip(axis, axis[1:])):
            raise ValueError("表格边界无效")
    ident = escape(block["id"])
    border = 0 if block.get("borderless") else 1
    out = [f'<table data-layout-id="{ident}" border="{border}" '
           'style="width:100%;table-layout:fixed;border-collapse:collapse"><colgroup>']
    for left, right in zip(xs, xs[1:]):
        width = 100 * (right - left) / (xs[-1] - xs[0])
        out.append(f'<col style="width:{width:.6g}%">')
    out.append("</colgroup>")
    rows = [[] for _ in ys[1:]]
    for cell in block["cells"]:
        if not 0 <= cell["r"] < len(rows):
            raise ValueError("单元格超出表格")
        rows[cell["r"]].append(cell)
    cuts = defaultdict(list)
    until = [0] * (len(xs) - 1)
    em = block.get("em", 0)
    for r, cells in enumerate(rows):
        height = (ys[r+1] - ys[r]) / em if em > 0 else 0
        out.append(f'<tr style="height:{height:.4g}em">' if height else "<tr>")
        tag = "th" if r < block.get("header_rows", 0) else "td"
        for cell in sorted(cells, key=lambda x: x["c"]):
            c, rs, cs = cell["c"], cell.get("rs", 1), cell.get("cs", 1)
            if (c < 0 or rs < 1 or cs < 1 or r + rs > len(rows) or c + cs > len(until)
                    or any(end > r for end in until[c:c+cs])):
                raise ValueError("单元格跨度冲突")
            until[c:c+cs] = [r + rs] * cs
            span = (f' rowspan="{rs}"' if rs > 1 else "") + (f' colspan="{cs}"' if cs > 1 else "")
            align = cell.get("align")
            if align not in ("left", "right", "center"):
                align = "left"
            style = f"white-space:pre-wrap;text-align:{align}"
            if block.get("borderless"):
                style += ";border:none;font-size:inherit"
            if cell.get("vertical"):
                style += ";writing-mode:vertical-rl;text-orientation:upright"
            body = _cell_text(cell, texts, cuts)
            out.append(f'<{tag}{span} style="{style}">{body}</{tag}>')
        if min(until) <= r:
            raise ValueError("表格中有未分配的格位")
        out.append("</tr>")
    for i, ranges in cuts.items():
        cursor = 0
        for a, b in sorted(ranges):
            if a != cursor:
                raise ValueError("文字切片重复或遗漏")
            cursor = b
        if cursor != len(texts[i]):
            raise ValueError("文字切片不完整")
    if not cuts:
        raise ValueError("表内无原文字框")
    return _Grid(block, set(cuts), "".join(out) + "</table>")


def _plain(texts, boxes, indexes):
    ocr = dict(rec_texts=[texts[i] for i in indexes],
               rec_boxes=[boxes[i] if i < len(boxes) else None for i in indexes])
    return rebuild_markdown({"overall_ocr_res": ocr}, "")


def _flow(blocks, grids, texts, boxes, scope):
    """Use block order, but let markdown_rows stitch the fragments between two tables."""
    remaining = set(scope).difference(*(g.indexes for g in grids.values()))
    order = []
    for n, block in enumerate(blocks):
        if n in grids:
            order.append((min(grids[n].indexes), grids[n].html))
            continue
        for line in block.get("lines", [block]):
            for run in line.get("runs", []):
                i = run["i"]
                if i in remaining:
                    order.append((i, None))
                    remaining.remove(i)
    # Missing hints or a rejected table must not lose lines. Use original OCR order there.
    missing = sorted(remaining, reverse=True)
    pieces, prose = [], []
    for i, table in order:
        while missing and missing[-1] < i:
            prose.append(missing.pop())
        if table is None:
            prose.append(i)
            continue
        if prose:
            pieces.append(_plain(texts, boxes, prose))
            prose = []
        pieces.append(table)
    prose.extend(reversed(missing))
    if prose:
        pieces.append(_plain(texts, boxes, prose))
    return "\n\n".join(pieces)


def _compact(s):
    return "".join(s.split())


def _visible(table):
    return Counter(_compact(unescape(re.sub(r"<[^>]*>", "", table))))


def _table_key(table):
    # Markdown may add a border or a tbody wrapper to the model fragment.
    return _compact(re.sub(r"^<table\b[^>]*>|</?tbody\b[^>]*>", "", table, flags=re.I))


def _old_tables(md, models):
    """Pair each model at most once; identical tables on different rows are distinct."""
    indexes = defaultdict(list)
    for i in reversed(range(len(models))):
        indexes[_table_key(models[i])].append(i)
    for m in _TABLE.finditer(md):
        candidates = indexes.get(_table_key(m[0]))
        yield m, candidates.pop() if candidates else None


def _assets(md, models, replaced):
    fragments = []
    remaining = ["" if i in replaced else table for i, table in enumerate(models)]
    for match, i in _old_tables(md, remaining):
        fragment = match[0] if i is None else remaining[i]
        if _CELL.search(fragment):
            fragments.append(fragment)
        if i is not None:
            remaining[i] = ""
    fragments.extend(t for t in remaining if _CELL.search(t))
    return fragments


def _overlap(a, b):
    return (max(0, min(a[2], b[2]) - max(a[0], b[0]))
            * max(0, min(a[3], b[3]) - max(a[1], b[1])))


def _area(a):
    return (a[2] - a[0]) * (a[3] - a[1])


def _inside(a, b):
    return (b[0] <= (a[0] + a[2]) / 2 < b[2] and b[1] <= (a[1] + a[3]) / 2 < b[3])


def _images(md, hints):
    # Chart block_content may contain only OCR, not the rewritten image path. In that
    # case require a one-to-one pairing in reading order, excluding images in tables.
    shadow = _TABLE.sub(lambda m: "\0" * len(m[0]), md)
    slots = list(_IMAGE.finditer(shadow))
    figures = [i for i, h in enumerate(hints) if h.get("block_label") in _FIGURES]
    if len(figures) != len(slots):
        return {}
    result = {}
    for i, match in zip(figures, slots):
        src = _SRC.search(match[0])
        path = match[1] or (src[1] if src else "")
        body = hints[i].get("block_content") or ""
        if not _LOCAL.fullmatch(path) or (body.startswith("images/") and body != path):
            return {}
        result[i] = match.span()
    return result


def _text_span(md, indexes, texts, boxes):
    """Only replace a unique whole run of plain lines, not incidental text in HTML."""
    shadow = _RICH.sub(lambda m: "\0" * len(m[0]), md)
    offsets = [i for i, ch in enumerate(shadow) if not ch.isspace()]
    flat = _compact(shadow)
    raw = "".join(texts[i] for i in sorted(indexes))
    joined = _plain(texts, boxes, sorted(indexes))
    for body in (joined, unescape(joined), escape(raw), raw):
        key = _compact(body)
        start = flat.find(key)
        if not key or start < 0 or flat.find(key, start + 1) >= 0:
            continue
        a, b = offsets[start], offsets[start + len(key) - 1] + 1
        if not md[:a].rsplit("\n", 1)[-1].strip() and not md[b:].split("\n", 1)[0].strip():
            return a, b
    return None


def _rich(md, blocks, grids, texts, boxes, hints, models, warnings):
    slots = {i: m.span() for m, i in _old_tables(md, models) if i is not None}
    images = _images(md, hints)
    charts = defaultdict(dict)
    changes = []
    for n, grid in grids.items():
        block = grid.block
        model = block.get("replaces_model")
        if model is not None:
            if model in slots and not (_visible(models[model]) - _visible(grid.html)):
                changes.append((*slots[model], grid.html, model))
            else:
                warnings.append("无法确认模型表位置或文字完整性，Markdown 保留原表")
            continue
        box = block["box"]
        overlaps = [i for i, h in enumerate(hints) if h.get("block_label") in _FIGURES | {"table"}
                    and (b := h.get("block_bbox")) and _overlap(box, b) > .25 * min(_area(box), _area(b))]
        if overlaps:
            i = overlaps[0]
            if (len(overlaps) == 1 and hints[i]["block_label"] == "chart" and i in images
                    and _overlap(box, hints[i]["block_bbox"]) >= .60 * _area(box)):
                charts[i][n] = grid
            else:
                warnings.append("新表与原有图片或表格冲突，Markdown 保留原块")
            continue
        span = _text_span(md, grid.indexes, texts, boxes)
        if span:
            changes.append((*span, grid.html, None))
        else:
            warnings.append("无法唯一定位表格文字，Markdown 保留原块")

    for i, group in charts.items():
        box = hints[i]["block_bbox"]
        if sum(_overlap(box, g.block["box"]) for g in group.values()) < .45 * _area(box):
            warnings.append("表格只占图表的一小部分，Markdown 保留原图")
            continue
        a, b = images[i]
        # If the chart was the entire Markdown, recover even the page number and
        # captions outside its crop. Never expose labels of another retained image.
        scope = range(len(texts))
        if md[:a].strip() or md[b:].strip():
            protected = [h["block_bbox"] for j, h in enumerate(hints) if j != i and h.get("block_bbox")]
            outside = (md[:a] + "\n" + md[b:]).splitlines()
            captions = {_compact(unescape(s.lstrip("# "))) for s in outside if s.strip()}
            scope = [j for j, rect in enumerate(boxes) if j < len(texts) and _inside(rect, box)
                     and not any(_inside(rect, p) for p in protected) and _compact(texts[j]) not in captions]
        else:
            a, b = 0, len(md)
        changes.append((a, b, _flow(blocks, group, texts, boxes, scope), None))

    replaced = set()
    md_original = md
    last = len(md)
    for a, b, value, model in sorted(changes, key=lambda p: p[0], reverse=True):
        if b > last:
            warnings.append("表格替换区域重叠，Markdown 保留原稿")
            return md_original, set()
        if model is not None:
            replaced.add(model)
        before, after = md[:a], md[b:]
        if before and not before.endswith("\n\n"):
            before += "\n" if before.endswith("\n") else "\n\n"
        if after and not after.startswith("\n\n"):
            after = ("\n" if after.startswith("\n") else "\n\n") + after
        md = before + value + after
        last = a
    return md, replaced


def compose(data, md, layout) -> tuple[str, list[str], list[str]]:
    """Return page Markdown, pure table fragments in reading order, and local warnings."""
    models = []
    for item in data.get("table_res_list") or []:
        match = _TABLE.search(item.get("pred_html") or "")
        models.append(match[0] if match else "")
    blocks = (layout or {}).get("blocks") or []
    ocr = data.get("overall_ocr_res") or {}
    texts, boxes = ocr.get("rec_texts", []), ocr.get("rec_boxes", [])
    hints = data.get("parsing_res_list") or []
    warnings, grids, used = [], {}, set()
    regions = [b["box"] for b in blocks if b.get("source") == "model" and b.get("box")]
    for n, block in enumerate(blocks):
        if block.get("kind") != "table" or block.get("source") == "model":
            continue
        try:
            grid = _grid(block, texts)
            if used.intersection(grid.indexes):
                raise ValueError("原文字框重复分配")
            box = block["box"]
            if any(_overlap(box, p) > .6 * min(_area(box), _area(p)) for p in regions):
                raise ValueError("多个表格区域重叠")
            grids[n] = grid
            used.update(grid.indexes)
            regions.append(box)
        except (IndexError, KeyError, TypeError, ValueError, OverflowError) as exc:
            warnings.append(f"Markdown 保留原识别文字：{exc}")
    replaced = set()
    if grids:
        # A literal # or ![ in fast OCR is still plain text, not a parsed title or figure.
        if not hints and not models and (not _RICH.search(md) or md == _plain(texts, boxes, range(len(texts)))):
            md = _flow(blocks, grids, texts, boxes, range(len(texts)))
            return md, [g.html for g in grids.values()], warnings
        md, replaced = _rich(md, blocks, grids, texts, boxes, hints, models, warnings)
    return md, _assets(md, models, replaced), warnings
