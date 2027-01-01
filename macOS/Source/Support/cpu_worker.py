#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""One CPU owner per GUI/CLI worker. stdin/stdout are bounded, local binary frames."""
from pathlib import Path
import hashlib
import importlib
import json
import math
import os
import struct
import sys

# Non-model imports used by the source modules loaded from Resources at runtime.
import collections, concurrent.futures, dataclasses, html.parser, statistics, unicodedata
from bisect import bisect_left
from PIL import Image
from rapidfuzz.distance import Levenshtein
import cv2
import numpy as np
import onnxruntime as ort
import pyclipper

ROOT = (Path(sys.executable) if getattr(sys, "frozen", False) else Path(__file__)).resolve().parents[1]
MODEL = ROOT / "Resources" / "Models"
MODEL_NAME = "cheeseocrV1.1"
MAX_FRAME = 32 * 1024 * 1024
MAX_PIXELS = 18_050_000


def verify():
    # Never import application code from the current directory or user site.
    sums = MODEL / "SHA256SUMS"
    if hashlib.sha256(sums.read_bytes()).hexdigest() != "76e1e95764be8138625a42f9a435488c83cbcc45207b87cfab6bd6600361f379":
        raise ValueError("模型及代码清单不一致")
    expected = set()
    for line in sums.read_text(encoding="utf-8").splitlines():
        sha, name = line.split("  ", 1)
        path = MODEL / name
        if not path.resolve().is_relative_to(MODEL) or path.is_symlink():
            raise ValueError("非法资源路径")
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                raise ValueError("CPU 资源校验失败: " + name)
        expected.add(name)
    actual = {p.relative_to(MODEL).as_posix() for p in MODEL.rglob("*") if p.is_file() and p != sums and p.name != ".DS_Store"}
    if expected != actual:
        raise ValueError("CPU 资源目录存在缺失或多余文件")


def hint(box, kind, group, row=0, col=0, rs=1, cs=1):
    x, y = map(math.floor, box[:2])
    right, bottom = map(math.ceil, box[2:])
    return [x, y, right - x, bottom - y, kind, group, row, col, rs, cs]


def layout_hints(image, data, reader, warnings):
    from layout_restore import restore_page
    hints = []
    for i, block in enumerate(data.get("parsing_res_list", [])):
        if block.get("block_label") == "image":
            hints.append(hint(block["block_bbox"], 14, 100000+i))
    if data.get("visual_review_v1", {}).get("whole_image"):
        return hints
    result = restore_page(image, data, reader)
    warnings.extend(result["warnings"])
    for i, block in enumerate(result["blocks"], start=1):
        if block["kind"] == "paragraph":
            hints.append(hint(block["box"], 16, 200000+i))
        if block["kind"] != "table":
            continue
        xs, ys, cells = block["xs"], block["ys"], block["cells"]
        if len(hints) + 1 + len(cells) > 16384:
            warnings.append("表格过多，部分区域改用本地几何分析")
            continue
        kind = 21 if block.get("borderless") else 20
        hints.append(hint(block["box"], kind, -i, rs=len(ys)-1, cs=len(xs)-1))
        for c in cells:
            row, col, rs, cs = (c[key] for key in ("r", "c", "rs", "cs"))
            coords = [xs[col], ys[row], xs[col+cs], ys[row+rs]]
            hints.append(hint(coords, 3, -i, row, col, rs, cs))
    return hints


def load():
    sys.dont_write_bytecode = True
    verify()
    sys.path.insert(0, str(MODEL))
    # The GUI defaults are deterministic even when launched by a shell.
    os.environ["LING_CROP_REVIEW"] = os.environ["LING_VISUAL_REVIEW"] = "1"
    for key in ("LINGOCR_LOW_MEMORY", "LINGOCR_THREADS"):
        os.environ.pop(key, None)
    from static_backend import StaticTextRunner, cpu_models
    for part in ("crop60", "review59", "visual59.chuan59", "visual59.vertical59",
                 "visual59.cover59", "visual59.square59", "symbol67", "asp67", "star67",
                 "tail67", "pinyin67", "layout_restore", "layout_grid", "grid67", "layout_paragraph"):
        importlib.import_module(part)
    runner = StaticTextRunner(cpu_models(frontend=True))
    cfg = runner.cfg
    if (cfg["profile"], cfg["cpu_sessions"], cfg["num_classes"], cfg["noise_review"],
        cfg["bracket_guard"], cfg["device"]) != (MODEL_NAME, 22, 20901, "R2", True, "cpu"):
        runner.close()
        raise RuntimeError("CPU 识别器配置不匹配")
    return runner


