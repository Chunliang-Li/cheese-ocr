"""Shared static FP32 line recognition. Fast CPU text does not import Paddle/PaddleX."""
from pathlib import Path
from types import SimpleNamespace
from html import escape
import json, os, sys
import numpy as np
import cv2
from local_recognizer import DEFAULT, DICT19, V2, HAN19, WEIGHT, PROFILES, engine
from ocr_common import CharSet
from static_front import DET_MAX_SIDE, extract

ASSETS = Path(__file__).resolve().parent / "static_cpu"
PIN = "6213ab3e1690df2af6cbbbbfaa543a8db4cbc2ced6c4ae59de857e2ada3188aa"
ALPHABET = "5cdf997f9f84303140756ec6133dac602464d857e0740f98bcacbe108e313965"
SOURCE = "af1f6f8ee84ddd08d20767b9d5e1a95d5498f2681bb516edd46d7078bfecf449"


def _runtime():
    manifest = ASSETS / "assets.json"
    if engine.digest(manifest) != PIN or PROFILES[DEFAULT][1] != SOURCE:
        raise ValueError("cheeseocrV1.1 CPU 模型清单不一致")
    assets = json.loads(manifest.read_bytes())
    runtime = ASSETS / "runtime"
    components = ((ASSETS, assets["graphs"]), (ASSETS, assets["ling45"]),
                  (ASSETS, assets["ling46"]), (ASSETS.parent, assets["reader46"]),
                  (ASSETS, assets["ling49"]), (ASSETS.parent, assets["reader49"]),
                  (ASSETS.parent, assets["reader51"]), (runtime, assets["runtime"]))
    for folder, items in components:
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
    # The new encoder exposes features as well as the original logits. Do not load rec twice.
    active = {k: v for k, v in assets["graphs"].items() if k != "rec.onnx"}
    active.update((k, v) for k, v in assets["ling46"].items() if k.endswith(".onnx"))
    active.update((k, v) for k, v in assets["ling49"].items() if k.endswith(".onnx"))
    return ort, active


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
    if graph.get_providers() != ["CPUExecutionProvider"]:
        raise RuntimeError("没有使用 CPU 推理组件")
    if name == "rec.onnx":
        meta = graph.get_modelmeta().custom_metadata_map
        if meta.get("weights_sha256") != SOURCE or meta.get("dictionary") != DICT19:
            raise ValueError("静态图使用了非预期的权重或字典")
    inp, = graph.get_inputs()
    def predict(data):
        result = graph.run(None, {inp.name: np.ascontiguousarray(data, dtype=np.float32)})
        return result[0] if len(result) == 1 else result
    return predict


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
    default = min(4, cores)
    threads = min(4, cores, max(1, int(os.getenv("LINGOCR_THREADS", str(default)))))
    from ling51 import Reader51
    from ling49.pool import Sessions
    ort = Sessions(ort, _cache_buffers())
    cache = ort.shared
    det = cls = None
    if frontend:
        det = _session(ort, "det.onnx", threads, cache)
        cls = _session(ort, "cls.onnx", threads, cache)
    else:
        graphs = {k: v for k, v in graphs.items() if k not in ("det.onnx", "cls.onnx")}
    from ling46 import build_reader
    # Share the encoder and search index across ordinary lines and vertical labels.
    nets = {Path(key).stem: _session(ort, key, threads, False)
            for key in graphs if key not in ("det.onnx", "cls.onnx") and not key.startswith(("ling46/", "ling49/"))}
    cfg = dict(profile=DEFAULT, files={WEIGHT: PIN}, dictionary=ALPHABET,
               num_classes=20901, views=1, mode=DEFAULT, device="cpu", policy="examples",
               backend="onnxruntime-fp32", line_input="gray3+ink", graphs=graphs,
               threads=threads, buffer_cache=cache, dynamic_width=True,
               noise_review="R2", bracket_guard=True, review_fallbacks=0,
               memory_mode="shared" if cache else "lean")
    base = build_reader(ort, nets, cfg, ASSETS, SOURCE)
    reader = Reader51(base, ort, ASSETS)
    cfg["cpu_sessions"] = ort.count
    if ort.count != (22 if frontend else 20):
        reader.close()
        raise RuntimeError("cheeseocrV1.1 会话数量异常")
    return reader, det, cls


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
        enabled = os.getenv("LING_CROP_REVIEW") != "0" and os.getenv("LING_VISUAL_REVIEW") != "0"
        return self._page(image, enabled)

    def region(self, image):
        # An embedded image has no reliable page-wide direction or text scale.
        return self._page(image, False)

    def _page(self, image, enabled):
        self.table_recognition_pipeline.warnings.clear()
        polys, angles, crops = extract(image, self.det, self.cls, enabled)
        self.rec.count = sum(min(z.shape[:2]) > 1 for z in crops)
        texts = self.lines.recognize(crops)
        audit = None
        if enabled:
            try:
                from crop60 import review
                polys, angles, texts, audit = review(image, polys, angles, crops, texts, self.lines)
            except Exception as exc:
                self.table_recognition_pipeline.warnings.append(
                    f"裁切复核失败（{type(exc).__name__}），已保留原检测框和初读")
        boxes = [np.concatenate((p.min(axis=0), p.max(axis=0))).tolist() for p in polys]
        points = [p.tolist() for p in polys]
        ocr = dict(model_settings=dict(use_doc_preprocessor=False, use_textline_orientation=True),
                   dt_polys=points, text_type="general", textline_orientation_angles=angles,
                   text_det_params=dict(limit_side_len=DET_MAX_SIDE, limit_type="max", thresh=.2,
                                        max_side_limit=DET_MAX_SIDE, box_thresh=.45, unclip_ratio=1.4),
                   text_rec_score_thresh=0, return_word_box=False, rec_texts=texts,
                   rec_scores=[None] * len(texts), rec_polys=points, rec_boxes=boxes)
        self.lines.align(image, ocr)
        recovered = self.lines.isolated(image, ocr)
        if recovered is not None:
            boxes, texts = recovered
            x, y, r, b = boxes[0]
            quad = [[x, y], [r, y], [r, b], [x, b]]
            ocr.update(rec_boxes=boxes, rec_texts=texts, dt_polys=[quad], rec_polys=[quad],
                       rec_scores=[None], textline_orientation_angles=[0])
        texts = ocr["rec_texts"]
        data = dict(overall_ocr_res=ocr, layout_det_res={"boxes": []}, table_res_list=[], parsing_res_list=[])
        if audit and recovered is None:
            data["crop_review_v1"] = audit
        md = {"markdown_images": {}, "markdown_texts": "  \n".join(escape(s) for s in texts)}
        return SimpleNamespace(json={"res": data}, markdown=md)

    def close(self):
        self.lines.close()
        self.det = self.cls = None
