# Copyright (c) 2024 PaddlePaddle Authors. All Rights Reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""cheese-ocr fast-text front end, adapted from local PaddleX 3.8.0 inference:
models/{text_detection,common/vision,image_classification}/processors.py,
pipelines/components/common/{sort_boxes,crop_image_regions,warp_image}.py
and pipelines/ocr/pipeline.py. Modified to run only the quad/fast path,
with NumPy callbacks and the settings of ppsv3-tables/pdf_pipeline.configure_ocr.
"""
import math

import cv2
import numpy as np
import pyclipper

# Shared text detector limit for both devices, layout, fast text and CLI rows.
DET_MAX_SIDE = 1440


def _chw(image):
    # Keep two separate FP32 operations per plane, not (x / 255 - mean) / std.
    chw = np.ascontiguousarray(image.transpose(2, 0, 1), dtype=np.float32)
    for plane, mean, std in zip(chw, (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)):
        plane *= (1 / 255) / std
        plane += -mean / std
    return chw


def _det_input(image):
    h, w = image.shape[:2]
    if h + w < 64:
        padded = np.zeros((max(32, h), max(32, w), 3), np.uint8)
        padded[:h, :w] = image
        image = padded
        h, w = image.shape[:2]
    ratio = min(1.0, DET_MAX_SIDE / max(h, w))
    size = tuple(max(32, round(int(s * ratio) / 32) * 32) for s in (w, h))
    if size != (w, h):
        image = cv2.resize(image, size)
    return _chw(image)[None]  # detector consumes BGR


def _quad(contour):
    rect = cv2.minAreaRect(contour)
    a, d, b, c = sorted(cv2.boxPoints(rect), key=lambda p: p[0])
    if d[1] <= a[1]:
        a, d = d, a
    if c[1] <= b[1]:
        b, c = c, b
    return np.array([a, b, c, d]), min(rect[1])


def _score(prob, quad):
    h, w = prob.shape
    x0 = max(0, min(math.floor(quad[:, 0].min()), w - 1))
    x1 = max(0, min(math.ceil(quad[:, 0].max()), w - 1))
    y0 = max(0, min(math.floor(quad[:, 1].min()), h - 1))
    y1 = max(0, min(math.ceil(quad[:, 1].max()), h - 1))
    roi = prob[y0:y1 + 1, x0:x1 + 1]
    mask = np.zeros(roi.shape, np.uint8)
    local = quad - np.float32([x0, y0])
    cv2.fillPoly(mask, [local.astype(np.int32)], 1)
    return cv2.mean(roi, mask)[0]


def _boxes(prob, h, w):
    mask = (prob > 0.2).astype(np.uint8)
    contours = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[-2]
    # PaddleX stores the original dimensions in a float64 shape vector.
    scale = np.array([w / prob.shape[1], h / prob.shape[0]], dtype=np.float64)
    boxes = []
    for contour in contours[:3000]:
        quad, short = _quad(contour)
        if short < 3 or _score(prob, quad) < 0.45:
            continue
        distance = cv2.contourArea(quad) * 1.4 / cv2.arcLength(quad, True)
        offset = pyclipper.PyclipperOffset()
        offset.AddPath(quad, pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
        paths = offset.Execute(distance)
        if not paths:
            continue
        try:
            expanded = np.array(paths)
        except ValueError:  # ragged paths: same fallback as DBPostProcess
            expanded = np.array(paths[0])
        quad, short = _quad(expanded.reshape(-1, 1, 2))
        if short >= 5:
            boxes.append(np.rint(quad * scale).clip(0, (w, h)).astype(np.int16))

    boxes.sort(key=lambda b: (b[0, 1], b[0, 0]))
    for i in range(1, len(boxes)):
        for j in range(i, 0, -1):
            prev, curr = boxes[j - 1], boxes[j]
            if abs(curr[0, 1] - prev[0, 1]) >= 10 or curr[0, 0] >= prev[0, 0]:
                break
            boxes[j - 1], boxes[j] = curr, prev
    return boxes


def crop_transform(poly):
    # Refit after rounding/clipping to the page; do not warp the int16 box directly.
    points, _ = _quad(poly.astype(np.int32))
    a, b, c, d = points
    w = int(max(np.linalg.norm(a - b), np.linalg.norm(c - d)))
    h = int(max(np.linalg.norm(a - d), np.linalg.norm(b - c)))
    dst = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    return w, h, cv2.getPerspectiveTransform(points, dst)


def _crop(image, poly):
    w, h, matrix = crop_transform(poly)
    crop = cv2.warpPerspective(image, matrix, (w, h), flags=cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_REPLICATE)
    if crop.shape[0] / crop.shape[1] >= 1.5:
        crop = np.rot90(crop)
    return np.ascontiguousarray(crop)


def _orient(crops, classify, exact=True):
    angles = []
    for start in range(0, len(crops), 8):
        batch = crops[start:start + 8]
        x = np.stack([_chw(cv2.resize(cv2.cvtColor(im, cv2.COLOR_BGR2RGB), (160, 80)))
                      for im in batch])
        scores = classify(x)
        if not isinstance(scores, np.ndarray) or scores.shape != (len(batch), 2):
            raise ValueError(f"classify must return an ndarray of shape ({len(batch)}, 2)")
        if not np.isfinite(scores).all():
            raise ValueError("non-finite orientation scores")
        angles.extend(scores.argsort(axis=1)[:, -1].tolist())  # Topk picks 1 on ties
    for i, angle in enumerate(angles):
        if angle:
            if exact:
                # A permutation of pixel centres: no interpolation, edge loss or black seam.
                crops[i] = cv2.rotate(crops[i], cv2.ROTATE_180)
                continue
            # Retain the old PaddleX affine transform only for compatibility.
            h, w = crops[i].shape[:2]
            mat = cv2.getRotationMatrix2D((w / 2, h / 2), 180, 1.0)
            crops[i] = cv2.warpAffine(crops[i], mat, (w, h), flags=cv2.INTER_CUBIC)
    return angles


def extract(image, detect, classify, exact=True):
    """Return aligned int16 quads, 0/1 orientations and contiguous BGR crops.

    Both callbacks take NCHW float32. No detections returns three empty lists
    without calling classify. Invalid inputs/outputs and inference errors propagate.
    """
    if (not isinstance(image, np.ndarray) or image.dtype != np.uint8
            or image.ndim != 3 or image.shape[2] != 3 or not image.size):
        raise ValueError("expected a nonempty HWC uint8 BGR page")
    h, w = image.shape[:2]
    if max(h, w) > np.iinfo(np.int16).max:
        raise ValueError("page coordinates exceed int16 range")
    pred = detect(_det_input(image))
    if (not isinstance(pred, np.ndarray) or pred.ndim != 4
            or pred.shape[:2] != (1, 1) or not pred.size):
        raise ValueError("detect must return an ndarray of shape (1, 1, H, W)")
    if not np.isfinite(pred).all():
        raise ValueError("non-finite detection map")
    polys, crops = [], []
    for poly in _boxes(pred[0, 0], h, w):
        crop = _crop(image, poly)
        if crop.size:
            polys.append(poly)
            crops.append(crop)
    angles = _orient(crops, classify, exact)
    return polys, angles, crops
