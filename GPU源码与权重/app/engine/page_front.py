"""Front end for a scanned, horizontally typeset page (CPU-only Paddle inference).

Public API
----------
    from page_front import PageFront
    front = PageFront(model_dir)
    result = front.process(page_bgr)

``page_bgr`` is an unmodified H x W x 3, uint8, BGR OpenCV/numpy array.  The
result is::

    {"rotation": 0 | 90 | 180 | 270,   # clockwise rotation applied to input
     "lines": [{"image": Hc x Wc x 3 uint8 BGR, "box": [x1,y1,x2,y2]}, ...],
     "meta": {...json-serializable diagnostics...}}

One output line is one *physical* text row: every detected fragment on that
row, including widely separated example and translation fragments and table
cells, is joined into one full-width crop.  Whitespace between fragments is
the original page pixels, not synthesized padding.  ``box`` is x1/y1 inclusive,
x2/y2 exclusive, in the fully corrected page frame described below.

The page is first rotated by a multiple of 90 degrees clockwise (chosen from
prompt-independent detector geometry plus the original line orientation
classifier's votes).  A conservative small-angle deskew can then be applied
(enabled by default, disable with PAGEFRONT_DESKEW=0).  All boxes and line
    images are in that corrected frame.  Crops are plain slices of the corrected
    page (with a tiny original-pixel safety margin), and are never resized,
    synthetically padded, sharpened, or filled.

Model: the original PaddleOCR-format PP-OCRv6_small_det and the 0/180 degree
PP-LCNet_x1_0_textline_ori classifier copied from the project.  No recognizer
is imported or called.  Only numpy, OpenCV and paddle are runtime dependencies.

This module is deliberately conservative: it assumes horizontal lines of
printed text.  Rotated small inserts, vertical typesetting, large perspective
distortion and severely degraded scans are outside its validated scope.
"""

from __future__ import annotations

import hashlib
import math
import os
import threading
from pathlib import Path
from typing import Any, Iterable

import cv2
import numpy as np

__version__ = "1.0.0"
__all__ = ["PageFront", "ModelIntegrityError"]


class ModelIntegrityError(RuntimeError):
    """A model file is missing, unreadable, or does not match the pinned hash."""


# SHA-256 of the exact files copied from
# ocr_ipa/kaggle_mixed_gpu/cpu_runtime_05/models/{det,cls}.  These are the
# static inference graphs, not the training checkpoints.  Sizes are also
# checked against the shipped manifest by prep_front.py.
_MODEL_SHA256 = {
    "det/inference.json":
        "89240f689a4a77aad75ef55a8df0a15c8e1d4980a327d17e58f24bbadde5aeab",
    "det/inference.pdiparams":
        "5043d4ccc8d63402ccea8feefcee4db57077431a873e78d2191836a178a492da",
    "det/inference.yml":
        "193f435274bf9f0b5f71a929bbfbcf148282df7e633b34e7c373e8f44741b516",
    "cls/inference.json":
        "b81929eeaff8e52db0fafb49c9fbfc5bc0572f81641fe0179cc52096323fb4d4",
    "cls/inference.pdiparams":
        "0de2bcf996cf553e2b848dd7b1769dafffc6917b1ccdf55c1d8efe7909fbf743",
    "cls/inference.yml":
        "8d5120d0e1a30a9df7ed46aa9119da3796ed066777089d1c1d705f132d5e90f9",
}

_DET_MEAN = np.asarray([0.485, 0.456, 0.406], dtype=np.float32)
_DET_STD = np.asarray([0.229, 0.224, 0.225], dtype=np.float32)

# Parameters of the original project's Paddle page detector / line classifier.
_DET_THRESH = 0.20
_BOX_THRESH = 0.45
_UNCLIP_RATIO = 1.40
_MAX_CONTOUR_CANDIDATES = 3000
_CLS_SIZE = (160, 80)             # OpenCV size: width, height
_CLS_MAX_IMAGES = 40              # evaluated per page-orientation candidate


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            part = f.read(1024 * 1024)
            if not part:
                break
            h.update(part)
    return h.hexdigest()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", "disable", "disabled"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


