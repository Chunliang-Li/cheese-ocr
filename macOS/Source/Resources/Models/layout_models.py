"""Conservative bridge from PP-Structure HTML and page-space cells to layout v1."""
from bisect import bisect_right
from html.parser import HTMLParser
from math import isfinite
from statistics import median


def inside(a, b):
    x, y, r, d = a
    overlap = max(0, min(b[2], r) - max(x, b[0])) * max(0, min(b[3], d) - max(y, b[1]))
    return overlap / max(1, (r - x) * (d - y))


class _Shape(HTMLParser):
    """Use spans, never model markup as code or an HTML widget."""
    def __init__(self, html):
        super().__init__()
        self.row = -1
        self.slots = {}
        self.cells = []
        self.headers = 0
        self.feed(html)
        self.close()
        self.nr = self.row + 1
        self.nc = 1 + max((c for _, c in self.slots), default=-1)
        if min(self.nr, self.nc) < 1 or len(self.slots) != self.nr * self.nc or any(r >= self.nr for r, c in self.slots):
            raise ValueError("表格未铺满")

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row += 1
            self.col = 0
        if tag not in ("td", "th"):
            return
        attr = dict(attrs)
        rs = int(attr.get("rowspan", "1"))
        cs = int(attr.get("colspan", "1"))
        if self.row < 0 or not (1 <= rs <= 1000 and 1 <= cs <= 500) or len(self.slots) + rs * cs > 50000:
            raise ValueError("单元格跨度无效")
        if tag == "th" and self.headers == self.row:
            self.headers += 1
        while (self.row, self.col) in self.slots:
            self.col += 1
        cell = dict(r=self.row, c=self.col, rs=rs, cs=cs, runs=[], align="center")
        self.cells.append(cell)
        for i in range(self.row, self.row + rs):
            for j in range(self.col, self.col + cs):
                if (i, j) in self.slots:
                    raise ValueError("单元格重叠")
                self.slots[i, j] = cell
        self.col += cs


def _axes(shape, coords, width, height):
    if len(shape.cells) != len(coords):
        return None
    xs = [[] for _ in range(shape.nc + 1)]
    ys = [[] for _ in range(shape.nr + 1)]
    for cell, (l, t, r, b) in zip(shape.cells, coords):
        if not (0 <= l < r <= width and 0 <= t < b <= height):
            return None
        xs[cell["c"]].append(l)
        xs[cell["c"] + cell["cs"]].append(r)
        ys[cell["r"]].append(t)
        ys[cell["r"] + cell["rs"]].append(b)
    def axis(groups):
        if not all(groups):
            return
        edges = [round(median(items), 2) for items in groups]
        if min(b - a for a, b in zip(edges, edges[1:])) < 3:
            return
        for i, group in enumerate(groups):
            gap = min((abs(edges[i] - edges[j]) for j in (i - 1, i + 1) if 0 <= j < len(groups)))
            if any(abs(x - edges[i]) > max(6, gap * .35) for x in group):
                return
        return edges
    x, y = axis(xs), axis(ys)
    if x and y:
        return x, y


def _from_model(shape, axes, boxes, texts):
    xs, ys = axes
    region = [xs[0], ys[0], xs[-1], ys[-1]]
    heights = []
    for i, box in enumerate(boxes):
        if not texts[i].strip() or inside(box, region) < .5:
            continue
        l, t, r, b = box
        row, col = bisect_right(ys, (t + b) / 2) - 1, bisect_right(xs, (l + r) / 2) - 1
        cell = shape.slots.get((row, col))
        if not cell:
            return
        a, c = cell["r"], cell["c"]
        boundary = (xs[c], ys[a], xs[c + cell["cs"]], ys[a + cell["rs"]])
        if inside(box, boundary) < .65:
            return  # ambiguous: retain the original table instead of guessing
        cell["runs"].append(dict(i=i))
        heights.append(min(b - t, r - l))
    if not heights:
        return
    em = max(3, median(heights) * .78)
    for cell in shape.cells:
        parts = cell["runs"]
        parts.sort(key=lambda p: (boxes[p["i"]][1], boxes[p["i"]][0]))
        top, line = None, -1
        for run in parts:
            y = boxes[run["i"]][1]
            if top is None or y - top > .65 * em:
                line += 1
                top = y
            run["line"] = line
        parts.sort(key=lambda p: (p["line"], boxes[p["i"]][0]))
    return dict(kind="table", box=region, xs=xs, ys=ys, source="model", cells=shape.cells,
                header_rows=shape.headers, em=round(em, 2))


def _topology(table):
    return {(c["r"], c["c"], c["rs"], c["cs"]) for c in table["cells"]}


def combine(data, tables, boxes, texts, width, height, warnings):
    """Return one owner per region; trustworthy model HTML always wins ties."""
    models = data.get("table_res_list") or []
    hints = [v.get("block_bbox") for v in data.get("parsing_res_list", []) if v.get("block_label") == "table"]
    protected = []
    for j, model in enumerate(models):
        coords = model.get("cell_box_list") or []
        region = hints[j] if j < len(hints) else None
        if coords and all(len(b) == 4 and all(isfinite(v) for v in b) for b in coords):
            region = [min(b[0] for b in coords), min(b[1] for b in coords),
                      max(b[2] for b in coords), max(b[3] for b in coords)]
        if not region:
            warnings.append("模型表格缺少坐标，保留原版面稿")
            return [], hints
        protected.append(region)
        hits = [t for t in tables if max(inside(t["box"], region), inside(region, t["box"])) > .60]
        try:
            shape = _Shape(model["pred_html"])
        except (KeyError, TypeError, ValueError, OverflowError):
            if len(hits) == 1:
                hits[0]["replaces_model"] = j
                warnings.append("模型表格跨度无效，已采用有线网格，请核对")
            continue
        axes = _axes(shape, coords, width, height)
        if len(hits) == 1 and _topology(hits[0]) == _topology({"cells": shape.cells}):
            hits[0].update(source="model", model_index=j)
            continue
        # Geometric recovery may replace a malformed prediction, not a valid,
        # differently merged table. Model coordinates are already page-relative.
        if len(hits) == 1 and len(coords) != len(shape.cells) and len(coords) == len(hits[0]["cells"]):
            hits[0]["replaces_model"] = j
            warnings.append("模型格框与表格不一致，已按实测网格核对，请复核")
            continue
        tables = [t for t in tables if t not in hits]
        recovered = axes and _from_model(shape, axes, boxes, texts)
        if recovered:
            recovered["model_index"] = j
            tables.append(recovered)
        else:
            warnings.append("有表格无法与原框可靠对齐，保留原有表格，请复核")
    return tables, protected
