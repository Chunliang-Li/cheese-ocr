"""Read-only probe shared by settings and the isolated CUDA worker. No model loads here."""
from pathlib import Path
import hashlib
import json
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
BASE = Path(sys.executable).resolve().parents[1] / "ppsv3-tables"
ASSETS = BASE / "static_cpu"
RUNTIME = ROOT / "gpu-runtime"
NVIDIA = RUNTIME / "nvidia"
NVIDIA_PIN = "3ef90ccf63c0c4345082fe06edb211fe805781cdd87606c8788c746e702f533d"
BUNDLE_PIN = "d003e51c9f724253c966fcad2415ab6097cf2d68385ff54486955d05def2cfa7"
# Keep the signed CPU source mandatory; the CUDA schedule has the same 426 initializers.
ENCODER = RUNTIME / "base-top.onnx"
STAIR = RUNTIME / "stair-top.onnx"
SCHEDULES = {
    ENCODER: "970f18c5213078fe449659c2179fa2d7d8046c065cfc3dc4a781bb67f803dad8",
    STAIR: "b85196d3b13bcd8541724036f038e0b6fb64bf95e42c6ade13c88a5618e61031",
}
DLLS = (
    ("cuda_runtime", "cudart64_12.dll"), ("cublas", "cublasLt64_12.dll"),
    ("cublas", "cublas64_12.dll"), ("cufft", "cufft64_11.dll"),
    ("curand", "curand64_10.dll"), ("cudnn", "cudnn64_9.dll"),
)
GRAPHS = {
    "det": ("det.onnx", "e6260ca39b7e0738c2f1a8701aff40da1ebedae7c978af7aeb75263652ef4ceb"),
    "cls": ("cls.onnx", "ee3f047f54fc43c8fe586996fb9d5cb84f9771101b7ba4eccbfa86304c03e720"),
    "rec": ("ling46/encoder46.onnx", "a282c84dae29226715c24aeb57c7d2a677244a5477909b8c3640e1086ea6b989"),
    "stair": ("ling49/stair49.onnx", "c1d3aa9e5aba74e4f62fbd9f559867b5b3f68c7b053d5310d89db2939cb604d9"),
}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify(full=False):
    # Full content checks in the CUDA owner before any third-party code is imported.
    manifest = RUNTIME / "bundle.json"
    if not manifest.is_file() or digest(manifest) != BUNDLE_PIN:
        raise RuntimeError("GPU 运行库清单缺失或不匹配")
    for name, (size, sha) in json.loads(manifest.read_bytes())["files"].items():
        p = RUNTIME / name
        if not p.is_file() or p.stat().st_size != size or (full and digest(p) != sha):
            raise RuntimeError("GPU 运行库缺失或校验失败，请完整解压 GPU 版")
    providers = RUNTIME / "nvidia-files.json"
    if not providers.is_file() or digest(providers) != NVIDIA_PIN:
        raise RuntimeError("缺少匹配的 CUDA 12 配套清单")
    for filename, (size, sha) in json.loads(providers.read_bytes()).items():
        p = RUNTIME / filename
        if not p.is_file() or p.stat().st_size != size or (full and digest(p) != sha):
            raise RuntimeError("显卡库不完整或校验失败，请重新解压 GPU 版")
    for group, lib in DLLS:
        if not (NVIDIA / group / "bin" / lib).is_file():
            raise RuntimeError("未找到配套的 CUDA 12 显卡库")
    for part in ("cnn", "graph", "ops", "heuristic", "engines_precompiled", "engines_runtime_compiled"):
        if not (NVIDIA / "cudnn/bin" / ("cudnn_" + part + "64_9.dll")).is_file():
            raise RuntimeError("配套的 cuDNN 9 文件不完整")
    for graph, pin in SCHEDULES.items():
        if not graph.is_file() or (full and digest(graph) != pin):
            raise RuntimeError("行识别加速图不完整，请保留 GPU 配套目录")
    for name, sha in GRAPHS.values():
        p = ASSETS / name
        if not p.is_file() or (full and digest(p) != sha):
            raise RuntimeError("不是配套的 cheeseocrV1.1 识别图")


def probe():
    name = ""
    try:
        verify()
        if os.environ.get("CUDA_VISIBLE_DEVICES", "0").split(",")[0].strip() in ("", "-1"):
            raise RuntimeError("当前环境未开放显卡")
        sys.path.insert(0, str(BASE))
        try:
            from device_info import _driver
        finally:
            sys.path.pop(0)
        name, arch, driver = _driver()
        if driver < 12000 or arch < 60:
            raise RuntimeError("显卡或驱动不支持配套的 CUDA 12 运行库")
        return dict(available=True, name=name, reason="", detail=
                    "cheeseocrV1.1 · CUDA 12 · FP32。显卡按可用显存合批，短行减少空白计算。自动选择时小图用 CPU。"
                    "校正和排版由 CPU 完成。首次加载较慢，实际设备以任务结束后的提示为准。")
    except Exception as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) else "未检测到可用的 NVIDIA 驱动或显卡运行库"
        return dict(available=False, name=name, reason=reason, detail="可继续用 CPU 识别。恢复显卡后，请释放内存并重新检测。")


if __name__ == "__main__":
    print(json.dumps(probe(), ensure_ascii=False))
