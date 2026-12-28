# -*- coding: utf-8 -*-
"""Offline PP-StructureV3 layout + table components for cheese-ocr 678.

Only the components needed by the table path are constructed:

* PP-StructureV3 LayoutDetection predictor (PP-DocLayout-L);
* PP-StructureV3 TableRecognitionPipelineV2 (table classification, SLANeXt
  structure and RT-DETR cells) with its own OCR disabled.

The full PPStructureV3 wrapper is deliberately NOT constructed: it always
builds GeneralOCR (PP-OCRv6 det + official rec) and would need an official
recognition model even though this path never asks it for page text. All page
text is recognized by the frozen cheese-ocr IPA recognizer with fusion.

Device "auto" uses a GPU when Paddle can see one and otherwise uses the CPU.
On CPU the plain paddle run_mode is forced: PaddleX otherwise defaults to
mkldnn, which fails on RT-DETR in the migrated Paddle 3.4 CPU build with
"ConvertPirAttribute2RuntimeAttribute not support ...". That is a backend
compatibility workaround, not a requirement for a GPU.
"""
from __future__ import annotations

import copy
import os
from pathlib import Path

# Avoid PaddleX's online model-source connectivity check; all models are local.
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

ROOT = Path(__file__).resolve().parent.parent
TABLES_MODELS = ROOT / "tables-experimental" / "models"

MODEL_DIRS = {
    "layout": ROOT / "ppsv3-tables" / "models" / "PP-DocLayout-L",
    "table_cls": TABLES_MODELS / "PP-LCNet_x1_0_table_cls",
    "wired_structure": TABLES_MODELS / "SLANeXt_wired",
    "wireless_structure": TABLES_MODELS / "SLANeXt_wireless",
    "wired_cells": TABLES_MODELS / "RT-DETR-L_wired_table_cell_det",
    "wireless_cells": TABLES_MODELS / "RT-DETR-L_wireless_table_cell_det",
}

