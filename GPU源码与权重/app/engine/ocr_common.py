#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared, dependency-light helpers for the IPA OCR baseline/train/predict CLIs.

Paddle and PaddleOCR are imported lazily inside the model helpers so the pure
data, CTC, metric and image-preprocessing functions can be unit-tested without
a GPU or a Paddle install.
"""
from __future__ import annotations

import argparse
import base64
import copy
import dataclasses
import datetime as _dt
import hashlib
import json
import math
import os
import pickle
import random
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

# Architecture defaults copied from ocr_ipa/audit/ipa_v6_small_rec_curriculum_v16_warm.yml
# (only the CTC branch is used; the NRTR branch of the MultiHead checkpoint is dropped).
DEFAULT_ARCH: Dict[str, Any] = {
    "backbone": {"name": "PPLCNetV4", "model_size": "small"},
    "neck": {"name": "lightsvtr", "dims": 120, "depth": 2, "mlp_ratio": 2.0, "local_kernel": 7},
    "ctc_head": {"fc_decay": 0.00001},
    "model_type": "rec",
    "algorithm": "SVTR_LCNet",
    "max_text_length": 25,
    "use_space_char": True,
}

# The NRTR branch is the only part of the MultiHead baseline that is not needed
# for CTC-only inference/finetuning.  These prefixes are allowed to be dropped;
# ANY other unexpected key is a hard error.
NRTR_DROP_PREFIXES: Tuple[str, ...] = (
    "head.before_gtc.",
    "head.gtc_head.",
)


# ---------------------------------------------------------------------------
# hashing / atomic IO
# ---------------------------------------------------------------------------

def sha256_file(path: os.PathLike | str, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def ensure_parent(path: os.PathLike | str) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def atomic_write_text(path: os.PathLike | str, text: str) -> None:
    p = ensure_parent(path)
    tmp = p.with_name(p.name + ".tmp." + str(os.getpid()))
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, p)


def atomic_write_json(path: os.PathLike | str, obj: Any, indent: int = 2) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=indent, sort_keys=False) + "\n")


def atomic_write_jsonl(path: os.PathLike | str, records: Sequence[Dict[str, Any]]) -> None:
    lines = [json.dumps(r, ensure_ascii=False) for r in records]
    atomic_write_text(path, "\n".join(lines) + ("\n" if lines else ""))


def append_jsonl(path: os.PathLike | str, record: Dict[str, Any]) -> None:
    p = ensure_parent(path)
    with open(p, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def read_json(path: os.PathLike | str) -> Any:
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def read_jsonl(path: os.PathLike | str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8-sig") as fh:
        for line in fh:
            if line.strip():
                out.append(json.loads(line))
    return out


def atomic_paddle_save(obj: Any, path: os.PathLike | str) -> None:
    """paddle.save to a sibling temp path, then os.replace (never a half file)."""
    import paddle

    p = ensure_parent(path)
    # paddle.save appends .pdparams when the path has no extension; our temp
    # name keeps the final suffix so the resulting path is exactly `tmp`.
    tmp = p.with_name(p.name + ".tmp." + str(os.getpid()) + p.suffix)
    paddle.save(obj, str(tmp))
    if not tmp.exists():
        # Some paddle versions append an extension; accept only the same file.
        candidates = [tmp, Path(str(tmp) + ".pdparams")]
        found = [c for c in candidates if c.exists()]
        if not found:
            raise RuntimeError("paddle.save did not create " + str(tmp))
        tmp = found[0]
    os.replace(tmp, p)


# ---------------------------------------------------------------------------
# character dictionary and labels
# ---------------------------------------------------------------------------

class MissingCharacterError(ValueError):
    def __init__(self, missing: Sequence[str]):
        self.missing = list(dict.fromkeys(missing))
        self.codepoints = [f"U+{ord(ch):04X}" for ch in self.missing]
        super().__init__("characters missing from dictionary: " + ", ".join(self.missing))


@dataclasses.dataclass
class CharSet:
    entries: List[str]
    use_space_char: bool
    characters: List[str]
    char_to_id: Dict[str, int]
    sha256: str
    path: str

    @classmethod
    def from_file(cls, path: os.PathLike | str, use_space_char: bool = True) -> "CharSet":
        p = Path(path)
        raw = p.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError(f"dictionary {p} is not valid UTF-8: {exc}") from exc
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        entries = [ln[:-1] if ln.endswith("\r") else ln for ln in lines]
        if not entries:
            raise ValueError(f"dictionary {p} is empty")
        empties = [i + 1 for i, ch in enumerate(entries) if ch == ""]
        if empties:
            raise ValueError(f"dictionary {p} has empty entries at lines {empties[:10]}")
        seen: Dict[str, int] = {}
        for i, ch in enumerate(entries):
            if ch in seen:
                raise ValueError(f"dictionary {p} has duplicate entry {ch!r} at lines {seen[ch] + 1} and {i + 1}")
            seen[ch] = i
        if "blank" in seen:
            raise ValueError(f"dictionary {p} contains the reserved token 'blank'")
        if use_space_char and " " in seen:
            raise ValueError(
                f"dictionary {p} contains a literal space entry and --use-space-char is on; "
                "PaddleOCR appends the space class itself. Pass --no-use-space-char ONLY if "
                "the training config really had use_space_char=false."
            )
        characters = ["blank"] + entries + ([" "] if use_space_char else [])
        char_to_id = {ch: i for i, ch in enumerate(characters)}
        if len(char_to_id) != len(characters):
            raise ValueError("dictionary classes are not unique after adding blank/space")
        return cls(entries=entries, use_space_char=use_space_char, characters=characters,
                   char_to_id=char_to_id, sha256=digest, path=str(p))

    @property
    def num_classes(self) -> int:
        return len(self.characters)

    @property
    def blank_id(self) -> int:
        return 0

    def encode(self, text: str) -> List[int]:
        ids: List[int] = []
        missing: List[str] = []
        for ch in text:
            if ch not in self.char_to_id:
                missing.append(ch)
            else:
                ids.append(self.char_to_id[ch])
        if missing:
            raise MissingCharacterError(missing)
        return ids

    def decode_ids(self, ids: Iterable[int]) -> str:
        return greedy_decode(ids, self.characters)


@dataclasses.dataclass
class LabelSample:
    index: int
    relpath: str
    text: str
    id: str
    book: Optional[str]
    page: Optional[str]

    def image_path(self, root: os.PathLike | str) -> Path:
        return Path(root) / self.relpath


_PAGE_RE = re.compile(r"_p(\d+)(?:_|$)")


def parse_label_line(line: str, line_no: int, seen_ids: Optional[Dict[str, int]] = None) -> Optional[LabelSample]:
    """Parse one `relative/path.png<TAB>text` line.  Preserve text exactly."""
    raw = line.rstrip("\n")
    if raw.endswith("\r"):
        raw = raw[:-1]
    if raw == "":
        return None
    if "\t" not in raw:
        raise ValueError(f"label line {line_no}: expected TAB-separated path and text")
    relpath, text = raw.split("\t", 1)
    if not relpath:
        raise ValueError(f"label line {line_no}: empty image path")
    if text == "":
        raise ValueError(f"label line {line_no}: empty text")
    p = Path(relpath)
    stem = p.stem
    book = p.parent.name or None
    m = _PAGE_RE.search(stem)
    page = m.group(1) if m else None
    if seen_ids is not None:
        if stem in seen_ids:
            raise ValueError(f"label line {line_no}: duplicate id {stem!r} (first at line {seen_ids[stem]})")
        seen_ids[stem] = line_no
    return LabelSample(index=-1, relpath=relpath, text=text, id=stem, book=book, page=page)


def load_label_file(path: os.PathLike | str) -> List[LabelSample]:
    samples: List[LabelSample] = []
    seen: Dict[str, int] = {}
    with open(path, "r", encoding="utf-8-sig") as fh:
        for line_no, line in enumerate(fh, 1):
            sample = parse_label_line(line, line_no, seen)
            if sample is not None:
                sample.index = len(samples)
                samples.append(sample)
    if not samples:
        raise ValueError(f"label file {path} contains no usable lines")
    return samples


def load_text_map(path: os.PathLike | str) -> Dict[str, str]:
    """id -> text for a label file, used to align the raw-reference companion."""
    return {s.id: s.text for s in load_label_file(path)}

def load_aligned_text_map(path: os.PathLike | str, samples: Sequence[LabelSample]) -> Dict[str, str]:
    """Load a raw-reference label file and require the exact same ids as samples."""
    raw = load_text_map(path)
    ids = {s.id for s in samples}
    missing = sorted(ids - set(raw))
    extra = sorted(set(raw) - ids)
    if missing or extra:
        raise ValueError(
            "raw label ids do not match the evaluation labels: missing="
            + repr(missing[:20]) + f" ({len(missing)}), extra=" + repr(extra[:20])
            + f" ({len(extra)})"
        )
    return raw


def charset_coverage(samples: Sequence[LabelSample], charset: CharSet) -> Dict[str, Any]:
    """Audit whether every target string is encodable; never drops characters."""
    lengths = [len(s.text) for s in samples]
    missing_chars: Dict[str, List[str]] = {}
    missing_rows: List[Dict[str, Any]] = []
    for s in samples:
        miss: List[str] = []
        for ch in s.text:
            if ch not in charset.char_to_id and ch not in miss:
                miss.append(ch)
                missing_chars.setdefault(ch, []).append(s.id)
        if miss:
            missing_rows.append({"id": s.id, "chars": miss,
                                 "codepoints": [f"U+{ord(ch):04X}" for ch in miss]})
    ordered = sorted(lengths)
    p95 = ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))] if ordered else 0
    return {
        "n": len(samples),
        "min_chars": min(lengths) if lengths else 0,
        "max_chars": max(lengths) if lengths else 0,
        "mean_chars": (sum(lengths) / len(lengths)) if lengths else 0.0,
        "p95_chars": p95,
        "missing_chars": sorted(missing_chars),
        "missing_codepoints": [f"U+{ord(ch):04X}" for ch in sorted(missing_chars)],
        "missing_row_count": len(missing_rows),
        "missing_rows_examples": missing_rows[:20],
        "encodable": not missing_rows,
    }


def ctc_required_frames(ids: Sequence[int]) -> int:
    """Minimum CTC time steps: one per label plus one between adjacent repeats."""
    n = len(ids)
    if n == 0:
        return 0
    repeats = sum(1 for a, b in zip(ids, ids[1:]) if a == b)
    return n + repeats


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


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    return prev[-1]


def score_records(records: Sequence[Dict[str, Any]], reference_key: str = "reference", prediction_key: str = "prediction") -> Dict[str, Any]:
    n = len(records)
    edits = 0
    total_ref = 0
    exact = 0
    for rec in records:
        ref = str(rec[reference_key])
        pred = str(rec[prediction_key])
        d = levenshtein(ref, pred)
        edits += d
        total_ref += len(ref)
        exact += int(d == 0)
    return {
        "n": n,
        "micro_cer": (edits / total_ref) if total_ref else None,
        "em_rate": (exact / n) if n else None,
        "exact_matches": exact,
        "total_edits": edits,
        "total_ref_chars": total_ref,
    }


# ---------------------------------------------------------------------------
# official PaddleOCR RecResizeImg preprocessing (BGR, H=48, right zero pad)
# ---------------------------------------------------------------------------

def preprocess_image(img: np.ndarray, image_shape: Sequence[int] = (3, 48, 960)) -> Tuple[np.ndarray, float, int]:
    """BGR HWC uint8 -> normalized CHW float32, aspect-preserving, zero right pad.

    Mirrors PaddleOCR RecResizeImg.resize_norm_img: cv2.resize (linear),
    /255, -0.5, /0.5, zero padding (normalized zero == gray, NOT white),
    valid_ratio = resized_width / width.  Returns (image, valid_ratio, resized_w).
    """
    import cv2

    c, h, w_max = int(image_shape[0]), int(image_shape[1]), int(image_shape[2])
    if img is None:
        raise ValueError("image is None")
    if img.ndim != 3 or img.shape[2] != c:
        raise ValueError(f"expected HWC image with {c} channels, got {img.shape}")
    h0, w0 = img.shape[:2]
    if h0 <= 0 or w0 <= 0:
        raise ValueError(f"invalid image size {img.shape}")
    ratio = w0 / float(h0)
    resized_w = min(w_max, max(1, int(math.ceil(h * ratio))))
    resized = cv2.resize(img, (resized_w, h), interpolation=cv2.INTER_LINEAR)
    resized = resized.astype("float32")
    resized = resized.transpose((2, 0, 1)) / 255.0
    resized -= 0.5
    resized /= 0.5
    padded = np.zeros((c, h, w_max), dtype=np.float32)
    padded[:, :, 0:resized_w] = resized
    valid_ratio = min(1.0, float(resized_w) / float(w_max))
    return padded, valid_ratio, resized_w


def load_image_bgr(path: os.PathLike | str) -> np.ndarray:
    import cv2

    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(f"cv2.imread failed for image {path}")
    return img


# ---------------------------------------------------------------------------
# LR schedule (pure; used by the manual optimizer loop)
# ---------------------------------------------------------------------------

def lr_at(step: int, total_steps: int, base_lr: float, warmup_steps: int = 0,
          min_lr_ratio: float = 0.0, schedule: str = "cosine") -> float:
    """LR for optimizer update index `step` (0-based). Warmup is linear in steps."""
    if total_steps <= 0:
        raise ValueError("total_steps must be > 0")
    if schedule not in ("cosine", "const"):
        raise ValueError(f"unknown schedule {schedule!r}")
    warmup_steps = max(0, min(int(warmup_steps), total_steps - 1))
    if step < warmup_steps:
        return float(base_lr) * float(step + 1) / float(max(1, warmup_steps))
    if schedule == "const":
        return float(base_lr)
    progress = (step - warmup_steps) / float(max(1, total_steps - 1 - warmup_steps))
    progress = min(1.0, max(0.0, progress))
    cos = 0.5 * (1.0 + math.cos(math.pi * progress))
    return float(base_lr) * (min_lr_ratio + (1.0 - min_lr_ratio) * cos)


# ---------------------------------------------------------------------------
# architecture config extraction
# ---------------------------------------------------------------------------

def arch_from_config(config_path: Optional[os.PathLike | str] = None) -> Dict[str, Any]:
    """Return CTC-branch architecture settings from a PaddleOCR yml (or defaults)."""
    arch = copy.deepcopy(DEFAULT_ARCH)
    if config_path is None:
        return arch
    import yaml

    with open(config_path, "r", encoding="utf-8-sig") as fh:
        cfg = yaml.safe_load(fh)
    try:
        a = cfg["Architecture"]
        arch["model_type"] = a.get("model_type", arch["model_type"])
        arch["algorithm"] = a.get("algorithm", arch["algorithm"])
        bb = a["Backbone"]
        if bb.get("name") != "PPLCNetV4":
            raise ValueError("only PPLCNetV4 backbone is supported, got " + repr(bb.get("name")))
        arch["backbone"] = {k: v for k, v in bb.items() if k != "name"}
        arch["backbone"]["name"] = "PPLCNetV4"
        heads = a["Head"]["head_list"]
        ctc = next((h["CTCHead"] for h in heads if "CTCHead" in h), None)
        if ctc is None:
            raise ValueError("config Head.head_list has no CTCHead entry")
        neck = dict(ctc["Neck"])
        neck_name = neck.pop("name")
        arch["neck"] = {"name": neck_name, **neck}
        arch["ctc_head"] = dict(ctc.get("Head", {}))
        arch["max_text_length"] = cfg.get("Global", {}).get("max_text_length", arch["max_text_length"])
        arch["use_space_char"] = cfg.get("Global", {}).get("use_space_char", arch["use_space_char"])
    except KeyError as exc:
        raise ValueError(f"config {config_path} is missing expected key {exc}") from exc
    return arch


# ---------------------------------------------------------------------------
# model (lazy paddle imports)
# ---------------------------------------------------------------------------

def add_paddleocr_to_syspath(paddleocr_root: Optional[str]) -> Optional[str]:
    """Insert a PaddleOCR checkout at the front of sys.path (if it exists)."""
    if not paddleocr_root:
        return None
    root = Path(paddleocr_root)
    if not (root / "ppocr").is_dir():
        raise FileNotFoundError(f"PaddleOCR root {root} has no ppocr/ directory")
    s = str(root)
    if s not in sys.path:
        sys.path.insert(0, s)
    return s


def probe_time_steps(model: Any, width: int, height: int = 48) -> Dict[str, int]:
    """Return (eval_T, train_T) from a tiny backbone-only probe (no head)."""
    import paddle

    was_training = model.training
    model.eval()
    with paddle.no_grad():
        dummy = paddle.zeros([1, 3, height, width], dtype="float32")
        feat = model.backbone(dummy)
    model.train() if was_training else model.eval()
    eval_t = int(feat.shape[-1]) if len(feat.shape) == 4 else int(feat.shape[1])
    train_t = eval_t
    if getattr(model, "backbone_pool", "proportional") == "official":
        # The unpatched upstream PPLCNetV4 pools training features to T=40.
        train_t = 40
    return {"eval_T": eval_t, "train_T": train_t}


def make_backbone(arch: Dict[str, Any], pool_mode: str = "proportional") -> Any:
    import inspect

    import paddle.nn.functional as F
    from ppocr.modeling.backbones.rec_lcnetv4 import PPLCNetV4

    if pool_mode not in ("proportional", "official"):
        raise ValueError(f"unknown pool_mode {pool_mode!r}")
    cfg = copy.deepcopy(arch["backbone"])
    name = cfg.pop("name", None)
    if name != "PPLCNetV4":
        raise ValueError("only PPLCNetV4 is supported")
    cfg.pop("train_seq_len", None)
    if pool_mode == "official":
        return PPLCNetV4(**cfg)
    # Prefer an upstream PPLCNetV4 that already has the proportional-pooling fix.
    try:
        params = inspect.signature(PPLCNetV4.__init__).parameters
    except (TypeError, ValueError):
        params = {}
    if "train_seq_len" in params:
        return PPLCNetV4(train_seq_len=-1, **cfg)
    required = ["conv1", "blocks2", "blocks3", "blocks4", "blocks5", "blocks6"]
    # nn.Layer sublayers are instance attributes assigned in __init__ (e.g. self.conv1 =
    # StemBlock(...)), NOT class attributes: checking hasattr(PPLCNetV4, name) always
    # fails even on the audited upstream class.  Check the constructor's attribute names.
    init_code = getattr(getattr(PPLCNetV4, "__init__", None), "__code__", None)
    init_names = set(getattr(init_code, "co_names", ()))
    missing = [n for n in required if n not in init_names and not hasattr(PPLCNetV4, n)]
    if missing:
        raise RuntimeError(
            "PPLCNetV4 layout differs from the audited class (missing " + repr(missing) + "); "
            "pass --backbone-pool official to reproduce the legacy T=40 training pool."
        )

    class _ProportionalPPLCNetV4(PPLCNetV4):
        """Training uses width-proportional pooling (upstream PR #18420); eval is unchanged."""

        def forward(self, x):
            if self.det:
                return super().forward(x)
            x = self.conv1(x)
            x = self.blocks2(x)
            x = self.blocks3(x)
            x = self.blocks4(x)
            x = self.blocks5(x)
            x = self.blocks6(x)
            if self.training:
                width = int(x.shape[3])
                return F.adaptive_avg_pool2d(x, [1, max(1, width // 2)])
            assert x.shape[2] >= 3, f"Feature height {x.shape[2]} < pool kernel 3."
            return F.avg_pool2d(x, [3, 2])

    return _ProportionalPPLCNetV4(**cfg)


def build_ctc_model(arch: Dict[str, Any], num_classes: int, pool_mode: str = "proportional") -> Any:
    """Build the CTC-only sub-model with baseline-compatible state-dict keys."""
    import paddle.nn as nn
    from ppocr.modeling.heads.rec_ctc_head import CTCHead
    from ppocr.modeling.necks.rnn import SequenceEncoder

    backbone = make_backbone(arch, pool_mode)
    neck_cfg = copy.deepcopy(arch["neck"])
    encoder_type = neck_cfg.pop("name")
    encoder = SequenceEncoder(in_channels=backbone.out_channels, encoder_type=encoder_type, **neck_cfg)
    head = CTCHead(in_channels=encoder.out_channels, out_channels=num_classes,
                   **copy.deepcopy(arch["ctc_head"]))

    class CTCOutputHead(nn.Layer):
        def __init__(self):
            super().__init__()
            self.ctc_encoder = encoder
            self.ctc_head = head

        def forward(self, x):
            return self.ctc_head(self.ctc_encoder(x))

    class CTCOCRModel(nn.Layer):
        def __init__(self):
            super().__init__()
            self.backbone = backbone
            self.head = CTCOutputHead()
            self.backbone_pool = pool_mode

        def forward(self, x):
            return self.head(self.backbone(x))

    return CTCOCRModel()

MODEL_METADATA_KEYS: Tuple[str, ...] = ("StructuredToParameterName@@",)


class StrictStateDictError(ValueError):
    """A weight load failed; `.report` carries the full machine-readable mismatch report."""

    def __init__(self, report: Dict[str, Any]):
        self.report = report
        summary = dict(report)
        for key in ("missing", "unexpected_other", "nrtr_dropped", "shape_mismatch", "dtype_mismatch"):
            value = summary.get(key)
            if isinstance(value, list) and len(value) > 12:
                summary[key] = value[:12] + [f"... ({len(value)} total; see report file)"]
        super().__init__("strict CTC state_dict load failed: " + json.dumps(summary, ensure_ascii=False)[:4000])


def tensor_state_dict(model: Any) -> Dict[str, Any]:
    """Model tensors only (drop Paddle's StructuredToParameterName@@ metadata)."""
    return {k: v for k, v in model.state_dict().items() if k not in MODEL_METADATA_KEYS}


def _numpy_value(value: Any) -> np.ndarray:
    if isinstance(value, np.ndarray):
        return value
    if hasattr(value, "numpy"):
        return value.numpy()
    return np.asarray(value)


def _strict_load_state_dict(model: Any, raw: Dict[str, Any], source: str,
                            allow_nrtr_extras: bool = True) -> Dict[str, Any]:
    import paddle

    if not isinstance(raw, dict):
        raise ValueError(f"{source}: expected a state dict, got {type(raw).__name__}")
    raw_all = dict(raw)
    metadata_ignored = sorted(k for k in raw_all if k in MODEL_METADATA_KEYS)
    tensors = {k: v for k, v in raw_all.items() if k not in MODEL_METADATA_KEYS}
    model_state = {k: v for k, v in model.state_dict().items() if k not in MODEL_METADATA_KEYS}
    missing = sorted(set(model_state) - set(tensors))
    unexpected = sorted(set(tensors) - set(model_state))
    nrtr_dropped = [k for k in unexpected if allow_nrtr_extras and k.startswith(NRTR_DROP_PREFIXES)]
    unexpected_other = [k for k in unexpected if k not in nrtr_dropped]
    shape_mismatch: List[Dict[str, Any]] = []
    dtype_mismatch: List[Dict[str, Any]] = []
    load_state: Dict[str, Any] = {}
    for k, target in model_state.items():
        if k not in tensors:
            continue
        v = tensors[k]
        try:
            if not hasattr(v, "shape"):
                shape_mismatch.append({"key": k, "error": "not a tensor: " + type(v).__name__})
                continue
            target_np = _numpy_value(target)
            value_np = _numpy_value(v)
            if tuple(value_np.shape) != tuple(target_np.shape):
                shape_mismatch.append({"key": k, "checkpoint": list(value_np.shape), "model": list(target_np.shape)})
                continue
            if str(value_np.dtype) != str(target_np.dtype):
                dtype_mismatch.append({"key": k, "checkpoint": str(value_np.dtype), "model": str(target_np.dtype)})
            # Cast to the model dtype (baseline fp32/fp16 -> AMP dtype etc.).  CRITICAL:
            # PaddleOCR checkpoints are mixed fp16/fp32, so never np.asarray without dtype control.
            load_state[k] = paddle.to_tensor(value_np.astype(target_np.dtype, copy=False))
        except Exception as exc:  # pragma: no cover - defensive
            shape_mismatch.append({"key": k, "error": repr(exc)})
    report = {
        "source": source, "checkpoint_key_count": len(raw_all),
        "checkpoint_tensor_count": len(tensors), "model_key_count": len(model_state),
        "metadata_ignored": metadata_ignored, "missing": missing,
        "unexpected_other": unexpected_other, "nrtr_dropped": nrtr_dropped,
        "shape_mismatch": shape_mismatch, "dtype_mismatch": dtype_mismatch,
        "dtype_mismatch_count": len(dtype_mismatch), "loaded_key_count": len(load_state),
        "loaded": False,
    }
    if missing or unexpected_other or shape_mismatch:
        raise StrictStateDictError(report)
    model.set_state_dict(load_state)
    report["loaded"] = True
    return report


def load_ctc_weights(model: Any, weights_path: os.PathLike | str, allow_nrtr_extras: bool = True) -> Dict[str, Any]:
    """Strictly load a PaddleOCR (MultiHead or CTC-only) .pdparams into the CTC model.

    Paddle's `StructuredToParameterName@@` metadata is ignored.  Missing keys,
    unexpected keys outside the NRTR branch, or shape mismatches are hard errors.
    Mixed fp16/fp32 values are cast to the model parameter dtype and counted.
    """
    import paddle

    path = Path(weights_path)
    if not path.is_file():
        raise FileNotFoundError(f"weights not found: {path}")
    raw = paddle.load(str(path))
    if hasattr(raw, "state_dict"):
        raw = raw.state_dict()
    if not isinstance(raw, dict):
        raise ValueError(f"weights {path} did not load to a state dict (got {type(raw)})")
    # Unwrap common training wrappers only when unambiguous.
    if "model" in raw and isinstance(raw["model"], dict) and ("optimizer" in raw or "global_step" in raw):
        raw = raw["model"]
    report = _strict_load_state_dict(model, raw, str(path), allow_nrtr_extras)
    report["weights"] = str(path)
    report["weights_sha256"] = sha256_file(path)
    return report

# ---------------------------------------------------------------------------
# batched inference (shared by baseline/train eval/predict)
# ---------------------------------------------------------------------------

def iter_batches(items: Sequence[Any], batch_size: int) -> Iterable[Sequence[Any]]:
    for i in range(0, len(items), batch_size):
        yield items[i:i + batch_size]


def _amp_level_name(level: str) -> str:
    return {"none": "", "o1": "O1", "o2": "O2"}.get(level.lower(), level.upper())


def predict_samples(model: Any, samples: Sequence[LabelSample], charset: CharSet,
                    image_root: os.PathLike | str, width: int = 960,
                    batch_size: int = 16, amp: str = "none", amp_dtype: str = "float16",
                    progress_label: str = "predict") -> List[Dict[str, Any]]:
    """Run greedy CTC prediction on `samples`; returns prediction rows (no refs)."""
    import paddle

    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    was_training = model.training
    model.eval()
    level = _amp_level_name(amp)
    rows: List[Dict[str, Any]] = []
    n = len(samples)
    t0 = time.time()
    try:
        with paddle.no_grad():
            for start, batch in zip(range(0, n, batch_size), iter_batches(samples, batch_size)):
                imgs = []
                ratios = []
                for s in batch:
                    img = load_image_bgr(s.image_path(image_root))
                    arr, ratio, _ = preprocess_image(img, (3, 48, width))
                    imgs.append(arr)
                    ratios.append(ratio)
                x = paddle.to_tensor(np.stack(imgs).astype("float32"))
                if level:
                    with paddle.amp.auto_cast(level=level, dtype=amp_dtype):
                        logits = model(x)
                else:
                    logits = model(x)
                logits = paddle.cast(logits, "float32")
                pred_ids = paddle.argmax(logits, axis=2).numpy()
                for j, s in enumerate(batch):
                    ids = pred_ids[j].tolist()
                    rows.append({
                        "id": s.id,
                        "book": s.book,
                        "page": s.page,
                        "prediction": greedy_decode(ids, charset.characters),
                        "valid_ratio": round(float(ratios[j]), 6),
                    })
                if progress_label:
                    print(f"[{progress_label}] {min(start + len(batch), n)}/{n} images "
                          f"({time.time() - t0:.1f}s)", flush=True)
    finally:
        model.train() if was_training else model.eval()
    return rows


def merge_reference_rows(pred_rows: Sequence[Dict[str, Any]], samples: Sequence[LabelSample],
                         raw_map: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """Attach id/reference/book/page/raw_reference in manifest order."""
    by_id = {r["id"]: r for r in pred_rows}
    if len(by_id) != len(pred_rows):
        raise ValueError("duplicate prediction ids")
    out: List[Dict[str, Any]] = []
    for s in samples:
        if s.id not in by_id:
            raise ValueError(f"missing prediction for id {s.id}")
        p = by_id[s.id]
        rec = {
            "id": s.id,
            "reference": s.text,
            "prediction": p["prediction"],
            "book": s.book,
            "page": s.page,
            "raw_reference": raw_map[s.id] if raw_map is not None else s.text,
        }
        if "valid_ratio" in p:
            rec["valid_ratio"] = p["valid_ratio"]
        out.append(rec)
    return out


def raw_reference_records(records: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Records with reference replaced by the raw label, for a separate raw score."""
    out = []
    for r in records:
        rr = dict(r)
        rr["reference"] = r["raw_reference"]
        out.append(rr)
    return out


def unique_path(path: os.PathLike | str) -> Path:
    """Never overwrite prior evaluation evidence: a.jsonl -> a.r2.jsonl ..."""
    p = Path(path)
    if not p.exists():
        return p
    suffix = ""
    stem = p.name
    for ext in (".jsonl", ".json"):
        if p.name.endswith(ext):
            suffix = ext
            stem = p.name[:-len(ext)]
            break
    i = 2
    while True:
        q = p.with_name(f"{stem}.r{i}{suffix}")
        if not q.exists():
            return q
        i += 1


def default_raw_output(output: os.PathLike | str) -> Path:
    p = Path(output)
    if p.name.endswith(".jsonl"):
        return p.with_name(p.name[:-len(".jsonl")] + ".rawref.jsonl")
    return p.with_name(p.name + ".rawref.jsonl")


# ---------------------------------------------------------------------------
# RNG snapshot (Python/numpy always; Paddle via pickle when supported)
# ---------------------------------------------------------------------------

def capture_rng_state(paddle_module: Any) -> Dict[str, Any]:
    """Return a JSON-safe bundle. Paddle GeneratorState needs Paddle >= 3.x pickle fix."""
    payload: Dict[str, Any] = {
        "python": random.getstate(),
        "numpy": np.random.get_state(),
    }
    paddle_ok = False
    try:
        pstate: Dict[str, Any] = {}
        try:
            pstate["cpu"] = paddle_module.get_rng_state("cpu")
        except Exception as exc:
            pstate["cpu_error"] = repr(exc)
        try:
            pstate["device"] = paddle_module.get_rng_state()
        except Exception as exc:
            pstate["device_error"] = repr(exc)
        payload["paddle"] = pstate
        blob = pickle.dumps(payload)
        paddle_ok = "cpu" in pstate and "device" in pstate
        return {
            "encoding": "pickle+base64",
            "data": base64.b64encode(blob).decode("ascii"),
            "paddle_states_captured": paddle_ok,
        }
    except Exception as exc:
        payload.pop("paddle", None)
        return {
            "encoding": "pickle+base64",
            "data": base64.b64encode(pickle.dumps(payload)).decode("ascii"),
            "paddle_states_captured": False,
            "paddle_error": repr(exc),
        }


def restore_rng_state(paddle_module: Any, bundle: Dict[str, Any]) -> Dict[str, Any]:
    """Restore a bundle from capture_rng_state.  Returns a small report."""
    info: Dict[str, Any] = {"restored": False}
    try:
        payload = pickle.loads(base64.b64decode(bundle["data"]))
    except Exception as exc:
        info["error"] = "could not decode RNG bundle: " + repr(exc)
        return info
    try:
        random.setstate(payload["python"])
        np.random.set_state(payload["numpy"])
    except Exception as exc:
        info["python_numpy_error"] = repr(exc)
    pstate = payload.get("paddle")
    if isinstance(pstate, dict):
        for key, device in (("cpu", "cpu"), ("device", None)):
            states = pstate.get(key)
            if states is None:
                continue
            try:
                if device is None:
                    paddle_module.set_rng_state(states)
                else:
                    paddle_module.set_rng_state(states, device)
                info["paddle_" + key] = True
            except Exception as exc:
                info["paddle_" + key + "_error"] = repr(exc)
        info["restored"] = bool(info.get("paddle_cpu") and info.get("paddle_device"))
    else:
        info["paddle_error"] = "bundle has no paddle RNG states"
    return info


# ---------------------------------------------------------------------------
# small CLI utilities
# ---------------------------------------------------------------------------

def add_common_model_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--paddleocr-root", default=os.environ.get("PADDLEOCR_ROOT", "/kaggle/working/PaddleOCR"),
                        help="PaddleOCR checkout root containing ppocr/ (default: env PADDLEOCR_ROOT or /kaggle/working/PaddleOCR)")
    parser.add_argument("--config", default=None, help="optional PaddleOCR yml to read the CTC branch architecture from")
    parser.add_argument("--dict", required=True, dest="dict_path", help="character dictionary txt (utf-8)")
    parser.add_argument("--use-space-char", action=argparse.BooleanOptionalAction, default=True,
                        help="append a space class after the dict (default true, matching the audited config)")
    parser.add_argument("--width", type=int, default=960, help="input width at H=48 (default 960)")
    parser.add_argument("--device", default="gpu:0", help="paddle device (default gpu:0; use cpu if no GPU)")
    parser.add_argument("--amp", choices=["none", "o1", "o2"], default="none",
                        help="eval autocast precision; fp32 by default (O1/O2 are opt-in and need remote smoke test)")
    parser.add_argument("--amp-dtype", choices=["float16", "bfloat16"], default="float16")
    parser.add_argument("--backbone-pool", choices=["proportional", "official"], default="proportional",
                        help="training pooling: proportional T=W/8 (default, PR #18420) or official legacy T=40")


def validate_common_args(args: argparse.Namespace) -> None:
    if args.width < 64 or args.width % 8 != 0:
        raise ValueError(f"--width must be a multiple of 8 and >= 64, got {args.width}")
    if args.mode not in ("baseline", "train", "predict"):
        raise ValueError(f"unknown mode {args.mode!r}")


def parse_known_args_or_exit(parser: argparse.ArgumentParser) -> argparse.Namespace:
    return parser.parse_args()


__all__ = [
    "DEFAULT_ARCH", "MODEL_METADATA_KEYS", "NRTR_DROP_PREFIXES", "CharSet", "LabelSample",
    "MissingCharacterError", "StrictStateDictError",
    "add_common_model_args", "append_jsonl", "arch_from_config", "atomic_paddle_save",
    "atomic_write_json", "atomic_write_jsonl", "atomic_write_text", "build_ctc_model",
    "capture_rng_state", "charset_coverage", "ctc_required_frames", "default_raw_output", "ensure_parent",
    "greedy_decode", "iter_batches", "levenshtein", "load_ctc_weights", "load_image_bgr", "tensor_state_dict",
    "load_aligned_text_map", "load_label_file", "load_text_map", "lr_at", "make_backbone", "merge_reference_rows",
    "now_iso", "predict_samples", "preprocess_image", "probe_time_steps", "raw_reference_records",
    "read_json", "read_jsonl", "restore_rng_state", "score_records", "sha256_file", "sha256_text",
    "unique_path", "validate_common_args",
]
