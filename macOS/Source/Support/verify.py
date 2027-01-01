#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Offline checks; no dependency imports until the source and wheel hashes match."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import plistlib
import sys
import sysconfig
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SUPPORT = ROOT / "Support"
WHEELS = ROOT / "Wheelhouse"
MODELS = ROOT / "Resources" / "Models"
BLOCKED = {".pyd", ".dll", ".bat", ".exe", ".cmd", ".msi", ".pyc"}


def require(ok, message):
    if not ok:
        raise SystemExit("检查失败：" + str(message))


def digest(path):
    require(path.is_file() and not path.is_symlink(), path.name)
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check_sums(directory, sums):
    known = set()
    for line in sums.read_text(encoding="utf-8").splitlines():
        sha, name = line.split("  ", 1)
        path = directory / name
        require(path.resolve().is_relative_to(directory) and path.suffix.lower() not in BLOCKED, name)
        require(name not in known and digest(path) == sha, name)
        known.add(name)
    return known


def payload():
    require(sys.version_info >= (3, 11), "请使用 CPython 3.11")
    release = plistlib.loads((SUPPORT / "Info.plist").read_bytes())
    require(release["CFBundleVersion"] == "8" and release["CFBundleShortVersionString"] == "1.2.0"
            and release["LSMinimumSystemVersion"] == "15.0", "应用版本或系统要求")
    versions = json.loads((ROOT / "Resources/component-versions.json").read_bytes())
    require(versions == {"engine": "1.2.0", "layout": "1.2.0", "model": "1.1.0"}, "组件版本")
    sources = check_sums(ROOT, SUPPORT / "SHA256SUMS")
    model_files = check_sums(MODELS, MODELS / "SHA256SUMS")
    require(len(model_files) == 73 and len([n for n in model_files if n.endswith(".onnx")]) == 21, "识别组件数量")
    for directory in ("Sources", "Support", "Resources", "Tests", "Wheelhouse"):
        for p in (ROOT / directory).rglob("*"):
            require(not p.is_symlink(), p.name)
            if p.is_file() and p.name != ".DS_Store" and p != SUPPORT / "SHA256SUMS":
                require(p.relative_to(ROOT).as_posix() in sources, "目录有额外文件：" + p.name)
    entries = json.loads((SUPPORT / "wheels.json").read_bytes())
    lock = (SUPPORT / "requirements-macos-arm64.txt").read_text(encoding="utf-8").splitlines()
    require(len(entries) == len(lock) == 13, "离线 wheel 数量")
    for entry in entries:
        name = entry["filename"]
        path = WHEELS / name
        require(path.name == name and name.endswith(("arm64.whl", "universal2.whl", "none-any.whl")), name)
        require(digest(path) == entry["sha256"], name)
        require("{name}=={version} --hash=sha256:{sha256}".format(**entry) in lock, name)
        with zipfile.ZipFile(path) as wheel:
            require(wheel.testzip() is None, name)
            for member in wheel.namelist():
                # The exact PyPI NumPy 2.3.5 wheel includes this single CPython 3.11 file.
                vendor_cache = (entry["name"] == "numpy" and
                                member == "numpy/distutils/__pycache__/conv_template.cpython-311.pyc")
                require(vendor_cache or Path(member).suffix.lower() not in BLOCKED, member)
    print(f"校验完成：源码和资源 {len(sources)} 项，CPU 目录 {len(model_files)} 项，离线 wheel {len(entries)} 份。")
    return entries


def check_host():
    require(sys.platform == "darwin" and platform.machine() == "arm64", "需原生运行的 Apple 芯片 Mac，不支持 Rosetta")
    require(int(platform.mac_ver()[0].split(".")[0]) >= 15, "OpenCV 要求 macOS 15 或更高版本")
    require(sys.version_info[:2] == (3, 11) and sys.implementation.name == "cpython", "请使用原生 CPython 3.11")
    import venv, ensurepip
    print("构建主机：macOS", platform.mac_ver()[0], "arm64 | Python", platform.python_version(), "| ensurepip", ensurepip.version())


def notices(entries, out):
    out.mkdir(parents=True, exist_ok=False)
    for entry in entries:
        key = entry["name"]
        require(importlib.metadata.version(key) == entry["version"], key + " 已安装版本")
        count = 0
        with zipfile.ZipFile(WHEELS / entry["filename"]) as wheel:
            for member in wheel.namelist():
                leaf = Path(member).name.lower()
                if member.endswith("/") or not leaf.startswith(("license", "copying", "thirdpartynotices", "privacy.md", "notice")):
                    continue
                if not leaf.endswith((".txt", ".md", ".apache", ".bsd")) and "." in leaf:
                    continue
                count += 1
                (out / f"{key}-{count}-{Path(member).name}.txt").write_bytes(wheel.read(member))
        require(count > 0, key + " 许可未找到")
    license = Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"
    require(license.is_file(), "无法获取本次构建的 CPython 许可，请使用 python.org 的完整 3.11 安装包")
    (out / "CPython-LICENSE.txt").write_bytes(license.read_bytes())
    (out / "wheels.json").write_bytes((SUPPORT / "wheels.json").read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", action="store_true", help="确认原生 macOS、Python 和系统最低版本")
    parser.add_argument("--notices", type=Path, help="从本地包导出许可到未存在的目录")
    args = parser.parse_args()
    if args.host:
        check_host()
    entries = payload()
    if args.notices:
        notices(entries, args.notices)
