"""Bounded-memory PDF rendering and per-page / document exports for the local CLI."""
from contextlib import closing
from pathlib import Path
import json
import math
import re
import time

import cv2
import pypdfium2 as pdfium

from markdown_rows import rebuild_markdown


def pages_for(spec, total):
    if total < 1:
        raise ValueError("PDF 没有页面")
    if spec is None:
        return range(1, total + 1)
    numbers = set()
    for section in spec.split(","):
        m = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", section.strip())
        if not m:
            raise ValueError("页码示例：--pages 1,3-5（从 1 开始）")
        first, last = int(m[1]), int(m[2] or m[1])
        if not 1 <= first <= last <= total:
            raise ValueError(f"页码 {section} 无效，PDF 共 {total} 页")
        numbers.update(range(first, last + 1))
    return sorted(numbers)


def render(doc, number, dpi):
    # PDFium honors the page rotation and crop box. Copy before closing the bitmap.
    with closing(doc[number - 1]) as page:
        width, height = page.get_size()
        if not all(math.isfinite(v) and v > 0 for v in (width, height)):
            raise ValueError("PDF 页面尺寸无效")
        scale = min(dpi / 72, 4800 / max(width, height))
        with closing(page.render(scale=scale, rev_byteorder=False)) as bitmap:
            image = bitmap.to_numpy()
            if image.ndim == 2 or image.shape[2] == 1:
                image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
            return image[:, :, :3].copy(), round(72 * scale, 2)


def write(path, text):
    with path.open("x", encoding="utf8", newline="\n") as f:
        f.write(text)
        if not text.endswith("\n"):
            f.write("\n")


def json_text(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)


def rewrite_images(out, stem, md, data):
    text = md["markdown_texts"]
    for i, (key, image) in enumerate(md["markdown_images"].items(), 1):
        name = f"images/{stem}-{i:02d}.png"
        (out/"images").mkdir(exist_ok=True)
        with (out/name).open("xb") as f:
            image.save(f, format="PNG")
        text = text.replace(key, name)
        for item in data.get("table_res_list", []):
            item["pred_html"] = item["pred_html"].replace(key, name)
        for item in data.get("parsing_res_list", []):
            item["block_content"] = item["block_content"].replace(key, name)
    return text


def export_page(runner, src, out, num, total, dpi, result):
    stem = f"page-{num:05d}"
    cfg = runner.cfg
    data = getattr(runner, "page_data", None)
    if data is None:
        data = result.json["res"]
    ocr = data["overall_ocr_res"]
    for part in (data, ocr, data["layout_det_res"]):
        part.update(input_path=src.name, page_index=num-1)
    raw = "\n".join(ocr["rec_texts"])
    tables = data.get("table_res_list", [])
    for part in [ocr] + [t["table_ocr_pred"] for t in tables]:
        if "rec_scores" in part:
            part["rec_scores"] = [None] * len(part.get("rec_texts", []))
    warnings = list(runner.table_recognition_pipeline.warnings)
    md = rewrite_images(out, stem, result.markdown, data)
    if not md.strip() and raw.strip():
        warnings.append("版面 Markdown 为空，保留检测行文本")
    md = rebuild_markdown(data, md)
    audit = data.get("visual_review_v1", {})
    if not raw.strip() and not audit.get("whole_image"):
        warnings.append("无文字检出，请核对是否为空白页")
    layout = getattr(runner, "layout_v1", None)
    fragments = [t["pred_html"] for t in tables]
    if layout is not None:
        warnings.extend(layout["warnings"])
        if any(b["kind"] == "table" for b in layout["blocks"]):
            try:
                from layout_markdown import compose
                revised, html, notes = compose(data, md, layout)
                if not revised.strip() or not html:
                    raise ValueError("空表格输出")
                md, fragments = revised, html
                warnings.extend(notes)
            except Exception as exc:
                warnings.append(f"表格版面稿写出失败（{type(exc).__name__}），保留原稿")
        data["layout_v1"] = layout
    assets = []
    for j, fragment in enumerate(fragments, 1):
        name = f"{stem}-table-{j:02d}.html"
        # OCR content is untrusted. Standalone table pages allow no scripts or remote requests.
        head = ('<!doctype html><meta charset="utf-8">'
                '<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; '
                'img-src &apos;self&apos;; style-src &apos;unsafe-inline&apos;">'
                '<style>table{border-collapse:collapse}td,th{padding:.4em;border:1px solid #999}</style>')
        write(out/name, head + fragment)
        assets.append(name)
    record = dict(page=num, page_count=total, dpi=dpi, pipeline=getattr(runner, "pipeline_name", "PP-StructureV3"),
                  model=cfg["profile"], weight=cfg["files"]["recognizer.pdparams"],
                  mode=cfg["mode"], views=cfg["views"], device=cfg["device"],
                  dictionary=cfg["dictionary"], classes=cfg["num_classes"],
                  recognition_crops=runner.rec.count, cell_rereads=runner.table_recognition_pipeline.cell_reads,
                  lines=len(ocr["rec_texts"]), blocks=len(data["parsing_res_list"]), tables=len(fragments),
                  table_files=assets, file=stem+".json", warnings=warnings)
    if audit:
        record.update(visual_reviews=len(audit.get("changes", ())), figure_count=int(bool(audit.get("figure"))),
                      image_only=bool(audit.get("whole_image")))
    if layout is not None:
        record.update(restore_layout=True, layout_version=1, model_tables=len(tables),
                      restored_tables=sum(b["kind"] == "table" for b in layout["blocks"]),
                      layout_ms=layout["elapsed_ms"], layout_rereads=layout["rereads"])
    for key in ("backend", "layout_backend", "line_input", "threads", "graphs", "buffer_cache", "device_note",
                "memory_mode", "dynamic_width", "cpu_sessions", "noise_review", "bracket_guard", "review_fallbacks"):
        if key in cfg:
            record[key] = cfg[key]
    data.update(page_count=total, lingocr=record)
    write(out/(stem+".json"), json_text(data))
    write(out/(stem+".md"), md)
    write(out/(stem+".raw.txt"), raw)
    return record, md, raw


