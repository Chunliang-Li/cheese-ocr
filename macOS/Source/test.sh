#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail
cd "$(dirname "$0")"
source ./check.sh
app="$PWD/.build/$appName.app"
exe="$app/Contents/MacOS/CheeseOCR"
[[ -x "$exe" ]] || fail "请先运行 bash build.sh。"
codesign --verify --deep --strict --verbose=2 "$app"
"$app/Contents/Helpers/cheese-cpu" --self-test
work=$(mktemp -d "${TMPDIR:-/tmp}/CheeseTests.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
flags=(-target arm64-apple-macos15.0 -swift-version 5 -parse-as-library -module-cache-path "$work/cache")
for test in Document Line Linguistics; do
    src=${test}s
    if [[ $test == Linguistics ]]; then src=Linguistics; fi
    swiftc "${flags[@]}" "Sources/$src.swift" "Tests/${test}Tests.swift" -o "$work/$test"
    "$work/$test"
done
swiftc "${flags[@]}" Sources/Documents.swift Tests/Fixtures.swift -o "$work/fixtures"
"$work/fixtures" "$work/samples"
bash Tests/CLITests.sh "$exe" "$work/samples"
"$exe" --cli --mode layout -o "$work/排版.docx" Resources/LayoutSample.png
unzip -tq "$work/排版.docx"
"$exe" --cli --mode layout -o "$work/排版.json" Resources/LayoutSample.png
"$python" -IB -c 'import json,sys; p=json.load(open(sys.argv[1],encoding="utf-8"))["pages"][0]; plan=p["layout"];assert p["lines"] and "cheeseocrV1.1" in plan["modelsUsed"] and any(b["kind"]=="table" for b in plan["blocks"])' "$work/排版.json"
echo "应用和 CLI 复测完成。请再用 GUI 核对新旧文档、导出、取消和重启。"
