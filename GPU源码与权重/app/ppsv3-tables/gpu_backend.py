"""Pinned, FP32 GPU line reader and fast text frontend for cheese-ocr-V1."""
from pathlib import Path
import json
import os

import cv2
import numpy as np

from device_info import GPUError, gpu_reason
from local_recognizer import DEFAULT, DICT19, ENGINE, WEIGHT, engine, selected_config
from static_backend import CharSet, SOURCE, StaticLineReader, StaticTextRunner

ASSETS = Path(__file__).resolve().parent / "static_gpu"
PIN = "02b51c78b086e05419309a0c76c6b9f5d6d27d4cd81688a890e4c91d01bb61d1"


def _verify():
    # selected_config pins the checkpoint, training dictionary, code and both front models.
    config = selected_config(DEFAULT, 1)
    cs = CharSet.from_file(config["dictionary_path"], True)
    if config["files"][WEIGHT] != SOURCE or cs.sha256 != DICT19 or cs.num_classes != 19650:
        raise GPUError("显卡模型与原始权重或字典不一致")
    manifest = ASSETS / "verified.json"
    if engine.digest(manifest) != PIN:
        raise GPUError("显卡识别图清单校验失败")
    proof = json.loads(manifest.read_bytes())
    if (proof["source"] != SOURCE or proof["dictionary"] != cs.sha256 or
            proof["tokens"] != cs.num_classes or proof["tensors"] != 342 or proof["extra"] != 1):
        raise GPUError("显卡识别图与原始权重不匹配")
    for name in ("inference.json", "inference.pdiparams"):
        if engine.digest(ASSETS / name) != proof["files"][name]:
            raise GPUError(f"显卡识别图校验失败：{name}")
        for net in ("det", "cls"):
            if f"models/{net}/{name}" not in config["files"]:
                raise GPUError("检测或方向模型不在原始校验清单中")
    return cs, proof["files"]


def _folder(path):
    # Paddle 3.4 on Windows can treat non-ASCII PIR filenames as empty JSON.
    if os.name == "nt" and not str(path).isascii():
        alias = path.relative_to(ENGINE.parent)
        if not str(alias).isascii() or not alias.is_dir() or not alias.samefile(path):
            raise GPUError("无法定位显卡模型，请从程序入口启动")
        return alias
    return path


def _predictor(pi, path, level):
    folder = _folder(path)
    cfg = pi.Config(str(folder / "inference.json"), str(folder / "inference.pdiparams"))
    cfg.exp_disable_mixed_precision_ops({"feed", "fetch"})
    cfg.disable_mkldnn()
    cfg.enable_use_gpu(100, 0, pi.PrecisionType.Float32)
    cfg.enable_new_ir(True)
    cfg.enable_new_executor()
    cfg.set_optimization_level(level)
    cfg.enable_memory_optim()
    cfg.disable_glog_info()
    if not cfg.use_gpu() or cfg.gpu_device_id() != 0:
        raise GPUError("推理运行库未能启用 NVIDIA 显卡")
    model = pi.create_predictor(cfg)
    inp, = model.get_input_names()
    out, = model.get_output_names()
    feed = model.get_input_handle(inp)
    result = model.get_output_handle(out)

    def infer(x):
        try:
            feed.reshape(list(x.shape))
            feed.copy_from_cpu(np.ascontiguousarray(x, dtype=np.float32))
            if model.run() is False:
                raise GPUError("显卡推理未能完成")
            values = result.copy_to_cpu()
        except GPUError:
            raise
        except Exception as exc:
            raise GPUError(gpu_reason(exc)) from exc
        if level == 0:
            if (values.shape != (len(x), x.shape[-1] // 8) or values.dtype.kind not in "iu"
                    or values.min() < 0 or values.max() >= 19650):
                raise GPUError("显卡返回了无效的字符编号")
        return values

    return infer


def gpu_models(*, frontend=False):
    """Only construct the static reader when PP-Structure supplies the page frontend."""
    cv2.setNumThreads(1)
    try:
        cs, graphs = _verify()
    except (OSError, ValueError, KeyError) as exc:
        raise GPUError("显卡模型或字典缺失或校验失败，请检查安装目录") from exc
    import paddle as pd
    import paddle.inference as pi
    if not pd.is_compiled_with_cuda() or pd.device.cuda.device_count() < 1:
        raise GPUError("推理运行库未找到可用的 NVIDIA CUDA 显卡")
    if pd.__version__ != "3.4.0":
        raise GPUError("显卡运行库与识别图版本不匹配")
    pd.set_device("gpu:0")
    if pd.get_device() != "gpu:0":
        raise GPUError("推理运行库未能选择指定的显卡")
    det = cls = None
    if frontend:
        det = _predictor(pi, ENGINE / "models/det", 3)
        cls = _predictor(pi, ENGINE / "models/cls", 3)
    # Keep level 0: a higher optimization level changed punctuation on book pages.
    read = _predictor(pi, ASSETS, 0)
    cfg = dict(profile=DEFAULT, files={WEIGHT: SOURCE}, dictionary=DICT19,
               num_classes=cs.num_classes, views=1, mode="single", device="gpu:0",
               backend="paddle-static-fp32", line_input="gray3", graphs=graphs)
    # Unsupported kernels may only be detected when running the model.
    if frontend:
        boxes = det(np.zeros((1, 3, 128, 128), np.float32))
        angles = cls(np.zeros((1, 3, 80, 160), np.float32))
        if (boxes.shape != (1, 1, 128, 128) or angles.shape != (1, 2)
                or not np.isfinite(boxes).all() or not np.isfinite(angles).all()):
            raise GPUError("显卡检测或方向推理校验失败")
    read(np.zeros((1, 3, 48, 320), np.float32))
    return StaticLineReader(cs, read, cfg), det, cls


class GPUTextRunner(StaticTextRunner):
    def __init__(self):
        super().__init__(gpu_models(frontend=True))