def recognize(runner, request, images):
    from static_front import _orient
    import review59, symbol67
    op, orient = request["op"], request["orient"]
    if op == "lines":
        if orient:
            _orient(images, runner.cls)
        values = list(runner.lines.recognize(images))
        if len(values) != len(images):
            raise ValueError("行数不一致")
        return {"lines": values}
    image, = images
    classifier = runner.cls
    try:
        if not orient:
            runner.cls = lambda x: np.tile(np.float32([[1, 0]]), (len(x), 1))
        result = runner.page(image)
    finally:
        runner.cls = classifier
    notes = list(runner.table_recognition_pipeline.warnings)
    review59.refine(image, result, runner.lines, notes)
    symbol67.review(image, result, runner.lines, {}, notes)
    data = result.json["res"]
    hints = layout_hints(image, data, runner.lines, notes) if op == "layout" else []
    ocr = data["overall_ocr_res"]
    rows, boxes = [], []
    for text, box in zip(ocr["rec_texts"], ocr["rec_boxes"], strict=True):
        if text.strip():
            rows.append(text)
            boxes.append(hint(box, 0, 0)[:4])
    return {"lines": rows, "boxes": boxes, "hints": hints, "warnings": list(dict.fromkeys(notes))}


def read_exact(n):
    body = sys.stdin.buffer.read(n)
    if len(body) != n:
        raise EOFError
    return body


def read_request():
    size, = struct.unpack(">I", read_exact(4))
    if not 0 < size <= 4096:
        raise ValueError("请求头过长")
    req = json.loads(read_exact(size))
    if req["op"] not in ("page", "layout", "lines") or type(req["orient"]) is not bool:
        raise ValueError("请求类型不支持")
    if not 1 <= len(req["sizes"]) <= (8 if req["op"] == "lines" else 1):
        raise ValueError("图像数量无效")
    images = []
    for w, h in req["sizes"]:
        if type(w) is not int or type(h) is not int or not (1 <= w <= 8192 and 1 <= h <= 8192 and w*h <= MAX_PIXELS):
            raise ValueError("图像尺寸无效")
        rgba = np.frombuffer(read_exact(w*h*4), np.uint8).reshape(h, w, 4)
        images.append(cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR))
    return req, images


def write_frame(obj):
    buf = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if len(buf) > MAX_FRAME:
        raise ValueError("单页结果超出限制")
    sys.stdout.buffer.write(struct.pack(">I", len(buf)) + buf)
    sys.stdout.buffer.flush()


def self_test(runner):
    image = np.full((112, 512, 3), 255, np.uint8)
    cv2.putText(image, "OCR 1234", (20, 78), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 3, cv2.LINE_AA)
    for op in ("lines", "page", "layout"):
        out = recognize(runner, {"op": op, "orient": op != "lines"}, [image.copy()])
        if len(out["lines"]) != 1 or "1234" not in out["lines"][0] or out.get("warnings"):
            raise RuntimeError(f"{op} 合成样例未通过：{out}")
    print(MODEL_NAME, "CPU | 22 sessions | R2 | ORT", ort.__version__, "| line/page/layout OK")


def main():
    check = sys.argv[1:] == ["--self-test"]
    try:
        runner = load()
    except Exception as exc:
        if check:
            raise
        write_frame({"error": f"CPU 初始化失败（{type(exc).__name__}），请核对应用资源和运行库。"})
        return 2
    try:
        if check:
            self_test(runner)
            return 0
        write_frame({"model": MODEL_NAME, "sessions": runner.cfg["cpu_sessions"]})
        while True:
            try:
                req, images = read_request()
            except EOFError:
                return 0
            try:
                write_frame(recognize(runner, req, images))
            except Exception as exc:
                # Do not echo the original page or its content to logs.
                write_frame({"error": f"CPU 处理失败（{type(exc).__name__}），请尝试降低分辨率或按行识别。"})
            finally:
                del images
    finally:
        runner.close()


if __name__ == "__main__":
    raise SystemExit(main())
