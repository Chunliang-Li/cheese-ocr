#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail
cd "$(dirname "$0")"
source ./check.sh
mkdir -p .build
dest="$PWD/.build/$appName.app"
[[ ! -e "$dest" && ! -L "$dest" ]] || fail "已存在同名应用。请保留当前结果，另取空目录解压源码再构建。"
work=$(mktemp -d "${TMPDIR:-/tmp}/CheeseBuild.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
export TMPDIR="$work/tmp" PYINSTALLER_CONFIG_DIR="$work/config" PIP_CONFIG_FILE=/dev/null
export MACOSX_DEPLOYMENT_TARGET=15.0 COPYFILE_DISABLE=1
app="$work/$appName.app"
dst="$app/Contents"
mkdir -p "$TMPDIR" "$work/cache" "$work/spec" "$work/AppIcon.iconset" "$dst/Helpers" "$dst/MacOS"
echo "1/5 · 创建隔离编译环境（只使用本地 wheel）"
"$python" -IB -m venv "$work/venv"
py="$work/venv/bin/python3"
"$py" -IB -c 'import importlib.metadata as m; assert int(m.version("setuptools").split(".")[0])>=42,"需原生 Python 3.11 自带的 setuptools"'
pip=("$py" -IB -m pip --isolated --disable-pip-version-check --no-cache-dir)
"${pip[@]}" install --no-index --no-deps --only-binary=:all: --require-hashes --no-compile --find-links "$PWD/Wheelhouse" -r Support/requirements-macos-arm64.txt
"${pip[@]}" check
"$py" -IB Support/cpu_worker.py --self-test
"$py" -IB -c 'import shutil,sys;shutil.copytree("Resources",sys.argv[1],ignore=shutil.ignore_patterns(".DS_Store","__pycache__"))' "$dst/Resources"
"$py" -IB Support/verify.py --notices "$dst/Resources/Licenses/Runtime"
cp Support/Info.plist "$dst/"
echo "2/5 · 编译独立 arm64 识别进程"
"$py" -IB -m PyInstaller --onefile --target-architecture arm64 --name cheese-cpu --noupx \
    --collect-binaries onnxruntime --collect-submodules rapidfuzz --exclude-module tkinter \
    --workpath "$work/freeze" --specpath "$work/spec" --distpath "$dst/Helpers" "$PWD/Support/cpu_worker.py"
codesign --force --sign - --timestamp=none "$dst/Helpers/cheese-cpu"
"$dst/Helpers/cheese-cpu" --self-test
"$py" -IB Tests/test_worker.py "$dst/Helpers/cheese-cpu"
echo "3/5 · 生成图标和原创示例，编译并测试本机版面组件"
for size in 16 32 128 256 512; do
    path="$work/AppIcon.iconset/icon_${size}x${size}"
    sips -z "$size" "$size" Support/AppIcon.png --out "$path.png" >/dev/null
    twice=$((size*2))
    sips -z "$twice" "$twice" Support/AppIcon.png --out "$path@2x.png" >/dev/null
done
swift -module-cache-path "$work/cache" Support/Icon.swift "$dst/Resources/AppIcon.icns" "$work/AppIcon.iconset"
flags=(-target arm64-apple-macos15.0 -swift-version 5 -parse-as-library -module-cache-path "$work/cache")
swiftc "${flags[@]}" Sources/Documents.swift Tests/Fixtures.swift -o "$work/fixtures"
"$work/fixtures" "$work/samples"
cp "$work/samples/language.pdf" "$dst/Resources/普通话与方言.pdf"
bash test-frontend.sh
PYTHON="$py" bash test-layout.sh
clang++ -arch arm64 -mmacosx-version-min=15.0 -std=c++17 -O2 -c Sources/LayoutBridge.cpp -o "$work/LayoutBridge.o"
if [[ ${sdk%%.*} -ge 26 ]]; then
    if swiftc "${flags[@]}" -import-objc-header Sources/LayoutBridge.h -D CHEESE_VISION -typecheck \
            Sources/LayoutVision.swift Support/LayoutVisionProbe.swift 2>.build/layout-vision.log; then
        flags+=(-D CHEESE_VISION)
        echo "已启用 macOS 26+ Vision 可选增强。"
    else
        echo "当前 SDK 的 Vision 探测失败，已保留本地分析，详见 .build/layout-vision.log。"
    fi
fi
echo "4/5 · 分别编译原生 GUI 和 CLI"
flags+=(-import-objc-header Sources/LayoutBridge.h -O -whole-module-optimization)
swiftc "${flags[@]}" -module-name CheeseOCR Sources/*.swift "$work/LayoutBridge.o" -lc++ -o "$dst/MacOS/CheeseOCR"
swiftc "${flags[@]}" -module-name CheeseCLI Sources/{CLI,Documents,Engine,Lines,Linguistics,Layout,LayoutVision,LayoutMarkdown,LayoutWord}.swift \
    Support/Headless.swift "$work/LayoutBridge.o" -lc++ -o "$dst/Helpers/cheese-cli"
echo "5/5 · 本地临时签名、架构及原生 CLI 冒烟测试"
codesign --force --sign - --timestamp=none "$dst/Helpers/cheese-cli"
codesign --force --sign - --timestamp=none "$app"
codesign --verify --deep --strict --verbose=2 "$app"
for bin in Helpers/cheese-cli Helpers/cheese-cpu MacOS/CheeseOCR; do
    lipo "$dst/$bin" -verify_arch arm64
done
"$dst/MacOS/CheeseOCR" --cli --mode line "$work/samples/line.png" > "$work/line.txt"
[[ -s "$work/line.txt" ]] || fail "CLI 合成行识别未返回文本。"
"$dst/MacOS/CheeseOCR" --cli --mode layout "$dst/Resources/LayoutSample.png" -o "$work/layout.json"
"$py" -IB -c 'import json,sys; p=json.load(open(sys.argv[1],encoding="utf-8"))["pages"][0]; assert p["lines"] and "cheeseocrV1.1" in p["layout"]["modelsUsed"]' "$work/layout.json"
ditto "$app" "$dest"
codesign --verify --deep --strict --verbose=2 "$dest"
echo "已在本机生成 ${dest}（ad hoc 临时签名，未公证）。"
