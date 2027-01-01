"""Bind only high-cost operations to CUDA. Keep 06 as the checked, hot CPU fallback."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

import numpy as np
from tensor69 import receive, send


class Peer:
    """The worker is serial; only one remote request can be pending."""
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gpu-pipe")
        self.proc = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8",
                                      Path(__file__).with_name("cuda69.py")],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=sys.stderr, creationflags=subprocess.CREATE_NO_WINDOW)
        self.ready = self.pool.submit(receive, self.proc.stdout)

    def check(self):
        if self.ready.result(timeout=90) != ("ready", []):
            raise RuntimeError("显卡进程未就绪")

    def _infer(self, op, x):
        send(self.proc.stdin, op, [x])
        kind, ys = receive(self.proc.stdout)
        n, _, h, w = x.shape
        expected = {"det": [(1, 1, h, w)], "cls": [(n, 2)],
                    "rec": [(n, w//8, 120), (n, w//8, 55), (n, w//8), (n, w//8)]}[op]
        if kind != op or [y.shape for y in ys] != expected:
            raise ValueError("显卡输出维度异常")
        for i, y in enumerate(ys):
            if y.dtype != (np.int64 if i == 2 else np.float32) or not np.isfinite(y).all():
                raise ValueError("显卡输出无效")
        return ys

    def infer(self, op, x):
        # A stuck/failed native context must not prevent CPU recovery or releasing the worker.
        return self.pool.submit(self._infer, op, x).result(timeout=60)

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.pool.shutdown(wait=True)
        # After the child has died, closing BufferedWriter retries the last failed write.
        # Windows can raise EINVAL (not BrokenPipeError) on this final flush.
        for stream in (self.proc.stdin, self.proc.stdout):
            try:
                stream.close()
            except OSError:
                pass


class Hybrid:
    """Keep the original detector geometry, width buckets, correction and reader methods."""
    def __init__(self, base, peer):
        self.base = base
        self.peer = peer
        self.cfg = base.cfg
        self.lines = base.lines
        self.rec = base.rec
        self.table_recognition_pipeline = base.table_recognition_pipeline
        self.pipeline_name = base.pipeline_name
        self.det, self.cls = base.det, base.cls
        self.encoder = self.lines.base.vis.v
        self.original = self.encoder.features
        self.groups = self.lines.groups
        self.backend = self.cfg["backend"]
        if self.groups.original is not self.original or self.encoder is not self.lines.base.nets["rec"]:
            raise RuntimeError("编码器绑定与 cheeseocrV1.1 不符")
        from flow71 import ParallelVision
        self.cpu_vision = self.lines.base.vis
        self.gpu_vision = ParallelVision.share(self.cpu_vision)
        self.select(True)

    def select(self, enabled, note=""):
        # Auto can use the hot CPU for a small screenshot, keeping CUDA warm for the next page.
        self.lines.base.vis = self.gpu_vision if enabled else self.cpu_vision
        self.lines.groups = None if enabled else self.groups
        self.encoder.features = self if enabled else self.original
        self.base.det = self.detect if enabled else self.det
        self.base.cls = self.classify if enabled else self.cls
        self.cfg.update(device="gpu:0" if enabled else "cpu",
                        backend="onnxruntime-cuda-fp32" if enabled else self.backend,
                        gpu_sessions=4 if enabled else 0, device_note=note)

    def restore(self, note):
        peer, self.peer = self.peer, None
        self.select(False, note)
        peer.close()

    def call(self, key, data, cpu):
        if self.peer is not None:
            try:
                return self.peer.infer(key, data)[0]
            except Exception:
                self.restore("显卡推理中断，已切回 CPU 继续识别")
        return cpu(data)

    def detect(self, data):
        return self.call("det", data, self.det)

    def classify(self, data):
        return self.call("cls", data, self.cls)

    def run(self, names, feed):
        if self.peer is not None:
            try:
                return self.peer.infer("rec", feed[self.encoder.inp])
            except Exception:
                self.restore("显卡行识别中断，已切回 CPU 继续识别")
        return self.original.run(names, feed)

    def page(self, image):
        return self.base.page(image)

    def region(self, image):
        return self.base.region(image)

    def close(self):
        if self.peer is not None:
            self.restore("")
        self.base.close()
