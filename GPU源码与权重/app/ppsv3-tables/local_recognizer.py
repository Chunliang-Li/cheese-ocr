"""Version-pinned local cheese-ocr profiles. Never change the sealed 678 engine."""
from pathlib import Path
import os
import sys

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent / "engine"
sys.path.insert(0, str(ENGINE))
os.environ.setdefault("FLAGS_use_mkldnn", "0")
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("FLAGS_allocator_strategy", "auto_growth")

import predict10 as engine
from offline import resolve_device

DEFAULT = "cheese-ocr-V1"
DEFAULT_VIEWS = 1
VIEW_MODES = {1: "single", 7: "fusion"}
HAN19 = HERE / "models/ling19/v1/ling19/han"
DICT19 = "1aa1987a5b76e7813f0a05f6aa80d2d2187faa3f6673566f9ba90ead872afcbe"
WEIGHT = "recognizer.pdparams"
DICTIONARY = "c89ff974cfb17780ce176815e8218f825ee2cee0eacb6e8f3c4f348a96e40726"
V2 = HERE / "models/cheese-ocr-V1"
STANDALONE = (HERE / "release.json").is_file()
CPU_ONLY = STANDALONE and not (HERE.parent / "ppsv3-env/Lib/site-packages/nvidia").is_dir()
PROFILES = {
    DEFAULT: (V2 / "cheese-ocr-V1.pdparams",
              "af1f6f8ee84ddd08d20767b9d5e1a95d5498f2681bb516edd46d7078bfecf449"),
    "ling19": (HAN19 / "epoch-4.pdparams",
               "c7d9ad3c4db6d3609e095c11a5a025fdd87690771e7486e8cda9e2daa174e399"),
    "ling17": (HERE / "models/ling17/epoch-4.pdparams",
               "6180db7067f45dc94f68845ec8987e93a537b16d2bacfbf01f7cd9302fa26655"),
    "original": (ENGINE / WEIGHT,
                 "f324e8ceb4a36a7bc16b84f4f18b1688ab912540d178e87d8cc90654d346aa2d"),
}


if STANDALONE:
    PROFILES = {DEFAULT: PROFILES[DEFAULT]}


def release_config(path, expected, views):
    if views != 1:
        raise ValueError("cheese-ocr-V1 使用原生单视图，本发行版仅支持 --views 1")
    import json
    folder = path.parent
    info = json.loads((folder / "model.json").read_bytes())
    checks = dict(version=DEFAULT, method="temporal", epoch=4, sha256=expected,
                  dictionary=DICT19, classes=19650, views=1, decoder="greedy")
    if any(info.get(k) != v for k, v in checks.items()):
        raise ValueError("cheese-ocr-V1 模型说明与已验证版本不符")
    dictionary = folder / "dict.txt"
    if not dictionary.exists() and not STANDALONE:
        dictionary = HAN19 / "dict19.txt"
    if engine.ROOT != ENGINE or engine.digest(dictionary) != DICT19 or engine.digest(path) != expected:
        raise ValueError("cheese-ocr-V1 模型文件或词典校验失败")
    # Pin the upstream inference code, detector and orientation files, but do not load
    # the retired recognizer, its dictionary or any training scripts.
    manifest = ENGINE / "model.json"
    if engine.digest(manifest) != "fe7d827624a6d6adf3e0d89ba611d93a1dade8015f47de054d1fb936b86580b1":
        raise ValueError("Unexpected engine manifest")
    import hashlib, zipfile
    upstream = ENGINE / "ppocr.zip"
    pinned = json.loads(manifest.read_bytes())["files"]
    files = {}
    with zipfile.ZipFile(upstream) as z:
        members = [x.filename for x in z.infolist() if not x.is_dir()]
        if sorted(members) != sorted(name for name in pinned if name.startswith("ppocr/")):
            raise ValueError("上游引擎归档内容与封存清单不符")
        for name, sha in pinned.items():
            if name in (WEIGHT, "dict.txt", "refine10.py"):
                continue
            if name.startswith("ppocr/"):
                digest = hashlib.sha256(z.read(name)).hexdigest()
            elif name.startswith("models/") or name in ("ocr_common.py", "rec.yml", "recognize09.py", "typeset09.py", "page_front.py"):
                digest = engine.digest(ENGINE / name)
            else:
                continue
            if digest != sha:
                raise ValueError(f"引擎文件校验失败：{name}")
            files[name] = sha
    if str(upstream) not in sys.path:
        sys.path.insert(0, str(upstream))
    if not {"rec.yml", "recognize09.py", "ocr_common.py"} <= files.keys():
        raise ValueError("Missing inference configuration")
    files.update({WEIGHT: expected, "dict.txt": DICT19})
    return dict(profile=DEFAULT, weight_path=path, dictionary_path=dictionary, dictionary=DICT19,
                num_classes=19650, views=views, mode="single", files=files, policy="examples")


