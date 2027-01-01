"""Optional view of final OCR results. Never rewrites source text, boxes or model tables."""
from collections import defaultdict
from math import isfinite
import json
import time
import unicodedata

from layout_models import combine, inside


def _require(test):
    if not test:
        raise ValueError("版面几何或原文引用无效")


def _number(x):
    return type(x) in (float, int) and isfinite(x)


def _rect(box, w, h):
    _require(len(box) == 4 and all(map(_number, box)))
    _require(0 <= box[0] < box[2] <= w and 0 <= box[1] < box[3] <= h)


def _runs(block):
    kind = block["kind"]
    if kind == "line":
        return block["runs"]
    return [p for item in block["cells" if kind == "table" else "lines"] for p in item["runs"]]


def _edges(values, end):
    _require(2 <= len(values) <= 2001 and all(map(_number, values)))
    _require(0 <= values[0] and values[-1] <= end and all(a < b for a, b in zip(values, values[1:])))
    return len(values) - 1


def _validate_block(block, w, h, texts):
    kind = block["kind"]
    _rect(block["box"], w, h)
    if kind != "line":
        _require(_number(block["em"]) and 0 < block["em"] <= max(w, h))
    if kind == "table":
        cols = _edges(block["xs"], w)
        rows = _edges(block["ys"], h)
        _require(rows * cols <= 50000 and 0 <= block["header_rows"] <= rows)
        occupied = set()
        for cell in block["cells"]:
            r, c, rs, cs = (cell[k] for k in ("r", "c", "rs", "cs"))
            _require(all(type(v) is int for v in (r, c, rs, cs)))
            _require(0 <= r < r + rs <= rows and 0 <= c < c + cs <= cols)
            for i in range(r, r + rs):
                for j in range(c, c + cs):
                    _require((i, j) not in occupied)
                    occupied.add((i, j))
        _require(len(occupied) == rows * cols)
    elif kind == "paragraph":
        _require(_number(block["pitch"]) and 0 < block["pitch"] <= h)
        for line in block["lines"]:
            _require(all(_number(line[k]) for k in ("x", "right", "baseline")))
            _require(0 <= line["x"] < line["right"] <= w and 0 <= line["baseline"] <= h)
    else:
        _require(kind == "line")
    grouped = defaultdict(list)
    for run in _runs(block):
        i = run["i"]
        _require(type(i) is int and 0 <= i < len(texts))
        s = texts[i]
        a, b = run.get("a", 0), run.get("b", len(s))
        _require(type(a) is int and type(b) is int and 0 <= a <= b <= len(s) and (b > a or not s))
        if 0 < a < len(s):
            _require(not unicodedata.category(s[a]).startswith("M") and "\u200d" not in s[a-1:a+1])
        grouped[i].append((a, b))
    for i, chunks in grouped.items():
        cursor = 0
        for a, b in sorted(chunks):
            _require(a == cursor)
            cursor = b
        _require(cursor == len(texts[i]))
    return set(grouped)


def validate(layout, ocr, width, height):
    """Reject stale, partial or multiply-owned text before using saved layout."""
    _require(isinstance(layout, dict) and layout.get("version") == 1)
    _require((layout["width"], layout["height"]) == (width, height))
    texts = ocr["rec_texts"]
    used = set()
    for block in layout["blocks"]:
        ids = _validate_block(block, width, height, texts)
        _require(not ids.intersection(used))
        used.update(ids)
    _require(all(i in used or not text.strip() for i, text in enumerate(texts)))
    return layout


class ReadBudget:
    """Same-thread, bounded auxiliary reads. Their strings never become the page text."""
    def __init__(self, reader, warnings, limit=12):
        self.reader, self.warnings = reader, warnings
        self.count, self.limit = 0, limit

    def __call__(self, crops):
        import cv2
        import numpy as np
        blank = [""] * len(crops)
        if not crops or self.reader is None:
            return blank
        if len(crops) + self.count > self.limit:
            self.warnings.append("已到局部复读上限，未确定的跨格文字请核对")
            return blank
        try:
            clean = [np.ascontiguousarray(cv2.cvtColor(a, cv2.COLOR_GRAY2BGR) if a.ndim == 2 else a) for a in crops]
            self.count += len(clean)
            values = list(self.reader.recognize(clean))
            _require(len(values) == len(crops) and all(isinstance(s, str) for s in values))
            return values
        except Exception as exc:
            self.warnings.append(f"格内复读失败（{type(exc).__name__}），保留原读")
            return blank


def _clip(box, width, height):
    l, t, r, b = map(float, box)
    _require(all(map(isfinite, (l, t, r, b))))
    return [max(0, l), max(0, t), min(width, r), min(height, b)]


