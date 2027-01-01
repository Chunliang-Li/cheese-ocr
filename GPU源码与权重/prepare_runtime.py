"""Offline assembly using matching release libraries, Python 3.11+. No downloading or execution."""
from pathlib import Path
import argparse, hashlib, json, os, re, shutil

HERE = Path(__file__).resolve().parent
PINS = {"CPU":"56c3f0371980e638d90d7edb39629550c16d96a17024c7eea588fe0ef54faf14","GPU":"590d2c5168d838de2c33ac3f2005cd15caa33c4e71d541512807b75d30298bc2"}
EXTERNAL = ("app/ppsv3-env/", "app/ppsv3-tables/static_cpu/runtime/",
            "gpu-runtime/onnxruntime/", "gpu-runtime/onnxruntime_gpu-", "gpu-runtime/nvidia/")


def require_file(base, name):
    file = base / name
    if not file.is_file() or file.resolve() != file or not file.is_relative_to(base):
        raise ValueError(f"文件缺失或路径不符合要求：{file}")
    return file


def copy(src, dest, expected=None):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as reader, dest.open("xb") as writer:
        shutil.copyfileobj(reader, writer, 2 * 1024 * 1024)
    if expected is not None:
        with dest.open("rb") as f:
            actual = [dest.stat().st_size, hashlib.file_digest(f, "sha256").hexdigest()]
        if actual != expected:
            raise ValueError(f"运行材料校验失败，请勿使用本次生成的目录：{src}")


def main():
    p = argparse.ArgumentParser(description="按 v1.2.0 固定清单构建独立运行目录；默认仅使用同级 GPU 包。")
    p.add_argument("--variant", choices=PINS, default="GPU")
    p.add_argument("--runtime", type=Path, help="相同版本的完整运行目录，不能只指定其中的 app")
    p.add_argument("--out", default="run", help="源码旁未占用的 run 或 run-英文数字目录")
    p.add_argument("--exe", type=Path, help="另选自行编译的 cheese-ocr.exe")
    p.add_argument("--check", action="store_true", help="只校验全部输入，不创建目录")
    args = p.parse_args()
    if not re.fullmatch(r"run(?:-[a-zA-Z0-9_-]+)?", args.out):
        p.error("目标必须为 run 或以 run- 开头的单个目录名")
    runtime = (args.runtime or HERE.parent / args.variant).resolve(strict=True)
    target = HERE / args.out
    if not runtime.is_dir() or runtime == HERE or target.resolve() != target or os.path.lexists(target):
        p.error("运行库或新建目录位置不合规，不会覆盖既有项目")
    spec = require_file(HERE, f"variants/{args.variant}/files.json").read_bytes()
    if hashlib.sha256(spec).hexdigest() != PINS[args.variant]:
        p.error("请使用本版未修改的运行文件清单，包括原始换行符")
    jobs = []
    for name, stamp in json.loads(spec).items():
        if name == "程序文件SHA256.txt":
            continue
        if ":" in name or chr(92) in name or any(k in ("", ".", "..") for k in name.split("/")):
            p.error("无效相对路径")
        if name == "cheese-ocr.exe" and args.exe:
            src = args.exe.resolve(strict=True)
            if src.name.lower() != name or not src.is_file():
                p.error("--exe 需要自行编译的 cheese-ocr.exe")
            stamp = None
        elif name == "app/ppsv3-tables/release.json" and args.variant == "GPU":
            src = require_file(HERE, "variants/GPU/release.json")
        elif name.startswith(EXTERNAL) or name in ("使用教程.html", "使用说明.md", "cheese-ocr.exe", "cheese-ocr-Windows-Setup.exe"):
            src = require_file(runtime, name)
        else:
            src = require_file(HERE, name)
            if name.endswith(".py") and name.startswith(("app/", "overlay/")):
                stamp = None  # The developer may edit these files. Runtime pins still apply.
        if stamp is not None:
            with src.open("rb") as f:
                if stamp != [src.stat().st_size, hashlib.file_digest(f, "sha256").hexdigest()]:
                    p.error("运行材料版本不符：" + name)
        jobs.append((src, name, stamp))
    if args.check:
        print(args.variant, "已校验装配来源，允许修改的开发源码只核对存在性：", len(jobs))
        return
    if shutil.disk_usage(HERE).free < sum(x.stat().st_size for x, _, _ in jobs) + 128 * 1024**2:
        p.error("可用空间不足")
    target.mkdir()
    for src, name, stamp in jobs:
        copy(src, target / name, stamp)
    print("已生成独立开发目录；未启动程序：", target)


if __name__ == "__main__":
    main()
