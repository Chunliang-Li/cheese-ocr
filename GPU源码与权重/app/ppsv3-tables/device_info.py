"""Read-only capability probe for this Windows installation. Never creates a CUDA context."""
from pathlib import Path
import json
import os
import re
import sys


HERE = Path(__file__).resolve().parent
SITE = HERE.parent / "ppsv3-env/Lib/site-packages"
CPU_ONLY = "当前安装不含 NVIDIA 显卡运行组件"
CUDA_FILES = (
    "cuda_runtime/bin/cudart64_12.dll", "cublas/bin/cublas64_12.dll",
    "cublas/bin/cublasLt64_12.dll", "cudnn/bin/cudnn64_9.dll",
    "cudnn/bin/cudnn_ops64_9.dll", "cudnn/bin/cudnn_cnn64_9.dll",
    "cudnn/bin/cudnn_graph64_9.dll", "cudnn/bin/cudnn_engines_precompiled64_9.dll",
)


def _result(available, name="", reason="", detail=""):
    return dict(available=available, name=name, reason=reason, detail=detail)


def _build_info(site):
    # Read the wheel metadata as text, without executing Paddle or importing CUDA libraries.
    path = site / "paddle/version/__init__.py"
    data = path.read_text(encoding="utf-8")
    version = re.search(r"(?m)^cuda_version\s*=\s*['\"]([0-9]+[.][0-9]+)", data)
    targets = re.search(r"(?m)^compiled_cuda_archs\s*=\s*\[([0-9, ]+)\]", data)
    archs = [int(x) for x in re.findall(r"[0-9]+", targets.group(1))] if targets else []
    return (version.group(1) if version else ""), archs


def _driver():
    import ctypes as ct
    # Load the system driver, not a similarly named file next to the executable.
    lib = ct.WinDLL("nvcuda.dll", winmode=0x800)
    def check(code):
        if code == 100:
            raise RuntimeError("没有可见的 NVIDIA CUDA 显卡")
        if code in (35, 803, 804):
            raise RuntimeError("NVIDIA 驱动与显卡运行库不兼容，请更新驱动")
        if code:
            raise RuntimeError(f"NVIDIA 驱动初始化失败（CUDA {code}），请检查驱动")
    check(lib.cuInit(0))
    count, device, version = ct.c_int(), ct.c_int(), ct.c_int()
    check(lib.cuDeviceGetCount(ct.byref(count)))
    if count.value < 1:
        raise RuntimeError("没有可见的 NVIDIA CUDA 显卡")
    check(lib.cuDeviceGet(ct.byref(device), 0))
    check(lib.cuDriverGetVersion(ct.byref(version)))
    name = ct.create_string_buffer(256)
    check(lib.cuDeviceGetName(name, len(name), device))
    major, minor = ct.c_int(), ct.c_int()
    check(lib.cuDeviceGetAttribute(ct.byref(major), 75, device))  # COMPUTE_CAPABILITY_MAJOR
    check(lib.cuDeviceGetAttribute(ct.byref(minor), 76, device))  # COMPUTE_CAPABILITY_MINOR
    return name.value.decode("utf-8", "replace"), major.value * 10 + minor.value, version.value


def _cap(value):
    return f"{value // 10}.{value % 10}"


def _probe():
    if (HERE / "release.json").is_file() or not (SITE / "nvidia").is_dir():
        return _result(False, reason=CPU_ONLY, detail="可使用 CPU 识别，无需显卡驱动。")
    try:
        version, archs = _build_info(SITE)
        if not version or not (SITE / "paddle/base/libpaddle.pyd").is_file():
            return _result(False, reason="缺少 GPU 推理组件，请检查安装目录")
        for name in CUDA_FILES:
            if not (SITE / "nvidia" / name).is_file():
                return _result(False, reason=f"CUDA 组件不完整，缺少 {Path(name).name}")
    except (OSError, ValueError):
        return _result(False, reason="无法读取 GPU 运行组件，请检查安装目录")
    if os.environ.get("CUDA_VISIBLE_DEVICES", "0").strip() in ("", "-1"):
        return _result(False, reason="环境设置中已禁用 NVIDIA 显卡")
    try:
        name, arch, driver = _driver()
    except RuntimeError as exc:
        return _result(False, reason=str(exc))
    except (AttributeError, OSError):
        return _result(False, reason="未检测到 NVIDIA 显卡或驱动不可用",
                       detail="显卡识别需要支持 CUDA 的 NVIDIA 显卡和驱动。")
    detail = f"算力 {_cap(arch)}，驱动支持 CUDA {driver // 1000}.{driver % 1000 // 10}，内置 CUDA {version}。"
    if driver // 1000 < int(version.split(".")[0]):
        return _result(False, name, "NVIDIA 驱动版本过低，请更新驱动", detail)
    if archs and arch < min(archs):
        return _result(False, name, f"此显卡算力低于内置运行库的最低目标 {_cap(min(archs))}", detail)
    if arch not in archs:
        detail += "此架构未列为直接编译目标，需实际识别验证。"
    else:
        detail += "已通过设备初检，实际支持取决于模型运行结果。"
    return _result(True, name, detail=detail)


def probe():
    try:
        return _probe()
    except Exception:
        return _result(False, reason="无法完成显卡检测，请检查 NVIDIA 驱动和运行组件")


class GPUError(RuntimeError):
    """A failure with an already user-readable device explanation."""


def gpu_reason(error):
    """Keep raw Paddle traces (which may include local paths) out of UI status strings."""
    if isinstance(error, GPUError):
        return str(error)
    text = str(error).lower()
    if any(t in text for t in ("out of memory", "outofmemory", "resourceexhausted", "memory allocation", "alloc_failed")):
        return "显存不足，请释放显存或选择 CPU"
    if any(t in text for t in ("driver", "cuda error(35)", "cuda error 35")):
        return "显卡驱动不可用或版本过低，请检查 NVIDIA 驱动"
    if any(t in text for t in ("no kernel", "invalid device function", "not supported", "unsupported",
                                "not implemented", "unimplemented", "kernel not found", "sm_", "compute capability", "error(209)")):
        return "当前显卡架构或推理算子与运行库不兼容"
    if isinstance(error, (ImportError, OSError)) or any(t in text for t in ("dll", "cudnn", "cublas")):
        return "显卡推理组件无法加载，请检查 CUDA 组件和 NVIDIA 驱动"
    return "显卡推理未能完成，请检查驱动、模型和可用显存"


if __name__ == "__main__":
    result = probe()
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