def _model_dir_from_argument(model_dir: str | os.PathLike[str]) -> Path:
    """Accept either ``.../front`` or ``.../front/models``."""
    given = Path(model_dir).expanduser()
    candidates = [given, given / "models"]
    for cand in candidates:
        if (cand / "det" / "inference.json").is_file() and (
            cand / "cls" / "inference.json"
        ).is_file():
            return cand
    raise FileNotFoundError(
        "model_dir must contain det/ and cls/ (either the front directory or "
        f"its models directory was expected): {given}"
    )


def _check_model_files(models: Path) -> dict[str, str]:
    actual: dict[str, str] = {}
    for relative, expected in _MODEL_SHA256.items():
        path = models / relative
        if not path.is_file():
            raise ModelIntegrityError(f"missing model file: {path}")
        got = _sha256(path)
        if got != expected:
            raise ModelIntegrityError(
                f"SHA-256 mismatch for {path}: got {got}, expected {expected}"
            )
        actual[relative] = got
    return actual


class _PaddlePredictor:
    """One native Paddle predictor; CPU is forced, including in GPU wheels."""

    def __init__(self, json_path: Path, params_path: Path, threads: int) -> None:
        # Import lazily so prep/static tests can inspect this module without a
        # Paddle installation.  Actual processing always requires Paddle.
        try:
            import paddle.inference as pi
        except Exception as exc:  # pragma: no cover - environment specific
            raise RuntimeError(
                "page_front needs Paddle (paddlepaddle-gpu==3.3.1 on the "
                "intended Kaggle image, or paddlepaddle). Import failed: "
                + repr(exc)
            ) from exc

        cfg = pi.Config(str(json_path), str(params_path))
        cfg.disable_glog_info()
        cfg.disable_gpu()
        cfg.disable_mkldnn()
        cfg.set_cpu_math_library_num_threads(int(threads))
        # Do not add switch_ir_optim(False)+enable_memory_optim(): that
        # combination raises in PIR memory_optimize_pass with these graphs.
        self._predictor = pi.create_predictor(cfg)
        self._input_name = self._predictor.get_input_names()[0]
        self._output_name = self._predictor.get_output_names()[0]

    def __call__(self, array: np.ndarray) -> np.ndarray:
        arr = np.ascontiguousarray(array, dtype=np.float32)
        inp = self._predictor.get_input_handle(self._input_name)
        out = self._predictor.get_output_handle(self._output_name)
        inp.reshape(arr.shape)
        inp.copy_from_cpu(arr)
        self._predictor.run()
        return np.asarray(out.copy_to_cpu())


