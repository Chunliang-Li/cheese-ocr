"""Offline assembly from editable application files and the pinned GPU runtime. Python 3.11+."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import shutil

HERE = Path(__file__).resolve().parent
MANIFEST = "2ca96f2555948d8b7c8dc310a3c9225a29c3eeda31eeab1ce46c33fab3b7a074"
EXTERNAL = (
    "app/ppsv3-env/", "app/tables-experimental/",
    "app/ppsv3-tables/models/PP-DocLayout-L/", "app/ppsv3-tables/static_cpu/runtime/",
)
# Explicit source list: do not copy private output, caches or new user files by accident.
APP = (
    "app/API.cmd",
    "app/NOTICE-PyMuPDF.md",
    "app/OCR.cmd",
    "app/engine/LICENSE-PaddleOCR.txt",
    "app/engine/LICENSE-UNICODE.txt",
    "app/engine/LICENSE-upstream.txt",
    "app/engine/model.json",
    "app/engine/models/cls/inference.json",
    "app/engine/models/cls/inference.pdiparams",
    "app/engine/models/cls/inference.yml",
    "app/engine/models/det/inference.json",
    "app/engine/models/det/inference.pdiparams",
    "app/engine/models/det/inference.yml",
    "app/engine/ocr_common.py",
    "app/engine/page_front.py",
    "app/engine/ppocr.zip",
    "app/engine/predict10.py",
    "app/engine/rec.yml",
    "app/engine/recognize09.py",
    "app/engine/typeset09.py",
    "app/ocr.py",
    "app/ppsv3-tables/book_tools.py",
    "app/ppsv3-tables/device_info.py",
    "app/ppsv3-tables/gpu_backend.py",
    "app/ppsv3-tables/letter_forms.py",
    "app/ppsv3-tables/local_api.py",
    "app/ppsv3-tables/local_recognizer.py",
    "app/ppsv3-tables/markdown_rows.py",
    "app/ppsv3-tables/models/cheese-ocr-V1/dict.txt",
    "app/ppsv3-tables/models/cheese-ocr-V1/cheese-ocr-V1.pdparams",
    "app/ppsv3-tables/models/cheese-ocr-V1/model.json",
    "app/ppsv3-tables/offline.py",
    "app/ppsv3-tables/pdf_document.py",
    "app/ppsv3-tables/pdf_pipeline.py",
    "app/ppsv3-tables/release.json",
    "app/ppsv3-tables/runtime_temporal.py",
    "app/ppsv3-tables/static_backend.py",
    "app/ppsv3-tables/static_cpu/assets.json",
    "app/ppsv3-tables/static_cpu/cls.onnx",
    "app/ppsv3-tables/static_cpu/det.onnx",
    "app/ppsv3-tables/static_cpu/rec.onnx",
    "app/ppsv3-tables/static_front.py",
    "app/ppsv3-tables/static_gpu/inference.json",
    "app/ppsv3-tables/static_gpu/inference.pdiparams",
    "app/ppsv3-tables/static_gpu/verified.json",
    "app/ppsv3-tables/studio_worker.py",
    "app/ppsv3-tables/symbol_codes.py",
    "app/本机API.md",
)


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
    parser = argparse.ArgumentParser(description="离线准备开发运行目录，不启动程序、不访问网络。")
    parser.add_argument("--runtime", type=Path, default=HERE.parent / "GPU", help="完整 GPU 程序目录，不是其 app 子目录")
    parser.add_argument("--out", default="run", help="源码旁新建的目录名：run 或 run-英文数字，例如 run-2")
    parser.add_argument("--exe", type=Path, help="可选：自行编译的 cheese-ocr.exe")
    args = parser.parse_args()
    if not re.fullmatch(r"run(?:-[a-zA-Z0-9_-]+)?", args.out):
        parser.error("--out 只接受 run 或 run- 后接英文字母、数字、短横线或下划线")
    out = HERE / args.out
    if out.exists() or out.resolve() != out or out.is_symlink():
        parser.error(f"目录已存在或指向别处，未覆盖：{out}")
    runtime = args.runtime.resolve(strict=True)
    if not runtime.is_dir() or runtime == HERE:
        parser.error("请指定随附的 GPU 程序目录")
    blob = require_file(HERE, "runtime-files.json").read_bytes()
    if hashlib.sha256(blob).hexdigest() != MANIFEST:
        parser.error("运行库清单内容或换行已改变，请使用本版原件")
    external = json.loads(blob)
    if len(external) != 332 or any(not n.startswith(EXTERNAL) for n in external):
        parser.error("不是本版运行文件清单")
    names = [*APP, *external]
    if len({n.casefold() for n in names}) != len(names):
        parser.error("文件清单包含重复项")
    for n in names:
        if not n.startswith("app/") or any(p in ("", ".", "..") for p in n.split("/")) or ":" in n or chr(92) in n:
            parser.error(f"无效路径：{n}")
    jobs = [(require_file(HERE, n), n, None) for n in APP]
    for n, expected in external.items():
        src = require_file(runtime, n)
        if src.stat().st_size != expected[0]:
            parser.error(f"运行材料长度不符：{n}")
        jobs.append((src, n, expected))
    if args.exe is not None:
        exe = args.exe.resolve(strict=True)
        if not exe.is_file() or exe.name.lower() != "cheese-ocr.exe":
            parser.error("--exe 需要自行编译的 cheese-ocr.exe")
        jobs.append((exe, "cheese-ocr.exe", None))
    if shutil.disk_usage(HERE).free < sum(src.stat().st_size for src, _, _ in jobs) + 128 * 1024**2:
        parser.error("空间不足，建议至少预留 5 GiB")
    out.mkdir()
    for src, name, expected in jobs:
        copy(src, out / name, expected)
    print(f"已在 {out} 准备 {len(jobs)} 个文件，核对了 {len(external)} 个外部组件。未启动应用。")


if __name__ == "__main__":
    main()
