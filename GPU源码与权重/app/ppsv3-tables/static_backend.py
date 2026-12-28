"""Shared static FP32 line recognition. Fast CPU text does not import Paddle/PaddleX."""
from pathlib import Path
from types import SimpleNamespace
from html import escape
from collections import defaultdict
import json, os, sys
import numpy as np
import cv2
from local_recognizer import DEFAULT, DICT19, V2, HAN19, WEIGHT, PROFILES, gray_line, engine
from ocr_common import CharSet, greedy_decode
from recognize09 import pieces, bucket, resized
from static_front import DET_MAX_SIDE, extract

ASSETS = Path(__file__).resolve().parent / "static_cpu"
PIN = "ea75f64f6bbad7e58ee3a882e316be9ebac574e3a460ce6f184cf406284d13bc"
SOURCE = "af1f6f8ee84ddd08d20767b9d5e1a95d5498f2681bb516edd46d7078bfecf449"


def _runtime():
    manifest = ASSETS / "assets.json"
    if engine.digest(manifest) != PIN or PROFILES[DEFAULT][1] != SOURCE:
        raise ValueError("静态模型清单与正式版不一致")
    assets = json.loads(manifest.read_bytes())
    runtime = ASSETS / "runtime"
    for folder, items in ((ASSETS, assets["graphs"]), (runtime, assets["runtime"])):
        for name, expected in items.items():
            if engine.digest(folder / name) != expected:
                raise ValueError(f"静态推理组件校验失败：{name}")
    sys.path.insert(0, str(runtime))
    try:
        import onnxruntime as ort
    finally:
        sys.path.remove(str(runtime))
    if ort.__version__ != "1.32.0" or not Path(ort.__file__).resolve().is_relative_to(runtime):
        raise RuntimeError("没有加载配套的 CPU 运行库")
    return ort, assets["graphs"]


def _cache_buffers():
    """Avoid reserving large arenas on small or already busy Windows machines."""
    override = os.getenv("LINGOCR_LOW_MEMORY")
    if override in {"0", "1"}:
        return override == "0"
    if sys.platform == "win32":
        import ctypes as ct
        class Mem(ct.Structure):
            _fields_ = [("length",ct.c_ulong),("load",ct.c_ulong),("total",ct.c_ulonglong),
                        ("free",ct.c_ulonglong),("other",ct.c_ulonglong*5)]
        mem = Mem()
        mem.length = ct.sizeof(mem)
        if ct.windll.kernel32.GlobalMemoryStatusEx(ct.byref(mem)):
            return mem.total >= 10 * 1024**3 and mem.free >= 1536 * 1024**2
    return False


def _session(ort, name, threads, cache):
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = threads
    opt.inter_op_num_threads = 1
    opt.enable_mem_pattern = False
    opt.enable_cpu_mem_arena = cache
    opt.add_session_config_entry("session.intra_op.allow_spinning", "0")
    opt.add_session_config_entry("session.inter_op.allow_spinning", "0")
    graph = ort.InferenceSession(str(ASSETS / name), sess_options=opt, providers=["CPUExecutionProvider"])
    if name == "rec.onnx":
        meta = graph.get_modelmeta().custom_metadata_map
        if meta.get("weights_sha256") != SOURCE or meta.get("dictionary") != DICT19:
            raise ValueError("静态图使用了非预期的权重或字典")
    inp, = graph.get_inputs()
    def predict(data):
        result, = graph.run(None, {inp.name: np.ascontiguousarray(data, dtype=np.float32)})
        return result
    return predict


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
            if ids.shape != (len(batch), width // 8):
                raise ValueError("静态识别图返回异常帧数")
            for (i, j, _), path in zip(batch, ids, strict=True):
                result[i][j] = greedy_decode(path.tolist(), chars)
    return [" ".join(row) for row in result]


class StaticLineReader:
    """One verified CTC model; accepts line crops, never runs page detection."""
    def __init__(self, cs, predict, cfg):
        self.cs, self.predict, self.cfg = cs, predict, cfg

    def recognize(self, crops):
        return _recognize(crops, self.predict, self.cs.characters)

    def close(self):
        self.predict = None


def cpu_models(*, frontend=False):
    """PaddleX supplies its own detector and orientation model in layout mode."""
    cv2.setNumThreads(1)
    ort, graphs = _runtime()
    dictionary = V2 / "dict.txt"
    if not dictionary.is_file():
        dictionary = HAN19 / "dict19.txt"
    cs = CharSet.from_file(dictionary, True)
    if cs.sha256 != DICT19 or cs.num_classes != 19650:
        raise ValueError("静态识别器的字典不匹配")
    cores = os.cpu_count() or 1
    default = min(6, max(1, cores // 2))
    threads = min(8, cores, max(1, int(os.getenv("LINGOCR_THREADS", str(default)))))
    cache = _cache_buffers()
    det = cls = None
    if frontend:
        det = _session(ort, "det.onnx", threads, cache)
        cls = _session(ort, "cls.onnx", threads, cache)
    else:
        graphs = {"rec.onnx": graphs["rec.onnx"]}
    read = _session(ort, "rec.onnx", threads, cache)
    cfg = dict(profile=DEFAULT, files={WEIGHT: SOURCE}, dictionary=DICT19,
               num_classes=cs.num_classes, views=1, mode="single", device="cpu",
               backend="onnxruntime-fp32", line_input="gray3", graphs=graphs,
               threads=threads, buffer_cache=cache)
    return StaticLineReader(cs, read, cfg), det, cls


class StaticTextRunner:
    pipeline_name = "cheese-ocr-text"

    def __init__(self, models=None):
        self.lines, self.det, self.cls = models or cpu_models(frontend=True)
        self.cfg = self.lines.cfg
        self.threads = self.cfg.get("threads")
        self.cache = self.cfg.get("buffer_cache")
        self.rec = SimpleNamespace(count=0)
        self.table_recognition_pipeline = SimpleNamespace(warnings=[], cell_reads=0)

    def page(self, image):
        polys, angles, crops = extract(image, self.det, self.cls)
        self.rec.count = sum(min(z.shape[:2]) > 1 for z in crops)
        texts = self.lines.recognize(crops)
        boxes = [np.concatenate((p.min(axis=0), p.max(axis=0))).tolist() for p in polys]
        points = [p.tolist() for p in polys]
        ocr = dict(model_settings=dict(use_doc_preprocessor=False, use_textline_orientation=True),
                   dt_polys=points, text_type="general", textline_orientation_angles=angles,
                   text_det_params=dict(limit_side_len=DET_MAX_SIDE, limit_type="max", thresh=.2,
                                        max_side_limit=DET_MAX_SIDE, box_thresh=.45, unclip_ratio=1.4),
                   text_rec_score_thresh=0, return_word_box=False, rec_texts=texts,
                   rec_scores=[None] * len(texts), rec_polys=points, rec_boxes=boxes)
        data = dict(overall_ocr_res=ocr, layout_det_res={"boxes": []}, table_res_list=[], parsing_res_list=[])
        md = {"markdown_images": {}, "markdown_texts": "  \n".join(escape(s) for s in texts)}
        return SimpleNamespace(json={"res": data}, markdown=md)

    def close(self):
        self.lines.close()
        self.det = self.cls = None
