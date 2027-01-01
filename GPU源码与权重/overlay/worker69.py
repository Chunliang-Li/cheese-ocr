"""GPU worker. Shared document/extension pipeline plus an isolated CUDA engine."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import worker67
from worker67 import studio
from device69 import probe


def small_image(req):
    # Read dimensions only. Multi-page formats, PDFs and explicit device choices stay untouched.
    path = Path(req["path"])
    if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".bmp"):
        return False
    try:
        from PIL import Image
        with Image.open(path, formats=("PNG", "JPEG", "BMP")) as im:
            return im.width * im.height <= 160_000 and not getattr(im, "is_animated", False)
    except Exception:
        return False  # The normal decoder remains responsible for file errors.


def process(req, emit, cancelled, paused):
    if req.get("device", "auto") == "auto" and small_image(req):
        req = dict(req, device="auto-small")
    return worker67.process(req, emit, cancelled, paused)


def get_engine(device, mode, emit):
    if device not in ("auto", "auto-small", "gpu:0", "cpu") or mode != "text":
        raise ValueError("无效的运行参数")
    key = (device, mode)
    engine = studio._engine
    peer = getattr(engine, "peer", None)
    if peer is not None:
        if device == "cpu":
            engine.restore("")
            engine = engine.base
        else:
            engine.select(device != "auto-small")
    elif engine is not None and studio._key == key:
        pass  # Keep a failed CUDA context disabled until release or an explicit device change.
    elif device in ("cpu", "auto-small"):
        if engine is None:
            from local_recognizer import text_runner
            engine = text_runner("cpu", notify=emit)
        elif device == "cpu":
            engine.cfg.pop("device_note", None)
    else:
        engine = accelerate(engine, emit)
    studio._engine, studio._key = engine, key
    if engine.cfg.get("device_note"):
        message = engine.cfg["device_note"]
    elif device == "auto-small":
        message = "小图自动使用 CPU，省去显卡传输"
    else:
        message = "cheeseocrV1.1 · NVIDIA GPU · FP32 · 抗污 R2" if engine.cfg["device"] == "gpu:0" else "cheeseocrV1.1 · CPU"
    emit(dict(event="phase", text=message))
    return engine


def accelerate(engine, emit):
    from local_recognizer import text_runner
    hardware = probe()
    peer = None
    note = hardware["reason"]
    if hardware["available"]:
        emit(dict(event="phase", text="正在加载 cheeseocrV1.1 和 NVIDIA GPU，首次启动需要一些时间"))
        try:
            from gpu69 import Peer, Hybrid
            peer = Peer()
        except Exception:
            note = "显卡进程无法启动"
    try:
        # Original loader checks every CPU graph, runtime and dictionary before first use.
        if engine is None:
            engine = text_runner("cpu")
        elif hasattr(engine, "base") and engine.peer is None:
            engine = engine.base
    except BaseException:
        if peer is not None:
            peer.close()
        raise
    if peer is not None:
        try:
            peer.check()
            return Hybrid(engine, peer)
        except Exception:
            peer.close()
            note = "显卡初始化失败"
    engine.cfg["device_note"] = note + "，已使用 CPU"
    return engine


class CommandClock:
    """Reduce the initial 75 ms between queued jobs; keep the long idle polling rate."""
    from time import monotonic as _clock

    @staticmethod
    def monotonic():
        return CommandClock._clock()

    def __init__(self):
        self.delay = 0.002

    def sleep(self, seconds):
        import time
        if seconds != 0.075:
            return time.sleep(seconds)
        time.sleep(self.delay)
        self.delay = min(seconds, self.delay * 2)


def main():
    import pdf_document
    prepare = pdf_document.prepare_page

    def prepare_page(runner, *args, **kwargs):
        state = prepare(runner, *args, **kwargs)
        # A late table/crop re-read can trigger a GPU fallback after the initial snapshot.
        state.cfg.update(runner.cfg)
        return state

    pdf_document.prepare_page = prepare_page
    # Limit the clock adapter to this worker module. Never change time.sleep globally.
    clock = CommandClock()
    execute = studio.execute
    def execute_job(*args, **kwargs):
        try:
            return execute(*args, **kwargs)
        finally:
            clock.delay = 0.002
    studio.time = clock
    studio.execute = execute_job
    studio.get_engine = get_engine
    studio.process = process
    worker67.review59.refine = worker67.refine
    studio.main()


if __name__ == "__main__":
    main()
