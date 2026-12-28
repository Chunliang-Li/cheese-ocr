"""Rebuild the editable cheese-ocr-V1 Paddle network, without the desktop or page pipeline."""
from pathlib import Path
import hashlib
import os
import sys

HERE = Path(__file__).resolve().parent
ENGINE = HERE / "app" / "engine"
CORE = HERE / "app" / "ppsv3-tables"
FOLDER = CORE / "models" / "cheese-ocr-V1"
WEIGHTS = FOLDER / "cheese-ocr-V1.pdparams"
EXPECTED = "af1f6f8ee84ddd08d20767b9d5e1a95d5498f2681bb516edd46d7078bfecf449"
DICTIONARY = "1aa1987a5b76e7813f0a05f6aa80d2d2187faa3f6673566f9ba90ead872afcbe"


def load_model(device="gpu:0"):
    """Return an eval-mode Paddle layer and its CTC alphabet. Use a clean interpreter."""
    if device not in ("gpu:0", "cpu"):
        raise ValueError("device 应为 gpu:0 或 cpu")
    with WEIGHTS.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != EXPECTED:
            raise ValueError("不是发行版原始权重，停止反序列化")
    os.environ.setdefault("FLAGS_use_mkldnn", "0")
    os.environ.setdefault("FLAGS_allocator_strategy", "auto_growth")
    for folder in (CORE, ENGINE, ENGINE / "ppocr.zip"):
        if str(folder) not in sys.path:
            sys.path.insert(0, str(folder))
    import paddle as pd
    import ocr_common as c
    from runtime_temporal import attach

    pd.set_device(device)
    cs = c.CharSet.from_file(FOLDER / "dict.txt", True)
    if cs.sha256 != DICTIONARY or cs.num_classes != 19650 or cs.characters[-1] != " ":
        raise ValueError("词表内容或次序错误")
    arch = c.arch_from_config(ENGINE / "rec.yml")
    model = c.build_ctc_model(arch, cs.num_classes, pool_mode="proportional")
    attach(model, cs)
    report = c.load_ctc_weights(model, WEIGHTS, allow_nrtr_extras=False)
    if not report["loaded"] or report["dtype_mismatch_count"] or report["weights_sha256"] != EXPECTED:
        raise ValueError("未完整加载原权重")
    model.eval()
    return model, cs
