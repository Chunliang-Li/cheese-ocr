#!/bin/bash
# End-to-end checks on bundled models. Uses only the image as input.
set -euo pipefail
exe="$1"
sample="$(dirname "$0")/LayoutSample.png"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
"$exe" --cli --mode layout "$sample" "$2/columns.png" -o "$out/blocks.json"
value() { plutil -extract "$1" raw "$out/blocks.json"; }
[[ "$(value pages.0.layout.blocks.0.hidden)" == true ]]
[[ "$(value pages.0.layout.blocks.1.kind)" == title ]]
[[ "$(value pages.0.layout.blocks.13.kind)" == table ]]
[[ "$(value pages.0.layout.blocks.13.cells)" == 20 ]]
[[ "$(value pages.0.layout.blocks.13.cells.15.text)" == "[214]" ]]
[[ "$(value pages.0.layout.blocks.14.kind)" == figure ]]
[[ "$(value pages.0.layout.blocks.15.kind)" == caption ]]
[[ "$(value pages.0.layout.blocks.16.kind)" == footnote ]]
[[ "$(value pages.0.layout.blocks.17.hidden)" == true ]]
value pages.1.text > "$out/columns.txt"
awk '/声母辨音/{a=NR} /圈出来/{b=NR} /声调辨音/{c=NR} END {exit !(a>0 && b>a && c>b)}' "$out/columns.txt"
"$exe" --cli --mode layout --keep-margins -o "$out/检查.md" "$sample"
grep -q '语音实验记录' "$out/检查.md"
grep -q '^# 音节的声韵调标注' "$out/检查.md"
grep -q '^| 骂 |' "$out/检查.md"
grep -q '38' "$out/检查.md"
test -s "$out"/cheese-images-*/p1-fig1.png
"$exe" --cli --mode layout -o "$out/searchable.pdf" "$sample"
"$exe" --cli --mode extract "$out/searchable.pdf" > "$out/layer.txt"
grep -q '音节的声韵调标注' "$out/layer.txt"
echo 'Layout CLI tests passed'
