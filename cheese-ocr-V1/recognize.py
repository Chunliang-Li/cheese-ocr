"""cheese-ocr-V1: read upright, pre-cropped text lines. No page detection or layout."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Optional, Sequence, List

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent


def checked(name, manifest):
    path = HERE / name
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != manifest["sha256"][name]:
            raise ValueError(f"校验失败，请恢复原文件：{name}")
    return path


def alphabet(manifest):
    raw = checked("dict.txt", manifest).read_bytes()
    entries = raw.decode("utf-8-sig").split(chr(10))
    if entries and entries[-1] == "":
        entries.pop()
    entries = [entry.removesuffix(chr(13)) for entry in entries]
    chars = ["", *entries, " "]
    if len(chars) != 19650 or len(set(chars)) != len(chars):
        raise ValueError("字符表不匹配，不能按通用 OCR 字典解码")
    return chars


def cpu_reader(manifest):
    import onnxruntime as ort

    opt = ort.SessionOptions()
    opt.intra_op_num_threads = min(6, max(1, (os.cpu_count() or 1) // 2))
    opt.inter_op_num_threads = 1
    opt.enable_mem_pattern = False
    graph = checked("cheese-ocr-V1.onnx", manifest)
    session = ort.InferenceSession(str(graph), sess_options=opt, providers=["CPUExecutionProvider"])
    inp, = session.get_inputs()

    def predict(data):
        result, = session.run(None, {inp.name: np.ascontiguousarray(data, dtype=np.float32)})
        return result

    return predict


def gpu_reader(manifest):
    os.environ.setdefault("FLAGS_use_mkldnn", "0")
    os.environ.setdefault("FLAGS_allocator_strategy", "auto_growth")
    import paddle as pd
    import paddle.inference as pi

    if pd.__version__ != "3.4.0" or not pd.is_compiled_with_cuda() or pd.device.cuda.device_count() < 1:
        raise RuntimeError("GPU 示例需 PaddlePaddle GPU 3.4.0 及可用的 NVIDIA CUDA 设备")
    graph = checked("paddle/inference.json", manifest)
    weights = checked("paddle/inference.pdiparams", manifest)
    if os.name == "nt" and not str(graph).isascii():
        if Path.cwd().resolve() != HERE:
            raise ValueError("Windows 中文路径：请先进入模型目录，再运行脚本，或改用纯英文路径。")
        graph, weights = graph.relative_to(HERE), weights.relative_to(HERE)
    pd.set_device("gpu:0")
    cfg = pi.Config(str(graph), str(weights))
    cfg.exp_disable_mixed_precision_ops({"feed", "fetch"})
    cfg.disable_mkldnn()
    cfg.enable_use_gpu(100, 0, pi.PrecisionType.Float32)
    cfg.enable_new_ir(True)
    cfg.enable_new_executor()
    cfg.set_optimization_level(0)
    cfg.enable_memory_optim()
    cfg.disable_glog_info()
    if not cfg.use_gpu() or cfg.gpu_device_id() != 0:
        raise RuntimeError("无法启用 GPU 0")
    model = pi.create_predictor(cfg)
    input_name, = model.get_input_names()
    output_name, = model.get_output_names()
    feed = model.get_input_handle(input_name)
    result = model.get_output_handle(output_name)

    def predict(data):
        feed.reshape(list(data.shape))
        feed.copy_from_cpu(np.ascontiguousarray(data, dtype=np.float32))
        if model.run() is False:
            raise RuntimeError("Paddle 推理未完成")
        return result.copy_to_cpu()

    return predict


def gray_line(image):
    return cv2.cvtColor(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)


def pieces(im):
    """Retain all pixels apart from a verified vertical gutter separating cells."""
    h, w = im.shape[:2]
    if w < 5*h:
        return [im]
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    level, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_OTSU | cv2.THRESH_BINARY)
    content = (gray < min(202, max(70, level + 15))).any(axis=0)
    xs = np.flatnonzero(content)
    if len(xs) < 2:
        return [im]
    cuts = np.flatnonzero(np.diff(xs) > 1.35*h)
    if not len(cuts):
        return [im]
    pad = max(2, round(.13*h))
    start = [0]+[max(0, int(xs[k+1])-pad) for k in cuts]
    end = [min(w, int(xs[k])+pad+1) for k in cuts]+[w]
    return [im[:,a:b].copy() for a,b in zip(start,end)]


def bucket(im, scale=1.):
    h,w = im.shape[:2]
    width = 48*w/h*scale
    return next((k for k in (320, 640, 960, 1280, 1600, 1920) if width <= k),1920)


def resized(im, width, scale=1.):
    h,w = im.shape[:2]
    true_w = min(width, max(1, math.ceil(48*w/h*scale)))
    out = np.zeros((3,48,width), dtype=np.float32)
    z=cv2.resize(im,(true_w,48),interpolation=cv2.INTER_LINEAR)
    out[:,:,:true_w] = z.transpose(2,0,1).astype('float32')/127.5-1.
    return out


def greedy_decode(ids: Iterable[int], characters: Sequence[str]) -> str:
    """Standard CTC greedy decode: collapse consecutive equal tokens, drop blank."""
    out: List[str] = []
    prev: Optional[int] = None
    for idx in ids:
        i = int(idx)
        if i != 0 and i != prev:
            out.append(characters[i])
        prev = i
    return "".join(out)


def _recognize(crops, predict, chars):
    # Identical width order, gutter splitting and padding to recognize09.infer(adaptive).
    result = [[] for _ in crops]
    groups = defaultdict(list)
    for i in sorted(range(len(crops)), key=lambda k: crops[k].shape[1] / crops[k].shape[0]):
        if min(crops[i].shape[:2]) < 2:
            continue
        for part in pieces(gray_line(crops[i])):
            groups[bucket(part)].append((i, len(result[i]), part))
            result[i].append("")
    for width, cells in groups.items():
        batch_size = max(2, 11520 // width)
        for start in range(0, len(cells), batch_size):
            batch = cells[start:start + batch_size]
            data = np.stack([resized(z, width) for _, _, z in batch])
            ids = predict(data)
            if ids.dtype.kind not in "iu" or ids.shape != (len(batch), width // 8) or ids.min() < 0 or ids.max() >= len(chars):
                raise ValueError("应返回 B × (W/8) 个整型 CTC 编号，范围为 0 至 19649")
            for (i, j, _), path in zip(batch, ids, strict=True):
                result[i][j] = greedy_decode(path.tolist(), chars)
    return [" ".join(row) for row in result]


def read_image(path):
    raw = path.read_bytes()
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR) if raw else None
    if image is None or min(image.shape[:2]) < 2:
        raise ValueError(f"无效行图：{path}")
    return image


def main():
    parser = argparse.ArgumentParser(description="按传入顺序识别已裁正的文字行图片，每张输出一行。")
    parser.add_argument("images", nargs="+", type=Path)
    parser.add_argument("--device", choices=("cpu", "gpu"), default="cpu")
    args = parser.parse_args()
    manifest = json.loads((HERE / "model.json").read_bytes())
    chars = alphabet(manifest)
    predict = (cpu_reader if args.device == "cpu" else gpu_reader)(manifest)
    for start in range(0, len(args.images), 96):
        images = [read_image(p) for p in args.images[start:start + 96]]
        for text in _recognize(images, predict, chars):
            print(text)


if __name__ == "__main__":
    main()
