"""本机电子书、图文混排提取和基于既有识别结果的 PDF 导出。

无需导入识别器模块；由调用者管理 Paddle 的生命周期。本模块在本机调用 PyMuPDF，
若要分发须先核查 AGPL-3.0 或 Artifex 商业许可，见配套说明。
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from html import escape
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as Meta

import cv2
import numpy as np
import pymupdf as pdf

import pdf_document as base


BOOKS = {".pdf", ".xps", ".oxps", ".epub", ".mobi", ".fb2", ".cbz"}
_OPTIONS = ("explain", "preview", "started", "progress", "cancelled", "paused", "areas", "restore_layout")


@contextmanager
def _document(src, password):
    with pdf.open(str(src)) as doc:
        if doc.needs_pass:
            try:
                ok = bool(password) and doc.authenticate(password)
            except Exception:
                ok = False
            if not ok:
                raise PermissionError("需要正确的文档打开密码")
        yield doc


def _checkpoint(options):
    paused, cancelled = options.get("paused"), options.get("cancelled")
    while True:
        if cancelled and cancelled():
            raise base.Cancelled("已停止，已完成的页面保留")
        if not paused or not paused():
            return
        time.sleep(0.1)


@dataclass
class _Line:
    text: str
    box: pdf.Rect
    poly: list
    source: str
    angle: int = -1
    visible: bool = True
    source_index: int = -1


def _corners(box):
    return [box.tl, box.tr, box.br, box.bl]


def _native(page, matrix, canvas, ignored=()):
    # Avoid per-character work on unmasked pages and never copy embedded images.
    kind = "rawdict" if ignored else "dict"
    flags = pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES
    for block in page.get_text(kind, flags=flags)["blocks"]:
        for line in block.get("lines", []):
            parts, box, visible = [], pdf.Rect(), False
            for span in line["spans"]:
                shown = bool(span.get("char_flags", 8) & 24 and span.get("alpha", 255))
                if not ignored:
                    parts.append(span["text"])
                    box |= pdf.Rect(span["bbox"])
                    visible |= shown
                    continue
                for char in span["chars"]:
                    rect = pdf.Rect(char["bbox"])
                    pos = rect * matrix
                    if any(pos.intersects(area) for area in ignored):
                        if parts:
                            yield from _fragment(parts, box, matrix, canvas, visible)
                            parts, box, visible = [], pdf.Rect(), False
                        continue
                    parts.append(char["c"])
                    box |= rect
                    visible |= shown
            if parts:
                yield from _fragment(parts, box, matrix, canvas, visible, None if ignored else line)


def _fragment(parts, box, matrix, canvas, visible, line=None):
    text = "".join(parts)
    bbox = box * matrix & canvas
    if text.strip() and not bbox.is_empty:
        corners = _corners(box)
        if line and line["dir"] != (1.0, 0.0):
            q = pdf.recover_line_quad(line)
            corners = [q.ul, q.ur, q.lr, q.ll]
        points = [list(p * matrix) for p in corners]
        yield _Line(text, bbox, points, "native", visible=visible)


def _ocr_lines(ocr, canvas, offset=(0, 0)):
    # Real runners return rec_boxes and rec_polys. Older JSON may only have one.
    boxes, polys = ocr.get("rec_boxes", []), ocr.get("rec_polys", [])
    sources = ocr.get("rec_sources", [])
    angles = ocr.get("textline_orientation_angles", [])
    for i, text in enumerate(ocr["rec_texts"]):
        if not text.strip():
            continue
        points = polys[i] if i < len(polys) else None
        if points is None or len(points) < 3:
            if i >= len(boxes):
                raise ValueError(f"第 {i+1} 行缺少文字坐标")
            points = _corners(pdf.Rect(boxes[i]))
        poly = [[float(x) + offset[0], float(y) + offset[1]] for x, y in points]
        if not all(math.isfinite(c) for p in poly for c in p):
            raise ValueError("文字坐标无效")
        poly = [[max(canvas.x0, min(x, canvas.x1)), max(canvas.y0, min(y, canvas.y1))]
                for x, y in poly]
        xs, ys = zip(*poly)
        box = pdf.Rect(min(xs), min(ys), max(xs), max(ys)) & canvas
        if not box.is_empty:
            yield _Line(text, box, poly, sources[i] if i < len(sources) else "ocr",
                        angles[i] if i < len(angles) else -1, source_index=i)


def _duplicate(line, others):
    # Match by position, not across the whole page (e.g. repeated running text).
    for other in others:
        overlap = (line.box & other.box).get_area()
        if overlap and (overlap >= 0.60 * line.box.get_area() or
                        (line.text.strip() == other.text.strip() and
                         overlap >= 0.50 * min(line.box.get_area(), other.box.get_area()))):
            return True
    return False


def _regions(page, matrix, canvas):
    # Displayed occurrences, not the resource list: handles inline, repeated and clipped images.
    seen = set()
    for info in page.get_image_info():
        rect = (pdf.Rect(info["bbox"]) * matrix & canvas).irect
        key = tuple(rect)
        if key not in seen and min(rect.width, rect.height) >= 2:
            seen.add(key)
            yield rect


def _aggregate(strategy, runner, lines, count, rereads, warnings):
    if strategy == "native":
        cfg = dict(profile="native", files={"recognizer.pdparams": None}, mode="native", views=0,
                   device="cpu", dictionary=None, num_classes=0)
        pipeline = "MuPDF-native"
    else:
        cfg = runner.cfg
        pipeline = getattr(runner, "pipeline_name", "PP-StructureV3") + "-" + strategy
    state = Meta(cfg=cfg, pipeline_name=pipeline, rec=Meta(count=count),
                 table_recognition_pipeline=Meta(cell_reads=rereads, warnings=warnings))
    lines.sort(key=lambda s: (round(s.box.y0), s.box.x0))
    ocr = dict(rec_texts=[s.text for s in lines], rec_boxes=[list(s.box.irect) for s in lines],
               rec_polys=[[[round(x), round(y)] for x, y in s.poly] for s in lines],
               rec_scores=[None] * len(lines),
               rec_sources=[s.source for s in lines], textline_orientation_angles=[s.angle for s in lines])
    data = dict(overall_ocr_res=ocr, layout_det_res={"boxes": []}, table_res_list=[],
                parsing_res_list=[], book_strategy=strategy)
    md = {"markdown_images": {}, "markdown_texts": "  \n".join(escape(s.text) for s in lines)}
    return state, Meta(json={"res": data}, markdown=md)


def _page(page, dpi, strategy, runner, options):
    size = page.rect
    if not all(math.isfinite(v) and v > 0 for v in (size.width, size.height, dpi)):
        raise ValueError("无效的页面尺寸或 DPI")
    scale = min(dpi / 72, 4800 / max(size.width, size.height))
    zoom = pdf.Matrix(scale, scale)
    matrix = page.rotation_matrix * zoom
    canvas = pdf.Rect((size * zoom).irect)
    h, w = int(canvas.height), int(canvas.width)
    areas = options.get("areas") or ()
    if strategy != "native" or options.get("preview"):
        pix = page.get_pixmap(matrix=zoom, colorspace=pdf.csRGB, alpha=False)
        pixels = np.frombuffer(pix.samples_mv, np.uint8).reshape(h, w, 3)
        image = cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR)
        del pixels, pix
        base.mask_regions(image, areas)
    else:
        # save_result only needs dimensions when no preview is requested.
        image = Meta(shape=(h, w, 3))
    actual_dpi = round(72 * scale, 2)
    if strategy == "full":
        result = runner.page(image)
        return base.prepare_page(runner, image, result, options.get("restore_layout", False)), result, image, actual_dpi

    ignored = []
    for area in areas:
        if len(area) != 4 or not all(0 <= v <= 1 for v in area):
            raise ValueError("忽略区域坐标越界")
        rect = pdf.Rect([round(v * scale) for v, scale in zip(area, (w, h, w, h))])
        if rect.is_empty:
            raise ValueError("忽略区域为空")
        ignored.append(rect)
    native = list(_native(page, matrix, canvas, ignored))
    lines = [] if strategy == "images" else native.copy()
    count = rereads = 0
    warnings = []
    if strategy != "native":
        masks = [s.box for s in native if strategy == "mixed" or s.visible]
        for rect in _regions(page, matrix, canvas):
            _checkpoint(options)
            x0, y0, x1, y1 = rect
            crop = image[y0:y1, x0:x1].copy()
            for mask in masks:
                if mask.intersects(rect):
                    a, b, c, d = (mask & rect).irect
                    crop[b-y0:d-y0, a-x0:c-x0] = 255
            if crop.min() == 255:
                continue
            result = getattr(runner, "region", runner.page)(crop)
            count += runner.rec.count
            rereads += runner.table_recognition_pipeline.cell_reads
            warnings.extend(runner.table_recognition_pipeline.warnings)
            ocr = result.json["res"]["overall_ocr_res"]
            for item in _ocr_lines(ocr, pdf.Rect(rect), (x0, y0)):
                if not _duplicate(item, lines):
                    lines.append(item)
            del result, crop
    state, result = _aggregate(strategy, runner, lines, count, rereads, warnings)
    return state, result, image, actual_dpi


def process(src: Path, folder: Path, spec: str | None, dpi: int, strategy: str,
            runner, options: dict) -> list[dict]:
    """逐页写出 pdf_document 兼容的索引；不创建、加载或关闭识别器。"""
    src, folder = Path(src), Path(folder)
    if strategy not in {"native", "mixed", "images", "full"}:
        raise ValueError("文档策略须为 native、mixed、images 或 full")
    if strategy != "native" and runner is None:
        raise ValueError("该策略需要识别器")
    password = options.get("password", "")
    suffix = src.suffix.lower()
    protected = False
    if strategy == "full" and suffix == ".pdf" and password:
        with pdf.open(str(src)) as doc:
            protected = doc.needs_pass
    if strategy == "full" and (suffix not in BOOKS or (suffix == ".pdf" and not protected)):
        kwargs = {k: options[k] for k in _OPTIONS if k in options}
        return base.run_document(runner, src, folder, spec, dpi, **kwargs)
    if suffix not in BOOKS:
        raise ValueError("仅支持 PDF、XPS、EPUB、MOBI、FB2 或 CBZ 文档")
    index = []
    with _document(src, password) as doc:
        total = len(doc)
        pages = base.pages_for(spec, total)
        folder.mkdir(parents=True, exist_ok=False)
        if options.get("started"):
            options["started"](len(pages), total)
        with (folder / "document.md").open("x", encoding="utf8") as md, \
                (folder / "document.txt").open("x", encoding="utf8") as txt:
            for number in pages:
                _checkpoint(options)
                begin = time.perf_counter()
                state, result, image, actual_dpi = _page(doc[number-1], dpi, strategy, runner, options)
                row, body, raw = base.save_result(state, src, folder, number, total, actual_dpi, result,
                                                  options.get("explain"), image, options.get("preview"))
                del image, result
                md.write(f"<!-- PDF page {number} -->\n\n{body}\n\n")
                txt.write(("\f\n" if index else "") + raw + "\n")
                md.flush()
                txt.flush()
                row["seconds"] = round(time.perf_counter() - begin, 3)
                index.append(row)
                if options.get("progress"):
                    options["progress"](row, len(index), len(pages))
                else:
                    print(f"{src.name} · 第 {number} 页 · {len(index)}/{len(pages)} · "
                          f"{row['lines']} 行 · {row['tables']} 表", flush=True)
                    for warning in row["warnings"]:
                        print("  提醒：", warning, flush=True)
        base.write(folder / "index.json", base.json_text(index))
    return index


@contextmanager
def _source_pdf(src, password, images):
    """Use the original PDF whenever possible; normalize pictures like PageSource.read."""
    if src.suffix.lower() == ".pdf":
        with _document(src, password) as doc:
            yield doc
        return
    if src.suffix.lower() in BOOKS:
        with _document(src, password) as book:
            if images:
                # Convert from page zero: PyMuPDF 1.28.2 copies internal links
                # by source page number and cannot start conversion at n > 0.
                with pdf.open(stream=book.convert_to_pdf(), filetype="pdf") as converted:
                    yield converted
            else:
                yield book
        return
    with pdf.open() as doc:
        source = base.PageSource(src, None, 96)
        try:
            for number in source.open():
                bgr, _ = source.read(number)
                h, w = bgr.shape[:2]
                scale = min(72 / 96, 14400 / max(h, w))
                page = doc.new_page(width=w * scale, height=h * scale)
                if images:
                    ok, png = cv2.imencode(".png", bgr)
                    if not ok:
                        raise ValueError("无法将图片写入 PDF")
                    page.insert_image(page.rect, stream=png.tobytes())
                del bgr
        finally:
            source.close()
        yield doc


def _rows(folder, total):
    index = json.loads((folder / "index.json").read_text(encoding="utf-8-sig"))
    pages = {}
    for row in index:
        if (row.get("error") or row.get("success") is False or row.get("ok") is False or
                row.get("status") in {"error", "failed", "cancelled", "skipped"}):
            continue
        n = row["page"]
        if (not isinstance(n, int) or not 1 <= n <= total or n in pages or
                row.get("page_count", total) != total):
            raise ValueError("结果索引页码重复或与原文档不符")
        pages[n] = row
    if not pages:
        raise ValueError("没有可导出的成功页")
    for n in sorted(pages):
        yield n, pages[n]


def _page_data(src, folder, n, row):
    name = row.get("file", f"page-{n:05d}.json")
    if not isinstance(name, str) or Path(name).name != name or ":" in name:
        raise ValueError("无效的本地结果文件名")
    path = (folder / name).resolve()
    if path.parent != folder or path.suffix.lower() != ".json":
        raise ValueError("无效的本地结果文件名")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if (data.get("page_index", n - 1) != n - 1 or
            Path(data.get("input_path") or src.name).name.casefold() != src.name.casefold()):
        raise ValueError("识别结果与原文档不匹配")
    w, h = row["width"], row["height"]
    if not all(math.isfinite(v) and v > 0 for v in (w, h)):
        raise ValueError("结果索引缺少有效的原图宽高")
    return pdf.Rect(0, 0, w, h), data["overall_ocr_res"], data.get("layout_v1")


def _text_chunks(value, font, invisible):
    # Droid Sans Fallback can silently write .notdef (U+0000) for Extension A.
    # Only route missing BMP ideographs to the PDF UniGB mapping. Do not
    # re-encode adjacent IPA, combining marks, punctuation, or superscripts.
    start = 0
    if invisible:
        for i, ch in enumerate(value):
            cp = ord(ch)
            if 0x3400 <= cp <= 0x4DBF and not font.has_glyph(cp, fallback=True):
                if start < i:
                    yield value[start:i], False
                yield ch, True
                start = i + 1
    if start < len(value):
        yield value[start:], False


def _write_line(sheet, line, matrix, font, invisible, supplementary=None):
    # Work in displayed (rotated) page space. TextWriter falls back to Noto for
    # missing glyphs, including Chao tone letters. A single fixed font cannot.
    poly = line.poly if len(line.poly) == 4 else _corners(line.box)
    points = [pdf.Point(p) * matrix for p in poly]
    # PaddleX crops tall detections with np.rot90 before classifying 0 / 180.
    # Native quads already have their own reading direction.
    if line.source != "native" and abs(points[3] - points[0]) >= 1.5 * abs(points[1] - points[0]):
        points = points[1:] + points[:1]
    if line.angle in (1, 180):
        points = points[2:] + points[:2]
    tl, tr, br, bl = points
    dx, dy = tr.x - tl.x, tr.y - tl.y
    width, height = math.hypot(dx, dy), abs(bl - tl)
    if min(width, height) < 0.01:
        return
    size = height / (font.ascender - font.descender)
    basepoint = tl + pdf.Point(-dy, dx) * (font.ascender * size / width)
    chunks = []
    pen = pdf.Point(basepoint)
    for value, use_cid in _text_chunks(line.text, font, invisible):
        if use_cid:
            chunks.append((pen, value, None))
            pen = pen + (size, 0)
        else:
            writer = pdf.TextWriter(sheet.rect)
            chunks.append((pen, value, writer))
            if supplementary is not None and not invisible:
                pen = supplementary.append(writer, pen, value, font, size)
            else:
                _, pen = writer.append(pen, value, fontsize=size, font=font)
    advance = pen.x - basepoint.x
    if advance <= 0:
        return
    angle = math.degrees(math.atan2(dy, dx))
    stretch = width / advance
    if not invisible:
        stretch = min(stretch, 1.0)  # do not distort visible text to fill loose boxes
    transform = pdf.Matrix(stretch, 1) * pdf.Matrix(-angle)
    for pos, value, writer in chunks:
        if writer is None:
            sheet.insert_text(pos, value, fontname="china-s", fontsize=size, render_mode=3,
                              morph=(basepoint, transform))
        else:
            writer.write_text(sheet, render_mode=3 if invisible else 0, morph=(basepoint, transform))


def _overlay(doc, layer, mapping):
    # show_pdf_page expects an unrotated destination. Undo /Rotate only for
    # insertion so an offset CropBox still uses its own origin; keep /Rotate.
    for n, sheet in mapping:
        page = doc[n-1]
        rotation = page.rotation
        if rotation:
            page.set_rotation(0)
        try:
            page.show_pdf_page(page.rect, layer, sheet, rotate=rotation, keep_proportion=False)
        finally:
            if rotation:
                page.set_rotation(rotation)


def _save_new(doc, dest, encryption):
    dest.parent.mkdir(parents=True, exist_ok=True)
    # PyMuPDF reopens named file handles by path. Publish only a complete file,
    # using a same-filesystem operation that atomically refuses existing targets.
    with TemporaryDirectory(prefix=".lingocr-", dir=dest.parent) as temp:
        finished = Path(temp) / "result.pdf"
        doc.save(finished, deflate=True, **encryption)
        if os.name == "nt":
            finished.rename(dest)
        else:
            os.link(finished, dest)


def searchable(src: Path, folder: Path, dest: Path, password="", *, mode="layered") -> Path:
    """从本地索引导出新 PDF；双层保留全部原页，纯文本仅含选中的成功页。"""
    src, folder, dest = Path(src), Path(folder).resolve(), Path(dest)
    if mode not in {"layered", "text"}:
        raise ValueError("导出模式须为 layered 或 text")
    if dest.exists() or dest.resolve() == src.resolve():
        raise FileExistsError("目标已存在，请另选新文件名")
    layered = mode == "layered"
    with _source_pdf(src, password, layered) as doc, pdf.open() as layer:
        font = pdf.Font("cjk")
        mapping = []
        has_text = False
        supplementary = None
        for n, row in _rows(folder, len(doc)):
            page = doc[n-1]
            canvas, ocr, layout = _page_data(src, folder, n, row)
            lines = list(_ocr_lines(ocr, canvas))
            has_text |= bool(lines)
            if layered:
                existing = list(_native(page, page.rotation_matrix * page.rect.torect(canvas), canvas))
                lines = [s for s in lines if s.source != "native" and not _duplicate(s, existing)]
                if not lines:
                    continue
            sheet = layer.new_page(width=page.rect.width, height=page.rect.height)
            matrix = canvas.torect(sheet.rect)
            if not layered and layout is not None:
                try:
                    from layout_restore import validate
                    from layout_pdf import draw_layout, SupplementaryHan
                    validate(layout, ocr, row["width"], row["height"])
                    supplementary = supplementary or SupplementaryHan()
                    handled = draw_layout(sheet, layout, ocr, matrix, font, supplementary)
                    lines = [s for s in lines if s.source_index not in handled]
                except Exception as exc:
                    # A failed draw may have emitted a partial page. Discard it, never overprint.
                    import warnings
                    warnings.warn(f"第 {n} 页布局不可用（{type(exc).__name__}），改用原行框")
                    layer.delete_page(-1)
                    sheet = layer.new_page(width=page.rect.width, height=page.rect.height)
            for line in lines:
                _write_line(sheet, line, matrix, font, layered, supplementary if layout is not None else None)
            mapping.append((n, sheet.number))
        if not has_text:
            raise ValueError("成功页没有可导出的文字")
        if mapping:
            layer.subset_fonts()  # never subset fonts of the original PDF
            if supplementary is not None:
                supplementary.finish(layer)
        if layered:
            _overlay(doc, layer, mapping)
            _save_new(doc, dest, dict(encryption=pdf.PDF_ENCRYPT_KEEP))
        else:
            encryption = {}
            if doc.needs_pass:
                encryption = dict(encryption=pdf.PDF_ENCRYPT_AES_256, user_pw=password)
            _save_new(layer, dest, encryption)
    return dest