def _rot90_clockwise(image: np.ndarray, degrees: int) -> np.ndarray:
    q = (int(degrees) // 90) % 4
    if q == 0:
        # A read-only/invalid callers view is fine: process never writes image.
        return image
    # np.rot90 positive k is counter-clockwise, so negate for clockwise.
    return np.ascontiguousarray(np.rot90(image, k=-q))


def _bbox_from_points(points: np.ndarray, width: int, height: int) -> tuple[int, int, int, int] | None:
    pts = np.asarray(points, dtype=np.float32)
    if pts.ndim != 2 or pts.shape[1] != 2 or not np.all(np.isfinite(pts)):
        return None
    pts = np.clip(pts, [0.0, 0.0], [float(width - 1), float(height - 1)])
    # np.clip may promote float32 to float64 under NumPy 2; cv2.boundingRect
    # accepts only CV_32F/CV_32S point arrays.
    pts = np.ascontiguousarray(pts, dtype=np.float32)
    bx, by, bw, bh = cv2.boundingRect(pts)
    x1, y1 = max(0, int(bx)), max(0, int(by))
    x2, y2 = min(width, int(bx + bw)), min(height, int(by + bh))
    if x2 - x1 < 1 or y2 - y1 < 1:
        return None
    return x1, y1, x2, y2


def _long_edge_angle(rect_points: np.ndarray) -> float:
    """Angle (image-coordinate degrees) of a minAreaRect's long edge, in (-90,90]."""
    pts = np.asarray(rect_points, dtype=np.float32).reshape(4, 2)
    edges = np.roll(pts, -1, axis=0) - pts
    lengths = np.linalg.norm(edges, axis=1)
    v = edges[int(np.argmax(lengths))]
    if v[0] < 0:  # make it point to the right
        v = -v
    return float(math.degrees(math.atan2(float(v[1]), float(v[0]))))


def _weighted_median(values: np.ndarray, weights: np.ndarray) -> float:
    order = np.argsort(values)
    v = values[order]
    w = weights[order]
    c = np.cumsum(w)
    return float(v[int(np.searchsorted(c, c[-1] * 0.5, side="left"))])


class PageFront:
    """Detect physical text rows and return original-pixel, upright line images.

    Parameters other than ``model_dir`` are optional.  Their environment
    equivalents are useful when the class is launched from a worker script.
    """

    def __init__(
        self,
        model_dir: str | os.PathLike[str],
        *,
        threads: int | None = None,
        deskew: bool | None = None,
        max_side: int | None = None,
        orient_side: int | None = None,
    ) -> None:
        self.models_dir = _model_dir_from_argument(model_dir)
        self._hashes = _check_model_files(self.models_dir)

        self.threads = int(
            threads if threads is not None else _env_int(
                "PAGEFRONT_THREADS", min(4, os.cpu_count() or 1)
            )
        )
        if self.threads < 1 or self.threads > 64:
            raise ValueError("threads must be in [1, 64]")

        self.max_side = int(
            max_side if max_side is not None else _env_int("PAGEFRONT_MAX_SIDE", 1856)
        )
        self.orient_side = int(
            orient_side if orient_side is not None else _env_int("PAGEFRONT_ORIENT_SIDE", 1024)
        )
        if not 384 <= self.max_side <= 4096:
            raise ValueError("max_side must be in [384, 4096]")
        if not 256 <= self.orient_side <= 2048:
            raise ValueError("orient_side must be in [256, 2048]")
        self.deskew = _env_bool("PAGEFRONT_DESKEW", True) if deskew is None else bool(deskew)

        # Construct both predictors once.  They are CPU-only and independent
        # of any recognizer weights (and of the training process on Kaggle).
        self._det = _PaddlePredictor(
            self.models_dir / "det" / "inference.json",
            self.models_dir / "det" / "inference.pdiparams",
            self.threads,
        )
        self._cls = _PaddlePredictor(
            self.models_dir / "cls" / "inference.json",
            self.models_dir / "cls" / "inference.pdiparams",
            self.threads,
        )
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ detector
    def _detect(self, image: np.ndarray, side: int) -> list[dict[str, Any]]:
        """Run DBNet once and return expanded axis-aligned fragment boxes.

        Each fragment also carries ``theta`` from its *unexpanded* oriented
        rectangle.  theta is used only for the global deskew estimate.
        """
        h, w = image.shape[:2]
        scale = float(side) / float(max(h, w))
        rw = max(32, int(round(w * scale / 32.0)) * 32)
        rh = max(32, int(round(h * scale / 32.0)) * 32)
        small = cv2.resize(image, (rw, rh), interpolation=cv2.INTER_LINEAR)
        tensor = ((small.astype(np.float32) / 255.0 - _DET_MEAN) / _DET_STD)
        tensor = np.ascontiguousarray(tensor.transpose(2, 0, 1)[None], dtype=np.float32)
        raw = self._det(tensor)
        prob = np.asarray(raw, dtype=np.float32).reshape(rh, rw)

        mask = (prob > _DET_THRESH).astype(np.uint8)
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        out: list[dict[str, Any]] = []
        scale_back = np.asarray([float(w) / rw, float(h) / rh], dtype=np.float32)
        for contour in contours[:_MAX_CONTOUR_CANDIDATES]:
            (cx, cy), (a0, b0), angle = cv2.minAreaRect(contour)
            if min(a0, b0) < 3.0:
                continue
            rect = cv2.boxPoints(((cx, cy), (a0, b0), angle))
            bx, by, bw, bh = cv2.boundingRect(rect)
            xa, ya = max(0, int(bx)), max(0, int(by))
            xb, yb = min(rw, int(bx + bw)), min(rh, int(by + bh))
            if xb <= xa or yb <= ya:
                continue
            roi = prob[ya:yb, xa:xb]
            local = np.zeros(roi.shape, dtype=np.uint8)
            poly = (np.asarray(rect, dtype=np.float32) - np.asarray([xa, ya], dtype=np.float32)).astype(np.int32)
            cv2.fillPoly(local, [poly], 1)
            denom = float(local.sum())
            if denom <= 0.0:
                continue
            score = float(np.sum(roi * local) / denom)
            if not np.isfinite(score) or score < _BOX_THRESH:
                continue

            margin = _UNCLIP_RATIO * a0 * b0 / (2.0 * (a0 + b0))
            ext = cv2.boxPoints(((cx, cy), (a0 + 2.0 * margin, b0 + 2.0 * margin), angle))
            ext = np.asarray(ext, dtype=np.float32) * scale_back
            box = _bbox_from_points(ext, w, h)
            if box is None:
                continue
            x1, y1, x2, y2 = box
            bw_orig, bh_orig = x2 - x1, y2 - y1
            if bw_orig < 3 or bh_orig < 3:
                continue

            theta = _long_edge_angle(np.asarray(rect, dtype=np.float32) * scale_back)
            out.append(
                {
                    "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                    "w": bw_orig, "h": bh_orig,
                    "score": score,
                    "theta": theta,
                    "points": ext.copy(),
                }
            )
        return out

    # --------------------------------------------------------- orientation vote
    def _classify_crops(
        self, image: np.ndarray, boxes: list[dict[str, Any]]
    ) -> tuple[np.ndarray, np.ndarray] | None:
        """Return P(0 degree), P(180 degree) for up to 40 boxes or None."""
        if not boxes:
            return None
        h, w = image.shape[:2]
        chosen = boxes[:_CLS_MAX_IMAGES]
        batch = np.empty((len(chosen), 3, _CLS_SIZE[1], _CLS_SIZE[0]), dtype=np.float32)
        for i, b in enumerate(chosen):
            x1 = max(0, min(w - 1, int(b["x1"])))
            y1 = max(0, min(h - 1, int(b["y1"])))
            x2 = max(x1 + 1, min(w, int(b["x2"])))
            y2 = max(y1 + 1, min(h, int(b["y2"])))
            crop = cv2.resize(image[y1:y2, x1:x2], _CLS_SIZE, interpolation=cv2.INTER_LINEAR)
            rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
            rgb = (rgb - _DET_MEAN) / _DET_STD
            batch[i] = rgb.transpose(2, 0, 1)
        logits = np.asarray(self._cls(batch), dtype=np.float32).reshape(len(chosen), 2)
        shifted = logits - np.max(logits, axis=1, keepdims=True)
        ex = np.exp(shifted)
        prob = ex / np.sum(ex, axis=1, keepdims=True)
        return prob[:, 0].copy(), prob[:, 1].copy()

    def _orientation_snapshot(self, image: np.ndarray, rotation: int) -> dict[str, Any]:
        """Evaluate the page after a clockwise candidate rotation."""
        candidate = _rot90_clockwise(image, rotation)
        dets = self._detect(candidate, self.orient_side)
        total_mass = 0.0
        horizontal: list[dict[str, Any]] = []
        for d in dets:
            mass = float(d["w"] * d["h"]) * float(d["score"])
            total_mass += mass
            # A rotated horizontal line becomes a tall bounding box.  This
            # geometry is the primary 90/270 discriminative signal.
            if d["w"] >= 1.15 * d["h"] and d["w"] >= 8 and d["h"] >= 4:
                horizontal.append(d)
        horizontal.sort(key=lambda b: (b["w"] * b["h"]), reverse=True)
        horizontal = horizontal[:_CLS_MAX_IMAGES]
        horizontal_mass = sum(
            float(d["w"] * d["h"]) * float(d["score"]) for d in horizontal
        )
        hmass = horizontal_mass / total_mass if total_mass > 0.0 else 0.0
        margin = 0.0
        n_p1 = 0
        if horizontal:
            probs = self._classify_crops(candidate, horizontal)
            assert probs is not None
            p0, p1 = probs
            areas = np.asarray([b["w"] * b["h"] for b in horizontal], dtype=np.float64)
            scores = np.asarray([b["score"] for b in horizontal], dtype=np.float64)
            # Limiting one unusually large box's influence avoids a decorative
            # banner outweighing all ordinary text lines.
            median_area = float(np.median(areas))
            weights = scores * np.minimum(areas, max(median_area * 3.0, 1.0))
            margin = float(np.sum((p0.astype(np.float64) - p1.astype(np.float64)) * weights) / max(float(weights.sum()), 1e-12))
            n_p1 = int(np.sum(p1 >= 0.90))
        return {
            "rotation_candidate": int(rotation),
            "raw_boxes": int(len(dets)),
            "horizontal_boxes": int(len(horizontal)),
            "horizontal_mass": float(hmass),
            "cls_margin": float(margin),
            "cls_p1_ge_0.90": int(n_p1),
        }

    @staticmethod
    def _snapshot_quality(s: dict[str, Any]) -> float:
        # horizontal_mass rejects sideways candidates; the classifier margin
        # ranks 0 versus 180.  Margin lies in [-1, 1].
        return float(s["horizontal_mass"] * max(0.0, 0.5 + 0.5 * float(s["cls_margin"])))

    def _choose_rotation(self, image: np.ndarray) -> tuple[int, dict[str, Any]]:
        """Choose the clockwise correction; never uses a recognizer.

        A confident upright-or-upside-down first result costs one low-res
        detection.  Sideways input needs a second candidate; if neither is
        clear, all four candidates are evaluated.  For candidate 90 a negative
        margin means it is upside-down, so the correction is 90+180=270.
        """
        snapshots: dict[int, dict[str, Any]] = {}
        s0 = self._orientation_snapshot(image, 0)
        snapshots[0] = s0
        if s0["horizontal_mass"] >= 0.60 and abs(s0["cls_margin"]) >= 0.08:
            rot = 0 if s0["cls_margin"] > 0 else 180
            return rot, self._orientation_meta(
                snapshots, rot, "early_0_180_branch", chosen_snapshot=s0
            )

        s90 = self._orientation_snapshot(image, 90)
        snapshots[90] = s90
        if s90["horizontal_mass"] >= 0.60 and abs(s90["cls_margin"]) >= 0.08:
            rot = 90 if s90["cls_margin"] > 0 else 270
            return rot, self._orientation_meta(
                snapshots, rot, "early_90_270_branch", chosen_snapshot=s90
            )

        for r in (180, 270):
            snapshots[r] = self._orientation_snapshot(image, r)
        best = max(
            snapshots,
            key=lambda r: (
                self._snapshot_quality(snapshots[r]),
                snapshots[r]["horizontal_mass"],
                snapshots[r]["cls_margin"],
                -r,
            ),
        )
        if snapshots[best]["horizontal_mass"] < 0.10:
            # No credible text direction; do not rotate an empty/ambiguous page.
            best = 0
        return best, self._orientation_meta(
            snapshots, best, "four_candidate_fallback",
            chosen_snapshot=snapshots[best],
        )

    @staticmethod
    def _orientation_meta(
        snapshots: dict[int, dict[str, Any]],
        rotation: int,
        decision: str,
        chosen_snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        chosen = chosen_snapshot if chosen_snapshot is not None else snapshots.get(rotation)
        if chosen is None:
            # An early 180 decision is the negative-margin branch of snapshot 0.
            chosen = snapshots[0]
        confident = bool(
            chosen["horizontal_mass"] >= 0.50
            and abs(chosen["cls_margin"]) >= 0.08
        )
        return {
            "method": "detector_geometry_plus_line_0_180_cls_vote",
            "decision": decision,
            "confident": confident,
            "selected_rotation": int(rotation),
            "basis_snapshot_rotation": int(chosen["rotation_candidate"]),
            "snapshots": [snapshots[k] for k in sorted(snapshots)],
        }

    # --------------------------------------------------------------- deskew
    def _estimate_skew(self, dets: list[dict[str, Any]]) -> dict[str, Any]:
        """Estimate clockwise page skew from long horizontal DBNet boxes.

        Returns only a diagnosis and ``angle_cv2_deg`` to pass to
        cv2.getRotationMatrix2D (positive = counter-clockwise correction).
        """
        diag: dict[str, Any] = {"applied": False, "angle_cv2_deg": 0.0, "reason": "disabled"}
        if not self.deskew:
            return diag
        cand = [
            d for d in dets
            if d["w"] >= 1.30 * d["h"] and d["w"] >= 20 and d["h"] >= 5
            and abs(float(d["theta"])) <= 12.0
        ]
        diag["candidate_boxes"] = int(len(cand))
        if len(cand) < 2:
            diag["reason"] = "fewer_than_two_long_lines"
            return diag
        values = np.asarray([float(d["theta"]) for d in cand], dtype=np.float64)
        weights = np.asarray([max(1.0, d["w"] * d["score"]) for d in cand], dtype=np.float64)
        med = _weighted_median(values, weights)
        residuals = np.abs(values - med)
        consensus = float(weights[residuals <= 1.25].sum() / weights.sum())
        good = residuals <= 1.25
        diag["weighted_median_deg"] = float(med)
        diag["consensus_weight"] = consensus
        diag["inlier_boxes"] = int(np.sum(good))
        if int(np.sum(good)) < 2 or consensus < 0.65:
            diag["reason"] = "inconsistent_line_angles"
            return diag
        est = float(np.sum(values[good] * weights[good]) / weights[good].sum())
        if abs(est) < 0.35 or abs(est) > 10.0:
            diag["reason"] = "outside_conservative_angle_range"
            return diag
        diag.update({"applied": True, "angle_cv2_deg": est, "reason": "accepted"})
        return diag

    @staticmethod
    def _rotate_small(image: np.ndarray, angle_cv2_deg: float) -> tuple[np.ndarray, np.ndarray]:
        h, w = image.shape[:2]
        center = (w / 2.0, h / 2.0)
        mat = cv2.getRotationMatrix2D(center, float(angle_cv2_deg), 1.0)
        cos = abs(float(mat[0, 0]))
        sin = abs(float(mat[0, 1]))
        nw = int(math.ceil(w * cos + h * sin))
        nh = int(math.ceil(w * sin + h * cos))
        mat[0, 2] += nw / 2.0 - center[0]
        mat[1, 2] += nh / 2.0 - center[1]
        # The expanded page border is paper-coloured and lies outside real
        # line boxes; line images themselves are never synthetically padded.
        sample = image[::8, ::8].reshape(-1, 3)
        paper = tuple(int(x) for x in np.median(sample, axis=0))
        rotated = cv2.warpAffine(
            image, mat, (nw, nh), flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT, borderValue=paper,
        )
        return rotated, mat

    # --------------------------------------------------------- row construction
    @staticmethod
    def _same_row(a: dict[str, Any], b: dict[str, Any]) -> bool:
        """Whether two detector fragments belong to one physical text row.

        Wide horizontal gaps are intentionally ignored: a left-hand example
        and its right-hand translation are one physical row for this API.
        Vertical separation remains strict.  Two small attachment rules catch
        separately detected tone superscripts / underlines.
        """
        ha, hb = a["y2"] - a["y1"], b["y2"] - b["y1"]
        minh, maxh = min(ha, hb), max(ha, hb)
        inter = min(a["y2"], b["y2"]) - max(a["y1"], b["y1"])
        if inter >= 0.45 * minh:
            return True
        cya, cyb = 0.5 * (a["y1"] + a["y2"]), 0.5 * (b["y1"] + b["y2"])
        if minh >= 0.60 * maxh and abs(cya - cyb) <= 0.30 * minh:
            return True

        # A small superscript/separately detected diacritic above or below a
        # much taller line: require size disparity, strong x containment and a
        # short vertical gap.  This is deliberately narrower than row merging.
        if minh <= 0.55 * maxh:
            small, big = (a, b) if ha <= hb else (b, a)
            sw = small["x2"] - small["x1"]
            bw = big["x2"] - big["x1"]
            ox = min(small["x2"], big["x2"]) - max(small["x1"], big["x1"])
            gap = max(big["y1"] - small["y2"], small["y1"] - big["y2"], 0)
            if sw <= 0.65 * bw and ox >= 0.60 * max(1, sw) and gap <= 0.35 * maxh:
                return True
            # Thin wide underline just below a line: attach downward only.
            if (ha <= 0.28 * hb or hb <= 0.28 * ha) and ox >= 0.50 * max(1, min(sw, bw)):
                thin, thick = (a, b) if ha <= hb else (b, a)
                if 0 <= thin["y1"] - thick["y2"] <= 0.30 * maxh or (
                    thick["y1"] <= thin["y1"] <= thick["y2"] + 0.25 * maxh
                ):
                    return True
        return False

    def _rows(self, dets: list[dict[str, Any]], width: int, height: int) -> list[dict[str, Any]]:
        n = len(dets)
        parent = list(range(n))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(i: int, j: int) -> None:
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[rj] = ri

        for i in range(n):
            for j in range(i + 1, n):
                if self._same_row(dets[i], dets[j]):
                    union(i, j)
        groups: dict[int, list[dict[str, Any]]] = {}
        for i in range(n):
            groups.setdefault(find(i), []).append(dets[i])

        rows: list[dict[str, Any]] = []
        for members in groups.values():
            members.sort(key=lambda d: (d["x1"], d["y1"]))
            rows.append(
                {
                    "fragments": members,
                    "x1": min(int(d["x1"]) for d in members),
                    "y1": min(int(d["y1"]) for d in members),
                    "x2": max(int(d["x2"]) for d in members),
                    "y2": max(int(d["y2"]) for d in members),
                }
            )
        rows.sort(
            key=lambda r: (
                sorted(d["y1"] + d["y2"] for d in r["fragments"])[len(r["fragments"]) // 2],
                r["x1"],
            )
        )
        # Protective vertical margin for diacritics.  It is small, and it is
        # capped at the midpoint to the neighbouring row so extra pixels never
        # steal ink from an adjacent physical line.
        for i, r in enumerate(rows):
            med_h = float(np.median([d["y2"] - d["y1"] for d in r["fragments"]]))
            ry = r["y2"] - r["y1"]
            # Tiny guard against one-pixel clipping of a descender or tone
            # mark just outside DBNet's expanded quadrilateral.  This samples
            # real neighbouring page pixels; nothing is filled or resized.
            pad_y = max(2, int(math.ceil(0.10 * max(med_h, ry))))
            pad_x = max(2, int(math.ceil(0.06 * max(med_h, ry))))
            top = r["y1"]
            bottom = r["y2"]
            if i > 0:
                prev_bottom = rows[i - 1]["y2"]
                if prev_bottom < r["y1"]:
                    top = max(r["y1"] - pad_y, (prev_bottom + r["y1"] + 1) // 2)
                else:
                    top = r["y1"]
            else:
                top = max(0, r["y1"] - pad_y)
            if i + 1 < len(rows):
                next_top = rows[i + 1]["y1"]
                if r["y2"] < next_top:
                    bottom = min(r["y2"] + pad_y, (r["y2"] + next_top) // 2)
                else:
                    bottom = r["y2"]
            else:
                bottom = min(height, r["y2"] + pad_y)
            left = max(0, r["x1"] - pad_x)
            right = min(width, r["x2"] + pad_x)
            if bottom <= top or right <= left:
                top, bottom = r["y1"], r["y2"]
                left, right = r["x1"], r["x2"]
            r["box"] = [int(left), int(top), int(right), int(bottom)]
            areas = np.asarray(
                [max(1, (d["x2"] - d["x1"]) * (d["y2"] - d["y1"])) for d in r["fragments"]],
                dtype=np.float64,
            )
            scores = np.asarray([d["score"] for d in r["fragments"]], dtype=np.float64)
            r["score"] = float(np.sum(scores * areas) / max(1.0, float(areas.sum())))
        return rows

    # --------------------------------------------------------------- public API
    def process(self, image: np.ndarray) -> dict[str, Any]:
        """Process one BGR uint8 page.  The input array is never modified."""
        if not isinstance(image, np.ndarray):
            raise TypeError("image must be a numpy.ndarray in BGR uint8 format")
        if image.dtype != np.uint8:
            raise TypeError(f"image dtype must be uint8, got {image.dtype}")
        if image.ndim != 3 or image.shape[2] != 3:
            raise ValueError(f"image must have shape H x W x 3, got {image.shape}")
        if image.shape[0] < 16 or image.shape[1] < 16:
            raise ValueError("image is too small; expected a whole page")
        src = np.ascontiguousarray(image)
        sh, sw = src.shape[:2]

        with self._lock:
            rotation, orientation = self._choose_rotation(src)
            upright = _rot90_clockwise(src, rotation)
            uh, uw = upright.shape[:2]

            # Run the final-resolution detector on the upright page.  If a
            # conservative global skew is accepted, transform its boxes with
            # the same matrix as the pixels instead of paying for another
            # detection pass.
            dets = self._detect(upright, self.max_side)
            diag = self._estimate_skew(dets)
            angle = float(diag.get("angle_cv2_deg", 0.0)) if diag.get("applied") else 0.0
            if diag.get("applied"):
                upright, mat = self._rotate_small(upright, angle)
                newh, neww = upright.shape[:2]
                transformed: list[dict[str, Any]] = []
                for d in dets:
                    pts = d["points"]
                    hom = np.concatenate(
                        [pts, np.ones((pts.shape[0], 1), dtype=np.float32)], axis=1
                    )
                    mapped = hom @ mat.T.astype(np.float32)
                    box = _bbox_from_points(mapped, neww, newh)
                    if box is None:
                        continue
                    x1, y1, x2, y2 = box
                    nd = dict(d)
                    nd.update({"x1": x1, "y1": y1, "x2": x2, "y2": y2,
                               "w": x2 - x1, "h": y2 - y1, "points": mapped,
                               # cv2's positive angle is counter-clockwise and
                               # therefore subtracts from clockwise image slope.
                               "theta": float(d["theta"]) - angle})
                    transformed.append(nd)
                dets = transformed
                ph, pw = newh, neww
            else:
                ph, pw = uh, uw

            rows = self._rows(dets, pw, ph)
            lines: list[dict[str, Any]] = []
            line_meta: list[dict[str, Any]] = []
            for idx, r in enumerate(rows):
                x1, y1, x2, y2 = r["box"]
                crop = np.ascontiguousarray(upright[y1:y2, x1:x2].copy())
                lines.append({"image": crop, "box": [int(x1), int(y1), int(x2), int(y2)]})
                members = r["fragments"]
                line_meta.append(
                    {
                        "index": int(idx),
                        "row": int(idx),
                        "box": [int(x1), int(y1), int(x2), int(y2)],
                        "score": float(round(r["score"], 6)),
                        "fragment_count": int(len(members)),
                        "fragment_boxes": [
                            [int(d["x1"]), int(d["y1"]), int(d["x2"]), int(d["y2"])]
                            for d in members
                        ],
                        "fragment_scores": [
                            float(round(d["score"], 6)) for d in members
                        ],
                    }
                )

        warnings: list[str] = []
        if not orientation.get("confident", False):
            warnings.append("orientation_low_confidence")
        if orientation.get("decision") == "four_candidate_fallback":
            warnings.append("orientation_four_candidate_fallback")
        if not dets:
            warnings.append("no_text_fragments_detected")

        # Explicitly cast everything here to JSON-native Python objects.
        meta: dict[str, Any] = {
            "version": __version__,
            "input_size": [int(sw), int(sh)],
            "page_size": [int(pw), int(ph)],
            "rotation": int(rotation),
            "deskew_deg": float(angle),
            "deskew": diag,
            "line_count": int(len(lines)),
            "row_count": int(len(rows)),
            "fragment_count": int(len(dets)),
            "orientation": orientation,
            "warnings": warnings,
            "model": {
                "det": "PP-OCRv6_small_det",
                "cls": "PP-LCNet_x1_0_textline_ori",
                "format": "Paddle static inference",
                "device": "cpu",
                "threads": int(self.threads),
                "max_side": int(self.max_side),
                "orient_side": int(self.orient_side),
            },
            "thresholds": {
                "det": _DET_THRESH, "box_mean": _BOX_THRESH,
                "unclip_ratio": _UNCLIP_RATIO,
            },
            "lines": line_meta,
        }
        return {"rotation": int(rotation), "lines": lines, "meta": meta}
