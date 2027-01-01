"""GPU-only inference owner. One private child per active OCR engine, never a network listener."""
import ctypes
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from device69 import ASSETS, DLLS, ENCODER, GRAPHS, NVIDIA, RUNTIME, STAIR, verify

CUDA = "CUDAExecutionProvider"
OPTIONS = {
    "device_id": 0, "arena_extend_strategy": "kSameAsRequested",
    "cudnn_conv_algo_search": "HEURISTIC", "do_copy_in_default_stream": 1,
    "use_tf32": 0, "cudnn_conv_use_max_workspace": 0,
}


def runtime():
    verify(full=True)
    paths = list(dict.fromkeys(str(NVIDIA / group / "bin") for group, _ in DLLS))
    # cuDNN loads sub-libraries lazily; add_dll_directory alone is insufficient on Windows.
    os.environ["PATH"] = os.pathsep.join(paths + [os.environ.get("PATH", "")])
    handles = [os.add_dll_directory(p) for p in paths]
    handles += [ctypes.WinDLL(str(NVIDIA / group / "bin" / lib)) for group, lib in DLLS]
    sys.path[:0] = [str(RUNTIME), str(ASSETS / "runtime")]
    import onnxruntime as ort
    if (ort.__version__ != "1.26.0" or not Path(ort.__file__).resolve().is_relative_to(RUNTIME)
            or CUDA not in ort.get_available_providers()):
        raise RuntimeError("没有加载配套的 CUDA 推理组件")
    global _mem_info
    runtime_dll = next(h for h in handles if getattr(h, "_name", "").endswith("cudart64_12.dll"))
    _mem_info = runtime_dll.cudaMemGetInfo
    _mem_info.argtypes = [ctypes.POINTER(ctypes.c_size_t)] * 2
    _mem_info.restype = ctypes.c_int
    return ort, handles


def free_mib():
    free, total = ctypes.c_size_t(), ctypes.c_size_t()
    if _mem_info(ctypes.byref(free), ctypes.byref(total)) != 0:
        return None
    return free.value // (1024**2)


def sessions(ort, profile=None):
    from width71 import Encoder
    result = {}
    for key, (name, _) in GRAPHS.items():
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = 2
        opt.inter_op_num_threads = 1
        opt.add_session_config_entry("session.intra_op.allow_spinning", "0")
        opt.enable_mem_pattern = False
        opt.log_severity_level = 3
        if profile is not None:
            opt.enable_profiling = True
            opt.profile_file_prefix = str(profile / key)
        # Limits apply to each arena, not the driver/context or the whole card.
        mb = {"det": 1152, "rec": 1280, "stair": 768, "cls": 192}[key]
        cuda = dict(OPTIONS, gpu_mem_limit=mb * 1024**2)
        graph = {"rec": ENCODER, "stair": STAIR}.get(key, ASSETS / name)
        sess = ort.InferenceSession(str(graph), sess_options=opt,
                                    providers=[(CUDA, cuda), "CPUExecutionProvider"])
        if sess.get_providers()[0] != CUDA or sess.get_provider_options()[CUDA].get("use_tf32") != "0":
            raise RuntimeError("显卡未启用或 FP32 设置未生效")
        sess.disable_fallback()
        result[key] = (sess, sess.get_inputs()[0].name)
    result["rec"] = Encoder(result["rec"], result.pop("stair"), free_mib)
    return result


def predict(model, key, x):
    if key == "rec":
        return model.run(x)
    sess, name = model
    return sess.run(None, {name: x})


def main():
    # Isolate the protocol from native libraries that print to stdout.
    output = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    ort, handles = runtime()
    from tensor69 import receive, send
    models = sessions(ort)
    send(output, "ready", [])
    while True:
        try:
            key, (x,) = receive(sys.stdin.buffer)
        except EOFError:
            break
        send(output, key, predict(models[key], key, x))
    models.clear()
    output.close()


if __name__ == "__main__":
    main()
