#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail
cd "$(dirname "$0")"
source ./check.sh
app="$PWD/.build/$appName.app"
contents="$app/Contents"
[[ -x "$contents/MacOS/CheeseOCR" ]] || fail "请先用 bash build.sh 编译。"
cmp Support/Info.plist "$contents/Info.plist"
cmp Resources/component-versions.json "$contents/Resources/component-versions.json"
cmp Resources/Models/SHA256SUMS "$contents/Resources/Models/SHA256SUMS"
cmp Resources/Licenses/Mac-说明.md "$contents/Resources/Licenses/Mac-说明.md"
[[ -f "$contents/Resources/Licenses/Runtime/CPython-LICENSE.txt" ]] || fail "缺少运行库许可。"
for bin in Helpers/cheese-cli Helpers/cheese-cpu MacOS/CheeseOCR; do
    lipo "$contents/$bin" -verify_arch arm64
    codesign --verify --strict "$contents/$bin"
done
codesign --verify --deep --strict --verbose=2 "$app"
"$contents/Helpers/cheese-cpu" --self-test
out=$(mktemp -d "$PWD/.build/release.XXXXXXXX")
ditto -c -k --sequesterRsrc --keepParent "$app" "$out/$appName.zip"
verify=$(mktemp -d "${TMPDIR:-/tmp}/CheeseVerify.XXXXXXXX")
trap 'rm -rf "$verify"' EXIT
(
    cd "$out"
    unzip -tq "$appName.zip"
    ditto -x -k "$appName.zip" "$verify"
    codesign --verify --deep --strict --verbose=2 "$verify/$appName.app"
    "$verify/$appName.app/Contents/Helpers/cheese-cpu" --self-test
    shasum -a 256 "$appName.zip" > "$appName.zip.sha256"
    shasum -a 256 -c "$appName.zip.sha256"
)
echo "已本地校验并封装：${out}。此操作不联网、不公证、不上传。"
