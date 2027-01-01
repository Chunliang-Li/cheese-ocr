"""FP32 row scheduling in the isolated GPU process. All outputs keep cheeseocrV1.1 logical widths."""
from functools import lru_cache

import numpy as np

# Match Ling49 without importing the CPU runtime inside the CUDA process.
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


def groups(x):
    """Split only profitable gaps. Keep like-sized rows together, including singleton outliers."""
    logical = x.shape[3]
    if logical > 640:
        return [(None, logical, {})]
    # Nonzero data is always retained, including marks in the final column.
    mask = np.any(x, axis=(1, 2))
    visible = np.where(mask.any(axis=1), logical - mask[:, ::-1].argmax(axis=1), 1)
    order = np.argsort(visible, kind="stable")
    widths = visible[order]
    # Limit new shapes, amortize session calls, and avoid using the compact graph
    # when its later stages would do nearly as much work as the full one.
    def schedule(a, b):
        width, maps = plan(logical, int(widths[b-1]))
        if logical - width < 80:
            width, maps = logical, {}
        return order[a:b], width, maps
    pending = [(0, len(x))]
    for _ in range(2):
        saving, best = 768, None
        for i, (a, b) in enumerate(pending):
            full = schedule(a, b)[1]
            for j in range(a+1, b):
                if widths[j-1] == widths[j]:
                    continue
                gain = (full - schedule(a, j)[1]) * (j-a)
                if gain > saving:
                    saving, best = gain, (i, a, j, b)
        if best is None:
            break
        i, a, j, b = best
        pending[i:i+1] = [(a, j), (j, b)]
    if len(pending) == 1:
        _, width, maps = schedule(*pending[0])
        return [(None, width, maps)]
    return [schedule(a, b) for a, b in pending]


def budget(free_mib):
    """Upper bound in summed logical widths; use conservative batches if query fails."""
    if free_mib is None or free_mib < 768:
        return 2880
    if free_mib < 1280:
        return 4800
    if free_mib < 2048:
        return 7680
    return 11520


def allocation_failure(exc):
    message = str(exc).lower()
    return isinstance(exc, MemoryError) or any(t in message for t in (
        "failed to allocate memory", "out of memory", "cudaerrormemoryallocation",
        "alloc_failed", "memory allocation failed", "available memory of"))


class Encoder:
    def __init__(self, full, stair, memory):
        self.full, self.stair = full, stair
        self.memory = memory
        # A local OOM may come from the provider arena even if the driver reports free VRAM.
        self.limit = {False: 11520, True: 7680}

    def _infer(self, x, width, maps, available):
        compact = bool(maps)
        sess, name = self.stair if compact else self.full
        if compact and x[..., width:].any():
            raise ValueError("压缩范围包含非空像素")
        logical = x.shape[3]
        offset = 0
        while offset < len(x):
            count = max(1, min(available, self.limit[compact]) // logical)
            batch = np.ascontiguousarray(x[offset:offset+count, :, :, :width])
            try:
                result = sess.run(None, {name: batch, **maps})
            except Exception as exc:
                if len(batch) == 1 or not allocation_failure(exc):
                    raise  # The host reruns the original entire request on CPU.
                self.limit[compact] = (len(batch)//2) * logical
                continue  # Retry the same offset, not the next batch.
            yield result
            offset += len(batch)

    def run(self, x):
        if x.ndim != 4 or x.shape[1:3] != (3, 48) or x.shape[3] not in WIDTHS or not len(x):
            raise ValueError("无效的行编码尺寸")
        available = budget(self.memory())
        pieces, order = [], []
        for ids, width, maps in groups(x):
            if ids is not None:
                order.append(ids)
            pieces.extend(self._infer(x if ids is None else x[ids], width, maps, available))
        if len(pieces) == 1:
            return pieces[0]
        result = [np.concatenate(a, axis=0) for a in zip(*pieces, strict=True)]
        if order:
            inverse = np.argsort(np.concatenate(order))
            result = [a[inverse] for a in result]
        return result