def selected_config(profile=DEFAULT, views=DEFAULT_VIEWS):
    """Verify the original payload, then verify the separately installed model before loading."""
    if views not in VIEW_MODES:
        raise ValueError("views must be 1 or 7")
    path, expected = PROFILES[profile]
    if profile == DEFAULT:
        return release_config(path, expected, views)
    cfg = engine.config()
    if (engine.ROOT != ENGINE or cfg["files"][WEIGHT] != PROFILES["original"][1]
            or cfg["dictionary"] != DICTIONARY or cfg["mode"] != "fusion" or cfg["policy"] != "examples"):
        raise ValueError("Unexpected engine or dictionary")
    if engine.digest(path) != expected:
        raise ValueError(f"Model checksum mismatch: {path}")
    # Do not edit the engine configuration or silently fall back to another profile.
    dictionary, digest, classes = ((HAN19 / "dict19.txt", DICT19, 19650) if profile == "ling19"
                                   else (ENGINE / "dict.txt", DICTIONARY, 18660))
    if engine.digest(dictionary) != digest:
        raise ValueError(f"Dictionary checksum mismatch: {dictionary}")
    cfg.update(profile=profile, weight_path=path, dictionary_path=dictionary, dictionary=digest,
               num_classes=classes, views=views, mode=VIEW_MODES[views],
               files={**cfg["files"], WEIGHT: expected, "dict.txt": digest})
    return cfg


def _backend():
    value = os.getenv("LINGOCR_BACKEND", "auto").lower()
    if value not in {"auto", "paddle", "onnx"}:
        raise ValueError("LINGOCR_BACKEND 仅允许 auto、paddle 或 onnx")
    return value


def static_requested(device, profile=DEFAULT, views=1):
    """The default line reader is static in both fast text and full layout."""
    return (profile == DEFAULT and views == 1 and _backend() != "paddle"
            and not (device == "gpu:0" and CPU_ONLY))


def _phase(notify, message):
    if notify:
        notify({"event": "phase", "text": message})
    else:
        print(message, file=sys.stderr, flush=True)


def _paddle(device, layout, *, reader=None):
    """PaddleX owns the layout models; only the compatibility path builds a dynamic reader."""
    if not PROFILES[DEFAULT][0].is_file() and STANDALONE:
        raise ValueError("未安装此推理组件，请使用 CPU 快速文字")
    from pdf_pipeline import LingStructure, TextRunner
    if layout:
        if reader is not None:
            import paddle as pd
            pd.set_device(device)
            if pd.get_device() != device:
                raise RuntimeError("排版运行库未能使用指定设备")
        runner = LingStructure(device, DEFAULT, views=1, reader=reader)
    else:
        runner = TextRunner(device, DEFAULT, views=1)
    if runner.cfg["device"] != device:
        runner.close()
        raise RuntimeError("推理运行库未能使用指定设备")
    return runner


def _cpu_runner(layout, backend, note="", notify=None):
    if note:
        _phase(notify, note)
    if backend == "paddle":
        runner = _paddle("cpu", layout)
    else:
        if layout:
            # Keep the original weight, detector and orientation checks from load_recognizer.
            selected_config(DEFAULT, 1)
        try:
            from static_backend import StaticTextRunner, cpu_models
            if layout:
                reader, _, _ = cpu_models()
            else:
                runner = StaticTextRunner()
        except Exception as exc:
            if backend == "onnx" or not PROFILES[DEFAULT][0].is_file():
                raise RuntimeError(f"静态推理组件无法加载：{exc}") from exc
            warning = f"静态 CPU 组件不可用，改用原 CPU 引擎：{exc}"
            _phase(notify, warning)
            note = " ".join(filter(None, (note, warning)))
            runner = _paddle("cpu", layout)
            runner.table_recognition_pipeline.warnings.append(warning)
        else:
            # Layout/load errors are not recognition errors; do not silently discard tables.
            if layout:
                runner = _paddle("cpu", True, reader=reader)
    if note:
        runner.cfg["device_note"] = note
    return runner


def _fallback_note(reason):
    return f"{reason}。自动模式已改用 CPU。"


