"""One-line demo and model verification for cheeseocrV1.1 (CPython 3.11+)."""
from pathlib import Path
import argparse
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parent
PINS = {"inference":"f87bb958224a0da0b793f20d3c989055fee4bd44956306ae08cab93a8641f15b","training":"c3e456eea8f781a564eb1bd844f26fe766c3799058e5cc88cd3c817cbada870b"}


def digest(f):
    with f.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(name, runtime=None, gpu=False):
    folder = ROOT / name
    table = folder / "SHA256SUMS"
    if digest(table) != PINS[name]:
        raise ValueError(f"{name} 核验清单不匹配。")
    records = table.read_text(encoding="utf-8").splitlines()
    for row in records:
        sha, key = row.split("  ", 1)
        original = folder / key
        if not original.resolve(strict=True).is_relative_to(folder) or digest(original) != sha:
            raise ValueError(f"权重包内容不匹配：{key}")
        if runtime is None or not key.startswith(("app/", "overlay/", "gpu-runtime/")):
            continue
        if not gpu and key.startswith("gpu-runtime/"):
            continue
        target = runtime / key
        if not target.resolve(strict=True).is_relative_to(runtime) or digest(target) != sha:
            raise ValueError(f"安装目录与本包不符：{key}")
    return len(records)


def main():
    parser = argparse.ArgumentParser(description="cheeseocrV1.1 离线校验与单行识别")
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--device", choices=("cpu", "gpu:0"), default="cpu")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("image", type=Path, nargs="?")
    args = parser.parse_args()
    if args.check:
        print({name: verify(name) for name in PINS})
        return
    if args.runtime is None or args.image is None or not args.image.is_file():
        parser.error("请选择 --check，或提供 --runtime 和行图。")
    runtime = args.runtime.resolve(strict=True)
    if Path(sys.executable).resolve() != runtime / "app/ppsv3-env/python.exe":
        parser.error("请使用对应完整包的内置解释器。")
    gpu = args.device == "gpu:0"
    verify("inference", runtime, gpu)
    sys.path.insert(0, str(runtime / "overlay"))
    import worker67, symbol67
    import cv2, numpy as np
    im = cv2.imdecode(np.fromfile(args.image, dtype=np.uint8), cv2.IMREAD_COLOR)
    if im is None or min(im.shape[:2]) < 2:
        parser.error("无法读出行图。")
    try:
        worker = __import__("worker69") if gpu else worker67.studio
        runner = worker.get_engine(args.device, "text", lambda event: None)
        raw, = runner.lines.recognize([im])
        cfg = runner.cfg
        if cfg["profile"] != "cheeseocrV1.1" or cfg["device"] != args.device or cfg.get("device_note") or cfg["review_fallbacks"]:
            raise RuntimeError("运行路径不符合预期，请检查运行环境和设备。")
        h, w = im.shape[:2]
        warnings = []
        fields = {"rec_boxes": [[0, 0, w, h]], "rec_texts": [raw]}
        texts, _ = symbol67.apply(im, fields, None, {}, warnings)
        print(json.dumps({"model": cfg["profile"], "device": cfg["device"], "raw": raw,
                          "text": texts[0], "warnings": warnings}, ensure_ascii=False))
    finally:
        worker67.studio.unload()


if __name__ == "__main__":
    main()
