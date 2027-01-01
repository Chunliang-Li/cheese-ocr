"""Bounded tensor frames on a private pair of inherited pipes. No pickle or temporary images."""
import json
import math
import numpy as np

MAX_BYTES = 32 * 1024**2
DTYPES = {"<f4": np.float32, "<i8": np.int64}


def send(stream, op, tensors):
    values = [np.ascontiguousarray(t) for t in tensors]
    header = [op, [[v.dtype.str, v.shape] for v in values]]
    stream.write(json.dumps(header).encode("ascii") + b"\n")
    for value in values:
        stream.write(memoryview(value).cast("B"))
    stream.flush()


def receive(stream):
    header = stream.readline(2048)
    if not header.endswith(b"\n"):
        raise EOFError("显卡进程未应答")
    op, shapes = json.loads(header)
    if len(shapes) > 4:
        raise ValueError("张量数异常")
    arrays = []
    remaining = MAX_BYTES
    for fmt, shape in shapes:
        if fmt not in DTYPES or not 1 <= len(shape) <= 4 or not all(type(d) is int and d > 0 for d in shape):
            raise ValueError("无效的显卡数据")
        size = math.prod(shape) * np.dtype(fmt).itemsize
        remaining -= size
        if remaining < 0:
            raise ValueError("显卡数据过大")
        arr = np.empty(shape, dtype=DTYPES[fmt])
        if stream.readinto(memoryview(arr).cast("B")) != size:
            raise EOFError("显卡数据不完整")
        arrays.append(arr)
    return op, arrays