MODEL_NAMES = {
    "layout": "PP-DocLayout-L",
    "table_cls": "PP-LCNet_x1_0_table_cls",
    "wired_structure": "SLANeXt_wired",
    "wireless_structure": "SLANeXt_wireless",
    "wired_cells": "RT-DETR-L_wired_table_cell_det",
    "wireless_cells": "RT-DETR-L_wireless_table_cell_det",
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _paddlex_pipeline_yaml():
    import paddlex
    return Path(paddlex.__file__).resolve().parent / "configs" / "pipelines" / "PP-StructureV3.yaml"


def _set_model(cfg, model_name, model_dir):
    cfg["model_name"] = model_name
    cfg["model_dir"] = str(model_dir)


def check_local_models(model_dirs=None):
    dirs = dict(MODEL_DIRS if model_dirs is None else model_dirs)
    missing = [f"{k}: {v}" for k, v in dirs.items() if not Path(v).is_dir()]
    require(not missing, "Missing local model directories: " + "; ".join(missing))
    for key, folder in dirs.items():
        folder = Path(folder)
        require((folder / "inference.json").is_file()
                and (folder / "inference.pdiparams").is_file()
                and (folder / "inference.yml").is_file(),
                f"Model directory is incomplete: {key}: {folder}")
    return dirs


# Dependencies that the stock paddlex[ocr] extra asks for but this layout+table
# configuration never imports. If anything else is missing the gate refuses to
# construct the pipeline.
_MISSING_OPTIONAL = frozenset({
    "beautifulsoup4", "einops", "ftfy", "Jinja2", "latex2mathml", "lxml",
    "openpyxl", "premailer", "python-docx", "regex", "scikit-learn",
    "sentencepiece", "tiktoken", "tokenizers", "scipy",  # Only the unused VL branch needs SciPy.
})


def install_dependency_gate():
    """Allow the table sub-pipeline when only unused extras are absent.

    PaddleX gates TableRecognitionPipelineV2 on the whole 'ocr' extra (15
    packages missing in the migrated environment). The layout predictor is not
    gated. This process only runs the table sub-pipeline with OCR/layout/doc-
    preprocessing disabled and never calls export or formula/chart helpers.
    The gate is installed on the imported module for this process only and is
    idempotent; if any other dependency is missing it refuses.
    """
    from paddlex.utils import deps

    if getattr(deps, "_lingocr_ocr_gate", False):
        return
    original = deps.require_extra

    def require_extra(extra, *, obj_name=None, alt=None):
        if extra == "ocr":
            missing = {name for name in deps.EXTRAS["ocr"] if not deps.is_dep_available(name)}
            unexpected = sorted(missing - _MISSING_OPTIONAL)
            require(not unexpected, "Unsupported missing dependencies: " + ", ".join(unexpected))
            return
        return original(extra, obj_name=obj_name, alt=alt)

    deps.require_extra = require_extra
    deps._lingocr_ocr_gate = True


def resolve_device(device="auto"):
    """Return an explicit Paddle device. 'auto' prefers a visible GPU."""
    if device not in (None, "", "auto"):
        return device
    try:
        import paddle
        if paddle.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0:
            return "gpu:0"
    except Exception:
        pass
    return "cpu"


def _is_cpu(device):
    return str(device).split(":")[0].lower() == "cpu"


def _engine_config(device):
    # On CPU, avoid PaddleX's mkldnn default which fails on RT-DETR in this
    # Paddle 3.4 build; run_mode="paddle" is the plain CPU backend (validated).
    if _is_cpu(device):
        return {"paddle_static": {"run_mode": "paddle"}}
    return None


def build_layout_config(model_dirs=None, layout_threshold=None):
    """PP-StructureV3 LayoutDetection module config, local PP-DocLayout-L."""
    import yaml

    dirs = check_local_models(model_dirs)
    cfg = yaml.safe_load(_paddlex_pipeline_yaml().read_text(encoding="utf-8"))
    layout = copy.deepcopy(cfg["SubModules"]["LayoutDetection"])
    _set_model(layout, MODEL_NAMES["layout"], dirs["layout"])
    # PP-DocLayout-L emits 23 classes; the stock PP-DocLayout_plus-L threshold
    # dict has only 20 keys. A scalar is valid for all classes.
    layout["threshold"] = 0.5 if layout_threshold is None else float(layout_threshold)
    layout["layout_merge_bboxes_mode"] = "union"
    return layout


def build_table_config(model_dirs=None):
    """PP-StructureV3 TableRecognition sub-pipeline, table-only, OCR disabled."""
    import yaml

    dirs = check_local_models(model_dirs)
    cfg = yaml.safe_load(_paddlex_pipeline_yaml().read_text(encoding="utf-8"))
    table = copy.deepcopy(cfg["SubPipelines"]["TableRecognition"])
    require(table.get("pipeline_name") == "table_recognition_v2", "ppsv3-table-config-name")
    table["use_layout_detection"] = False
    table["use_doc_preprocessor"] = False
    table["use_ocr_model"] = False
    sub = table["SubModules"]
    _set_model(sub["TableClassification"], MODEL_NAMES["table_cls"], dirs["table_cls"])
    _set_model(sub["WiredTableStructureRecognition"], MODEL_NAMES["wired_structure"], dirs["wired_structure"])
    _set_model(sub["WirelessTableStructureRecognition"], MODEL_NAMES["wireless_structure"], dirs["wireless_structure"])
    _set_model(sub["WiredTableCellsDetection"], MODEL_NAMES["wired_cells"], dirs["wired_cells"])
    _set_model(sub["WirelessTableCellsDetection"], MODEL_NAMES["wireless_cells"], dirs["wireless_cells"])
    # TableOrientationClassify (PP-LCNet_x1_0_doc_ori) is not present and is
    # created lazily only when predict(use_table_orientation_classify=True).
    return table


def load_layout_predictor(model_dirs=None, device="auto", layout_threshold=None):
    """Build only PP-StructureV3's LayoutDetection predictor."""
    from paddlex.inference.models import create_predictor

    device = resolve_device(device)
    layout = build_layout_config(model_dirs, layout_threshold)
    kwargs = {k: layout[k] for k in ("threshold", "layout_nms", "layout_unclip_ratio",
                                    "layout_merge_bboxes_mode") if layout.get(k) is not None}
    return create_predictor(model_name=layout["model_name"], model_dir=str(layout["model_dir"]),
                            device=device, engine_config=_engine_config(device), **kwargs)


def load_table_pipeline(model_dirs=None, device="auto"):
    """Build only PP-StructureV3's TableRecognition sub-pipeline.

    With use_ocr_model=False its general_ocr_pipeline stays None: no OCR model
    is constructed or needed here.
    """
    install_dependency_gate()
    from paddlex.inference.pipelines import create_pipeline

    device = resolve_device(device)
    cfg = build_table_config(model_dirs)
    return create_pipeline(config=cfg, device=device, engine_config=_engine_config(device))


def load_components(model_dirs=None, device="auto", layout_threshold=None):
    """Return (layout_predictor, table_pipeline, resolved_device)."""
    device = resolve_device(device)
    layout = load_layout_predictor(model_dirs, device=device, layout_threshold=layout_threshold)
    table = load_table_pipeline(model_dirs, device=device)
    return layout, table, device


if __name__ == "__main__":
    dirs = check_local_models()
    print("local model dirs OK:")
    for key, folder in dirs.items():
        print("  %-22s %s" % (key, folder))
    print("resolved device:", resolve_device("auto"))
    layout, table, device = load_components()
    print("PP-StructureV3 layout + table components ready on", device)