def _fragmented(boxes, texts, excluded, w):
    # A hint only: never invent borders from aligned whitespace.
    lines, split = [], 0
    for top, left, right, bottom in sorted((t, l, r, b) for i, (l, t, r, b) in enumerate(boxes)
                                            if i not in excluded and texts[i].strip()):
        if not lines or top >= lines[-1][1]:
            lines.append([right, bottom, 1])
        else:
            prev = lines[-1]
            if left - prev[0] > max(.04 * w, bottom - top):
                prev[2] += 1
                if prev[2] == 2:
                    split += 1
            prev[0] = max(right, prev[0])
    return split >= 4 and split * 3 >= len(lines)


def restore_page(image, data, reader=None):
    start = time.perf_counter()
    h, w = image.shape[:2]
    ocr = data["overall_ocr_res"]
    texts = list(ocr["rec_texts"])
    boxes = [_clip(box, w, h) for box in ocr["rec_boxes"]]
    _require(len(boxes) == len(texts))
    for i, box in enumerate(boxes):
        if texts[i].strip():
            _rect(box, w, h)
    warnings, blocks, used = [], [], set()
    hints = data.get("parsing_res_list") or []
    budget = ReadBudget(reader, warnings)
    tables = []
    try:
        from layout_grid import detect_tables
        tables, notes = detect_tables(image, boxes, texts, budget if reader is not None else None)
        warnings.extend(notes)
    except Exception as exc:
        warnings.append(f"表线恢复失败（{type(exc).__name__}），沿用原结果")
    try:
        tables, protected = combine(data, tables, boxes, texts, w, h, warnings)
    except Exception as exc:
        tables, protected = [], []
        warnings.append(f"模型表格坐标不完整（{type(exc).__name__}），保留原版面")

    # An open grid may only use boxes not covered by a ruled table or a figure.
    # Accept an entire candidate or leave its lines available for normal layout.
    if boxes:
        try:
            from grid67 import detect
            reserved = [b["box"] for b in tables] + [r for r in protected if r]
            reserved.extend(p["block_bbox"] for p in hints if p.get("block_bbox") and
                            p.get("block_label") in ("table", "image", "chart", "figure", "seal", "flowchart", "header_image", "footer_image"))
            owned = {run["i"] for t in tables for run in _runs(t)}
            for grid in detect(image, boxes, texts, list(reserved)):
                ids = _validate_block(grid, w, h, texts)
                l, t, r, b = grid["box"]
                if (not ids or owned.intersection(ids) or grid.get("kind") != "table"
                        or grid.get("borderless") is not True
                        or any(min(r, x2) > max(l, x1) and min(b, y2) > max(t, y1)
                               for x1, y1, x2, y2 in reserved)):
                    continue
                json.dumps(grid, allow_nan=False)
                tables.append(grid); reserved.append(grid["box"]); owned.update(ids)
        except Exception as exc:
            warnings.append(f"无框词表未合并（{type(exc).__name__}），请对照原图")

    def adopt(block):
        try:
            ids = _validate_block(block, w, h, texts)
            _require(ids and not used.intersection(ids))
            json.dumps(block, allow_nan=False)
        except (ValueError, KeyError, TypeError, IndexError, OverflowError):
            warnings.append("局部结构与原文字不一致，已回退原框")
        else:
            blocks.append(block)
            used.update(ids)

    for j, table in enumerate(sorted(tables, key=lambda a: (a["box"][1], a["box"][0])), 1):
        table.update(id=f"t{j}")
        adopt(table)
    areas = [b["box"] for b in blocks]
    exclude = set(used)
    for hint in hints:
        if hint.get("block_label") in ("table", "image", "chart", "figure", "seal", "flowchart", "header_image", "footer_image"):
            protected.append(hint.get("block_bbox"))
    for box in areas + protected:
        if box and len(box) == 4:
            exclude.update(i for i, coords in enumerate(boxes) if inside(coords, box) > .45)
    try:
        from layout_paragraph import group_paragraphs
        for p in group_paragraphs(image, boxes, texts, exclude, hints):
            adopt(p)
    except Exception as exc:
        warnings.append(f"段落恢复失败（{type(exc).__name__}），沿用原行框")
    if not hints and _fragmented(boxes, texts, exclude, w):
        warnings.append("检测到多栏或无框对齐内容，请对照原图核对阅读顺序和列位置")
    for i, box in enumerate(boxes):
        if i not in used and texts[i].strip():
            blocks.append(dict(kind="line", box=box, runs=[dict(i=i)]))
    # Preserve the source reading order; geometry only reorders text inside each table.
    blocks.sort(key=lambda block: min(p["i"] for p in _runs(block)))
    layout = dict(version=1, width=w, height=h, blocks=blocks, warnings=list(dict.fromkeys(warnings)),
                  rereads=budget.count)
    validate(layout, ocr, w, h)
    layout["elapsed_ms"] = round((time.perf_counter() - start) * 1000, 3)
    return layout
