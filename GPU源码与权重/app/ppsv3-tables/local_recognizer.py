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

DEFAULT = "cheeseocrV1.1"
DEFAULT_VIEWS = 1
VIEW_MODES = {1: "single", 7: "fusion"}
HAN19 = HERE / "models/ling19/v1/ling19/han"
DICT19 = "1aa1987a5b76e7813f0a05f6aa80d2d2187faa3f6673566f9ba90ead872afcbe"
WEIGHT = "recognizer.pdparams"
DICTIONARY = "c89ff974cfb17780ce176815e8218f825ee2cee0eacb6e8f3c4f348a96e40726"
V2 = HERE / "models/cheese-ocr-V1"
STANDALONE = (HERE / "release.json").is_file()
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
        raise ValueError("cheeseocrV1.1 使用原生单视图，本发行版仅支持 --views 1")
    import json
    folder = path.parent
    info = json.loads((folder / "model.json").read_bytes())
    checks = dict(version="cheese-ocr-V1", method="temporal", epoch=4, sha256=expected,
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
    """The CPU build uses the same static line reader for all scans."""
    return (profile == DEFAULT and views == 1
            and not (device == "gpu:0" and STANDALONE))


def _phase(notify, message):
    if notify:
        notify({"event": "phase", "text": message})
    else:
        print(message, file=sys.stderr, flush=True)


def text_runner(device, profile=DEFAULT, views=1, notify=None):
    if device not in ("cpu", "auto") or profile != DEFAULT or views != 1:
        raise ValueError("此版本仅支持 cheeseocrV1.1 单视图 CPU 识别")
    _backend()  # Preserve validation of the existing environment override.
    if notify:
        _phase(notify, "正在加载 cheeseocrV1.1 · CPU 快速文字")
    try:
        from static_backend import StaticTextRunner
        runner = StaticTextRunner()
    except Exception as exc:
        raise RuntimeError(f"cheeseocrV1.1 CPU 识别组件无法加载：{exc}") from exc
    if notify:
        pool = "共享内存池" if runner.cfg["memory_mode"] == "shared" else "低占用模式"
        _phase(notify, f"cheeseocrV1.1 · CPU · 抗污 R2 · {pool} · {runner.cfg['threads']} 线程")
    return runner


def gray_line(image):
    """Neutralize color fringes on the line only. Keep antialiasing and the BGR shape."""
    import cv2
    return cv2.cvtColor(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)


def decode(model, cs, images, mode):
    """Use the same cheeseocrV1.1 reader for legacy line requests."""
    if mode in (DEFAULT, "ling49", "ling51"):
        return model.recognize(images)
    if mode == "single":
        from recognize09 import infer
        if getattr(model, "_ling_gray_lines", False):
            images = [gray_line(image) for image in images]
        return infer(model, cs, images, mode="adaptive")
    if mode == "fusion":
        return engine.decode(model, cs, images, mode)
    raise ValueError(f"Unsupported decoder: {mode}")


def load_recognizer(device="auto", profile=DEFAULT, views=DEFAULT_VIEWS):
    if profile != DEFAULT or device not in ("cpu", "auto"):
        raise ValueError("此版本仅支持 cheeseocrV1.1 CPU 识别")
    selected_config(profile, views)
    from static_backend import cpu_models
    from types import SimpleNamespace
    model, _, _ = cpu_models()
    cs = SimpleNamespace(sha256=model.cfg["dictionary"], num_classes=model.cfg["num_classes"])
    return model, cs, model.cfg
