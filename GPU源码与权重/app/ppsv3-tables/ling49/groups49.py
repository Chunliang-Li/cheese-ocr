"""Ling49: preserve all visible pixels and restore the original logical widths."""
from pathlib import Path
import math
from collections import defaultdict
from functools import lru_cache
from copy import copy
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import ling46
from ling45 import body as b

WIDTHS = (320, 640, 960, 1280, 1600, 1920)

# At column j the spatial receptive field is [4j-left, 4j+right]. At each
# squeeze, the Gather feeding ReduceMean restores all columns in their
# original positions. Stages 110 and 144 share the stricter bound of 144.
GATES = ((23,7,11), (76,23,27), (144,39,43), (185,51,55))

@lru_cache(maxsize=1024)
def columns(w, goal, right):
    """Repeat one interior constant column; leave BOTH borders in their original order."""
    k = (w-1-right)//4
    if not (0 <= k < w//4 and w <= goal and w%4 == goal%4 == 0):
        raise ValueError("Invalid width map")
    seq = np.arange(goal//4, dtype=np.int64)
    n = (goal-w)//4
    seq[k:k+n] = k
    seq[k+n:] -= n
    seq.setflags(write=False)
    return seq

@lru_cache(maxsize=2048)
def plan(logical, visible):
    """Return the physical input width and immutable column maps; never shrink text."""
    if logical not in WIDTHS or not 1 <= visible <= logical:
        raise ValueError("Invalid piece geometry")
    # With little padding relative to the line, restoring five maps costs more
    # than it saves. Keep full spatial width beyond the two short buckets.
    if logical > 640:
        return logical, {}
    maps = {}
    previous = None
    for stop, left, right in GATES:
        need = visible + left + right + 1
        w = min(logical, (need + 15)//16 * 16)
        if previous is None:
            if w == logical:
                return logical, {}
            first = w
        else:
            maps["next" + str(previous)] = columns(prev_width, w, prev_right)
        if w < logical and 4*((w-1-right)//4)-left < visible:
            raise ValueError("Insufficient blank margin")
        maps["full" + str(stop)] = columns(w, logical, right)
        previous, prev_width, prev_right = stop, w, right
    return first, maps


def content_width(im, logical):
    h, w = im.shape[:2]
    return min(logical, max(1, math.ceil(48*w/h)))


class Predictions:
    """Local to one input batch. Only the encoder work is rescheduled."""
    def __init__(self, encoder, imgs):
        self.encoder = encoder
        self.groups = defaultdict(list)
        jobs = defaultdict(list)
        for i in sorted(range(len(imgs)), key=lambda j: imgs[j].shape[1]/imgs[j].shape[0]):
            im = imgs[i]
            w = b.bucket(im)
            u = content_width(im, w)
            c, mapping = plan(w, u)
            row = (i, w, c, u, mapping)
            self.groups[w].append(row)
            key = (w, c, tuple(len(v) for v in mapping.values()))
            jobs[key].append(row)
        self.result = [None]*len(imgs)
        self.inputs = [None]*len(imgs)
        # Longest groups first. Use row-sized units within each shape to keep
        # large per-position character distributions out of shared cache.
        order = sorted(jobs, key=lambda p: p[0]+3*p[1], reverse=True)
        queue = [q for k in order for q in jobs[k]]
        solo = len(queue) < 4 or encoder.threads == 1

        def one(job):
            i, w, c, u, mapping = job
            arr = b.resized(imgs[i], c)
            if arr.dtype != np.float32 or arr.shape != (3,48,c) or arr[:,:,u:].any():
                raise ValueError("Unexpected input pixels")
            self.inputs[i] = arr
            if solo:
                engine = encoder.team if mapping else encoder.original
            else:
                engine = encoder.fast if mapping else encoder.full
            self.result[i] = engine.run(None, {encoder.key: arr[None], **mapping})

        if solo:
            for job in queue:
                one(job)
        else:
            # Each worker uses an independent single-thread call.
            list(encoder.pool.map(one, queue))
        self.seen = 0

    def run(self, names, feed):
        (key, x), = feed.items()
        group = self.groups[x.shape[3]]
        rows = group[:len(x)]
        del group[:len(x)]
        if key != self.encoder.key or names is not None or len(rows) != len(x):
            raise RuntimeError("Unexpected encoder call")
        # Do not rely on sort order alone: compare every visible pixel and
        # the remaining padding with the original preprocessor, every time.
        for (i, _, c, _, _), part in zip(rows, x, strict=True):
            if not np.array_equal(part[:,:,:c], self.inputs[i]) or part[:,:,c:].any():
                raise RuntimeError("Original scaling or row order changed")
        values = (self.result[j] for j, *_ in rows)
        answers = [np.concatenate(t, axis=0) for t in zip(*values, strict=True)]
        if self.encoder.verify is not None:
            self.encoder.verify(x, answers, rows)
        self.seen += len(rows)
        return answers


class WidthGroups:
    def __init__(self, reader, ort, assets):
        self.vis = reader.vis
        self.original = self.vis.v.features
        self.key = self.vis.v.inp
        self.threads = reader.cfg["threads"]
        self.full = ling46.session(ort, assets / "ling46/encoder46.onnx", 1)
        self.fast = ling46.session(ort, assets / "ling49/stair49.onnx", 1)
        self.team = ling46.session(ort, assets / "ling49/stair49.onnx", self.threads)
        self.verify = None
        self.pool = ThreadPoolExecutor(max_workers=self.threads, thread_name_prefix="ling49")

    def readpieces(self, imgs):
        # Run the original FineVision + Correction on private shallow copies.
        # Their weights, decoder, patch model and all downstream passes are shared.
        shadow = copy(self.vis)
        shadow.v = copy(self.vis.v)
        pending = Predictions(self, imgs)
        shadow.v.features = pending
        result = ling46.FineVision.readpieces(shadow, imgs)
        if pending.seen != len(imgs):
            raise RuntimeError("Unconsumed OCR rows")
        return result

    def close(self):
        self.pool.shutdown(wait=True)
