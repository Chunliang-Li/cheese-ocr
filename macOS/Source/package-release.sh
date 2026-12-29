#!/bin/bash
# SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
set -euo pipefail
cd "$(dirname "$0")"
name="cheese-ocr-v1.1.0-macOS-arm64"
app=".build/$name.app"
info="$app/Contents/Info.plist"
[[ -x "$app/Contents/MacOS/CheeseOCR" && -x "$app/Contents/Helpers/cheese-cli" && -f "$info" ]] || { echo "请先用 bash build.sh 编译应用。" >&2; exit 1; }
check_key() {
    local actual
    actual=$(/usr/libexec/PlistBuddy -c "Print :$1" "$info")
    [[ "$actual" = "$2" ]] || { echo "应用的 $1 与交付版本不一致。" >&2; exit 1; }
}
check_key CFBundleName cheese-ocr
check_key CFBundleDisplayName "cheese-ocr v1.1.0"
check_key CFBundleShortVersionString 1.1.0
check_key CFBundleVersion 6
check_key CFBundleIdentifier org.cheeseocr.mac.community.full
for file in MacOS/CheeseOCR Helpers/cheese-cli Frameworks/libonnxruntime.1.23.2.dylib; do
    /usr/bin/lipo "$app/Contents/$file" -verify_arch arm64
done
for file in LICENSE Cheese-model-LICENSE.txt ONNXRuntime-LICENSE.txt 软件许可.txt 授权范围与第三方说明.md; do
    /usr/bin/cmp "Resources/Licenses/$file" "$app/Contents/Resources/Licenses/$file"
done
/usr/bin/cmp LICENSE "$app/Contents/Resources/Licenses/软件许可.txt"
/usr/bin/cmp Resources/component-versions.json "$app/Contents/Resources/component-versions.json"
/usr/bin/codesign --verify --deep --strict --verbose=2 "$app"
out=$(mktemp -d ".build/交付.XXXXXXXX")
/usr/bin/ditto -c -k --sequesterRsrc --keepParent "$app" "$out/$name.zip"
(
    cd "$out"
    /usr/bin/unzip -tq "$name.zip"
    /usr/bin/shasum -a 256 "$name.zip" > "$name.zip.sha256"
    /usr/bin/shasum -a 256 -c "$name.zip.sha256"
)
echo "已生成应用压缩包和 SHA-256：$PWD/$out"
echo "本脚本只做本地校验与封装，不代表已通过 Apple 公证。"
/usr/bin/open -R "$out/$name.zip"
