"""Local CPU entry and shared correction hooks for the desktop worker."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = Path(sys.executable).resolve().parents[1] / "ppsv3-tables"
sys.path.insert(0, str(BASE))
import studio_worker as studio
sys.path.insert(0, str(HERE))
import review59
import symbol67

# studio_worker serializes requests, and its writer never changes the recognition options.
_process = studio.process
_refine = review59.refine
_options = None


def process(req, emit, cancelled, paused):
    global _options
    if req.get("strategy", "scan") == "scan":
        _options = {k: req[k] for k in ("aspiration67", "star67", "tail67", "pinyin67") if k in req}
    else:
        _options = None
    try:
        return _process(req, emit, cancelled, paused)
    finally:
        _options = None


def refine(image, result, reader, warnings):
    _refine(image, result, reader, warnings)
    if _options is not None:
        symbol67.review(image, result, reader, _options, warnings)


if __name__ == "__main__":
    studio.process = process
    review59.refine = refine
    studio.main()