class PageSource:
    """One document, one reader. PDFium is never called simultaneously from two threads."""
    def __init__(self, path, spec, dpi):
        self.path, self.spec, self.dpi = path, spec, dpi
        self.pdf = path.suffix.lower() == ".pdf"
        self.doc = None

    def open(self):
        if self.pdf:
            self.doc = pdfium.PdfDocument(self.path)
            self.count = len(self.doc)
        else:
            from PIL import Image
            self.doc = Image.open(self.path)
            self.count = getattr(self.doc, "n_frames", 1)
        self.pages = pages_for(self.spec, self.count)
        return self.pages

    def read(self, n):
        if self.pdf:
            return render(self.doc, n, self.dpi)
        import numpy as np
        from PIL import ImageOps
        self.doc.seek(n - 1)
        im = ImageOps.exif_transpose(self.doc)
        if "A" in im.getbands() or "transparency" in im.info:
            from PIL import Image
            rgba = im.convert("RGBA")
            im = Image.new("RGB", rgba.size, "white")
            im.paste(rgba, mask=rgba.getchannel("A"))
        if min(im.size) < 2:
            raise ValueError("图片过小")
        return cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2BGR), None

    def close(self):
        if self.doc is not None:
            self.doc.close()
            self.doc = None


def snapshot(runner):
    from types import SimpleNamespace as Meta
    tables = runner.table_recognition_pipeline
    return Meta(cfg=dict(runner.cfg), rec=Meta(count=runner.rec.count),
                pipeline_name=getattr(runner, "pipeline_name", "PP-StructureV3"),
                table_recognition_pipeline=Meta(cell_reads=tables.cell_reads, warnings=list(tables.warnings)))


def prepare_page(runner, image, result, restore_layout=False):
    """Keep OCR, including optional cell reads, on the engine owner thread."""
    state = snapshot(runner)
    # Only whole scans reach this entry. Native and mixed PDF crops keep the original OCR.
    if state.pipeline_name == "cheese-ocr-text" and hasattr(runner, "lines"):
        try:
            from review59 import refine
            refine(image, result, runner.lines, state.table_recognition_pipeline.warnings)
        except Exception as exc:
            state.table_recognition_pipeline.warnings.append(
                f"专项复核未完成（{type(exc).__name__}），请核对原图")
    if not restore_layout or result.json["res"].get("visual_review_v1", {}).get("whole_image"):
        return state
    state.page_data = result.json["res"]
    try:
        from layout_restore import restore_page
        reader = getattr(runner, "lines", None) or getattr(runner.rec, "reader", None)
        state.layout_v1 = restore_page(image, state.page_data, reader)
    except Exception as exc:
        state.table_recognition_pipeline.warnings.append(
            f"版面还原失败（{type(exc).__name__}），已保留原始文字和版面")
    return state