class _GPUOwner:
    """Only retry the failing inference input, before any page is handed to the writer."""
    def __init__(self, runner, automatic, layout, backend):
        self.active = runner
        self.automatic = automatic
        self.layout = layout
        self.backend = backend
        self.device_failed = False

    def __getattr__(self, key):
        return getattr(self.active, key)

    def close(self):
        if self.active is not None:
            self.active.close()

    def page(self, image):
        if self.active.cfg["device"] == "cpu":
            return self.active.page(image)
        from device_info import GPUError, gpu_reason
        try:
            return self.active.page(image)
        except Exception as exc:
            # Do not mask malformed inputs or unrelated layout / application failures.
            if not isinstance(exc, GPUError) and not any(word in str(exc).lower() for word in (
                    "cuda", "cublas", "cudnn", "gpu", "invalid device function", "no kernel image")):
                raise
            self.device_failed = True
            reason = gpu_reason(exc)
            if not self.automatic:
                raise RuntimeError(f"{reason}。请选择 CPU 或自动模式后重试。") from exc
        # Release predictor handles before starting CPU inference, outside the except block.
        self.close()
        self.active = None
        self.active = _cpu_runner(self.layout, self.backend, _fallback_note(reason))
        self.device_failed = False
        return self.active.page(image)


def _runner(device, layout, notify):
    if device not in ("auto", "cpu", "gpu:0"):
        raise ValueError("未知的识别设备")
    backend = _backend()
    if device == "cpu" or (device == "auto" and (CPU_ONLY or backend == "onnx")):
        return _cpu_runner(layout, backend, notify=notify)
    if CPU_ONLY:
        raise ValueError("此安装未包含显卡运行库，请选择 CPU")
    if backend == "onnx":
        raise ValueError("当前 ONNX 运行库仅支持 CPU，请选择 CPU 或取消强制 ONNX 设置")
    from device_info import GPUError, gpu_reason, probe
    status = probe()
    reason = status["reason"]
    if status["available"]:
        try:
            if backend == "paddle":
                runner = _paddle("gpu:0", layout)
            elif layout:
                from gpu_backend import gpu_models
                reader, _, _ = gpu_models()
                runner = _paddle("gpu:0", True, reader=reader)
            else:
                from gpu_backend import GPUTextRunner
                runner = GPUTextRunner()
        except Exception as exc:
            reason = gpu_reason(exc)
        else:
            return _GPUOwner(runner, device == "auto", layout, backend)
    if device == "gpu:0":
        raise GPUError(f"{reason}。请选择 CPU 或自动模式后重试。")
    return _cpu_runner(layout, backend, _fallback_note(reason), notify)


def text_runner(device, profile=DEFAULT, views=1, notify=None):
    if profile != DEFAULT or views != 1:
        from pdf_pipeline import TextRunner
        return TextRunner(device, profile, views=views)
    return _runner(device, False, notify)


def layout_runner(device, profile=DEFAULT, views=1, notify=None):
    if profile != DEFAULT or views != 1:
        from pdf_pipeline import LingStructure
        return LingStructure(device, profile, views=views)
    return _runner(device, True, notify)


def gray_line(image):
    """Neutralize color fringes on the line only. Keep antialiasing and the BGR shape."""
    import cv2
    return cv2.cvtColor(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)


def decode(model, cs, images, mode):
    """Use neutral channels for cheese-ocr-V1 only; preserve legacy profile inputs."""
    if mode == "single":
        from recognize09 import infer
        if getattr(model, "_ling_gray_lines", False):
            images = [gray_line(image) for image in images]
        return infer(model, cs, images, mode="adaptive")
    if mode == "fusion":
        return engine.decode(model, cs, images, mode)
    raise ValueError(f"Unsupported decoder: {mode}")


def load_recognizer(device="auto", profile=DEFAULT, views=DEFAULT_VIEWS):
    cfg = selected_config(profile, views)
    import paddle as pd
    import ocr_common as c
    pd.set_device(resolve_device(device))
    cs = c.CharSet.from_file(cfg["dictionary_path"], True)
    if cs.sha256 != cfg["dictionary"] or cs.num_classes != cfg["num_classes"] or cs.characters[-1] != " ":
        raise ValueError("Unexpected alphabet")
    if profile == "ling19":
        old = c.CharSet.from_file(ENGINE / "dict.txt", True)
        if (old.sha256 != DICTIONARY or cs.entries[:len(old.entries)] != old.entries
                or len(cs.entries) - len(old.entries) != 990):
            raise ValueError("Ling19 dictionary is not the expected extension of Ling17")
    model = c.build_ctc_model(c.arch_from_config(ENGINE / "rec.yml"), cs.num_classes,
                              pool_mode="proportional")
    if profile == DEFAULT:
        from runtime_temporal import attach
        attach(model, cs)
    loaded = c.load_ctc_weights(model, cfg["weight_path"], allow_nrtr_extras=False)
    if not loaded["loaded"] or loaded["dtype_mismatch_count"] or loaded["weights_sha256"] != cfg["files"][WEIGHT]:
        raise ValueError("模型未完整加载，已停止以防误用旧版")
    model.eval()
    if profile == DEFAULT:
        model._ling_gray_lines = True
        cfg["line_input"] = "gray3"
        cfg["backend"] = "paddle"
    cfg["device"] = pd.get_device()
    return model, cs, cfg
