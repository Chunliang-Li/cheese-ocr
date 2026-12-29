#!/bin/bash
# Optional portable entry point. No global toolchain or shell settings are changed.
set -euo pipefail
cd "$(dirname "$0")"
if [[ $(uname -m) != arm64 ]]; then echo "请在 Apple 芯片 Mac 上用原生终端构建。" >&2; exit 1; fi
if ! default=$(xcrun --sdk macosx --show-sdk-path); then
  echo "请先安装 Xcode 或 Command Line Tools。" >&2; exit 1
fi
if [[ ! -d cheese-ocr-v1.1.0-macOS-arm64.app && ! -d cheese-ocr-v1.0.0-macOS-arm64-preview.2.app && ! -f "../CheeseOCR-v1.0.0-preview.2-macOS-arm64.zip" && ! -f "../CheeseOCR-Mac-1.2.0-arm64.zip" && ! -f Source/Resources/Models/Layout/PP-DocLayout-L.onnx ]]; then
  echo "建议把同版 Release 解压出的原名 .app 放在本脚本旁。构建脚本也支持原版模型包。" >&2
fi
probe=$(mktemp -d "${TMPDIR:-/tmp}/CheeseProbe.XXXXXXXX")
trap 'rm -rf "$probe"' EXIT
cat >"$probe/Probe.swift" <<'SWIFT'
import SwiftUI
struct Probe: View {
    @State private var active = false
    var body: some View { Text(active ? "Y" : "N") }
}
SWIFT
# Prefer the selected toolchain. Some CLT installations lack SwiftUI macros.
candidates=("${SDKROOT:-$default}" "$default" "$(dirname "$default")"/MacOSX[0-9]*.sdk)
for sdk in "${candidates[@]}"; do
  [[ -d "$sdk" ]] || continue
  if SDKROOT="$sdk" swiftc -sdk "$sdk" -target arm64-apple-macos13.4 -swift-version 5 -typecheck "$probe/Probe.swift" >"$probe/log" 2>&1; then
    export SDKROOT="$sdk"
    echo "SDK: $(basename "$sdk")"
    bash Source/build.sh
    exit 0
  fi
done
cat "$probe/log" >&2
echo "没有通过 SwiftUI 检查的 SDK。请检查 Xcode 及命令行工具，或指定可用的 SDKROOT。" >&2
exit 1
