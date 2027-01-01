"""Overlap CPU evidence collection with GPU inference in a private FineVision copy."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from copy import copy

import numpy as np
from ling45 import body as b
from ling46 import FineVision


def evidence(vis, imgs):
    prep = [b.norm(p[:, :, 0]) for p in imgs]
    han = b.hanread(vis.h, prep)
    sounds = b.predict(*vis.ph, prep)
    tone = b.verify(vis.gate, prep, sounds)
    return prep, han, sounds, tone


def upcoming(imgs):
    """Follow FineVision.readpieces. The actual input is checked again by Prefetch.run."""
    bins = defaultdict(list)
    for j in sorted(range(len(imgs)), key=lambda i: imgs[i].shape[1]/imgs[i].shape[0]):
        bins[b.bucket(imgs[j])].append(j)
    for width, ids in bins.items():
        n = max(2, 11520//width)
        for i in range(0, len(ids), n):
            yield width, ids[i:i+n]


class Prefetch:
    """At most one flight ahead. Never use speculative features for different pixels."""
    def __init__(self, encoder, imgs, pool):
        self.encoder, self.imgs, self.pool = encoder, imgs, pool
        self.batches = upcoming(imgs)
        next(self.batches, None)  # The first call uses the actual input directly.
        self.pending = None

    def _next(self, width, ids):
        x = np.stack([b.resized(self.imgs[j], width) for j in ids])
        return x, self.encoder.features.run(None, {self.encoder.inp: x})

    def run(self, names, feed):
        if self.pending is None:
            result = self.encoder.features.run(names, feed)
        else:
            expected, result = self.pending.result()
            self.pending = None
            if names is not None or not np.array_equal(expected, feed[self.encoder.inp]):
                raise RuntimeError("行识别预取与原始像素或次序不一致")
        job = next(self.batches, None)
        if job is not None and getattr(self.encoder.features, "peer", None) is not None:
            self.pending = self.pool.submit(self._next, *job)
        return result


class ParallelVision(FineVision):
    @classmethod
    def share(cls, original):
        if type(original) is not FineVision:
            raise RuntimeError("不是配套的行识别器")
        vis = cls.__new__(cls)
        vis.__dict__.update(vars(original))
        return vis

    def forward(self, images):
        if getattr(self.v.features, "peer", None) is None:
            return super().forward(images)
        result = [[] for _ in images]
        pairs = [(i, p) for i, g in enumerate(images) for p in b.pieces(g)]
        imgs = [p for _, p in pairs]
        if not imgs:
            return result
        # The copied reader can also hold the per-call path recorder from Ling49.
        # No global methods or weights change; CPU-only requests use the original object.
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="line-flow") as pool:
            side = pool.submit(evidence, self, imgs)
            reader = copy(self)
            reader.v = copy(self.v)
            reader.v.features = Prefetch(self.v, imgs, pool)
            paths = reader.readpieces(imgs)
            prep, han, sounds, tone = side.result()
            if reader.v.features.pending is not None:
                raise RuntimeError("行识别计划未完整消费")
        for j, (i, _) in enumerate(pairs):
            result[i].append(dict(v=paths[j], h=han[j], p=sounds[j], tone=tone[j], w=prep[j].shape[1]))
        return result