def save_result(state, src, out, number, total, dpi, result, explain, image, preview):
    dims = image.shape[:2]
    row, body, raw = export_page(state, src, out, number, total, dpi, result)
    if explain:
        from letter_forms import forms_for
        write(out/f"page-{number:05d}.forms.json", json_text(list(forms_for(raw.split("\n")))))
    if preview:
        ratio = min(1.0, 1152/max(dims))
        small = cv2.resize(image, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA) if ratio < 1 else image
        ok, jpg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 87])
        if not ok:
            raise ValueError("无法创建预览")
        with (out / f"page-{number:05d}.jpg").open("xb") as f:
            f.write(jpg.tobytes())
    row.update(width=dims[1], height=dims[0])
    return row, body, raw


class Cancelled(Exception):
    pass


def mask_regions(image, areas):
    for area in areas:
        if len(area) != 4 or not all(0 <= v <= 1 for v in area):
            raise ValueError("忽略区域坐标越界")
        x0, y0, x1, y1 = [round(v*image.shape[1-i%2]) for i,v in enumerate(area)]
        if x1 <= x0 or y1 <= y0:
            raise ValueError("忽略区域为空")
        image[y0:y1,x0:x1] = 255


def run_document(runner, src, folder, page_spec=None, dpi=200, *, explain=False, preview=False,
                 progress=None, cancelled=None, areas=(), started=None, paused=None, restore_layout=False):
    """Reader → single owner of Paddle → ordered writer. At most one future on either side."""
    from concurrent.futures import ThreadPoolExecutor
    source = PageSource(src, page_spec, dpi)
    index = []
    with ThreadPoolExecutor(1, thread_name_prefix="render") as reader, \
            ThreadPoolExecutor(1, thread_name_prefix="export") as writer:
        try:
            pages = reader.submit(source.open).result()
            folder.mkdir(parents=True, exist_ok=False)
            if started:
                started(len(pages), source.count)
            with (folder/"document.md").open("x", encoding="utf8") as md, \
                    (folder/"document.txt").open("x", encoding="utf8") as txt:
                def commit(begin, *args):
                    row, body, raw = save_result(*args)
                    md.write(f"<!-- PDF page {row['page']} -->\n\n{body}\n\n")
                    txt.write(("\f\n" if index else "")+raw+"\n")
                    md.flush(); txt.flush()
                    row["seconds"] = round(time.perf_counter()-begin, 3)
                    index.append(row)
                    if progress:
                        progress(row, len(index), len(pages))
                    else:
                        print(f"{src.name} · 第 {row['page']} 页 · {len(index)}/{len(pages)} · {row['lines']} 行 · {row['tables']} 表", flush=True)
                        for warning in row["warnings"]:
                            print("  提醒：", warning, flush=True)
                future = reader.submit(source.read, pages[0])
                pending = None
                try:
                    for i, number in enumerate(pages):
                        if paused and paused():
                            if pending:
                                done, pending = pending, None
                                done.result()
                            while paused() and not (cancelled and cancelled()):
                                time.sleep(0.1)
                        if cancelled and cancelled():
                            raise Cancelled("已停止，已完成的页面保留")
                        begin = time.perf_counter()
                        image, actual_dpi = future.result()
                        future = reader.submit(source.read, pages[i+1]) if i+1 < len(pages) else None
                        mask_regions(image, areas)
                        result = runner.page(image)
                        state = prepare_page(runner, image, result, restore_layout)
                        if pending:
                            done, pending = pending, None
                            done.result()
                        pending = writer.submit(commit, begin, state, src, folder, number,
                                                source.count, actual_dpi, result, explain, image, preview)
                        del state, image, result
                finally:
                    if pending:
                        pending.result()
            write(folder/"index.json", json_text(index))
        finally:
            reader.submit(source.close).result()
    return index


def process_pdfs(files, out, device, profile, page_spec, dpi, views=1, *, mode="text", explain=False, restore_layout=True):
    from local_recognizer import text_runner
    if mode != "text":
        raise ValueError("CPU 精简版仅支持快速文字")
    for src in files:
        with closing(PageSource(src, page_spec, dpi)) as source:
            source.open()
    print(f"正在加载本机 {profile} · {mode}…", flush=True)
    with closing(text_runner(device, profile, views)) as runner:
        print("output:", out.resolve(), flush=True)
        if len(files) > 1:
            out.mkdir(parents=True, exist_ok=False)
        for idx, src in enumerate(files, 1):
            folder = out if len(files)==1 else out / f"{idx:03d}-{src.stem[:72]}"
            run_document(runner, src, folder, page_spec, dpi, explain=explain, restore_layout=restore_layout)
