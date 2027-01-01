#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
appName="cheese-ocr-v1.2.0-macOS-arm64"
fail() { printf "错误：%s\n" "$*" >&2; exit 1; }
[[ $(uname -s) == Darwin && $(uname -m) == arm64 ]] || fail "请在 Apple 芯片 Mac 上以原生模式执行（不要使用 Rosetta）。"
[[ $(sw_vers -productVersion | cut -d. -f1) -ge 15 ]] || fail "本版 OpenCV 要求 macOS 15+。"
for tool in xcrun swiftc swift clang++ codesign plutil lipo sips ditto unzip shasum; do
    command -v "$tool" >/dev/null || fail "缺少 ${tool}，请先安装 Xcode Command Line Tools。"
done
xcrun --sdk macosx --find swiftc >/dev/null || fail "缺少 Apple Swift 编译器。"
sdk=$(xcrun --sdk macosx --show-sdk-version)
[[ ${sdk%%.*} -ge 15 ]] || fail "需要 macOS 15 以上 SDK。"
python=${PYTHON:-python3.11}
if [[ -z ${PYTHON:-} && -x /Library/Frameworks/Python.framework/Versions/3.11/bin/python3.11 ]]; then
    python=/Library/Frameworks/Python.framework/Versions/3.11/bin/python3.11
fi
command -v "$python" >/dev/null || fail "未找到原生 CPython 3.11；请安装 python.org macOS universal2 版或设置 PYTHON。"
"$python" -IB Support/verify.py --host
plutil -lint Support/Info.plist
echo "预检通过：macOS SDK ${sdk}；应用 1.2.0 (8)，引擎 1.2.0，模型 cheeseocrV1.1。"
