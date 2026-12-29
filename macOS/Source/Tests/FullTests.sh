#!/bin/bash
set -euo pipefail
sample="$(dirname "$0")/Samples"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
"$1" --cli --mode layout "$sample/wired.png" "$sample/wireless.png" -o "$out/result.json"
value() { plutil -extract "pages.$1.layout.$2" raw "$out/result.json"; }
for page in 0 1; do
    if [[ $page == 0 ]]; then kind=wired; wired=true; rows=10; cells=38
    else kind=wireless; wired=false; rows=9; cells=36; fi
    [[ "$(value "$page" modelsUsed.0)" == PP-DocLayout-L ]]
    [[ "$(value "$page" modelsUsed.1)" == PP-LCNet_x1_0_table_cls ]]
    [[ "$(value "$page" modelsUsed.2)" == "RT-DETR-L_${kind}_table_cell_det" ]]
    [[ "$(value "$page" modelsUsed.3)" == "SLANeXt_${kind}" ]]
    [[ "$(value "$page" modelTables.0.wired)" == "$wired" ]]
    [[ "$(value "$page" modelTables.0.applied)" == true ]]
    [[ "$(value "$page" modelTables.0.rows)" == "$rows" ]]
    [[ "$(value "$page" modelTables.0.cols)" == 4 ]]
    [[ "$(value "$page" modelTables.0.detectedCells)" == "$cells" ]]
    [[ "$(value "$page" modelTables.0.predictedCells)" == "$cells" ]]
    [[ "$(value "$page" blocks.2.cells)" == "$cells" ]]
done
[[ "$(value 0 blocks.2.cells.0.cs)" == 2 ]]
[[ "$(value 0 blocks.2.cells.1.cs)" == 2 ]]
"$1" --cli --mode layout "$sample/wired.png" -o "$out/table.md"
grep -q 'colspan="2"' "$out/table.md"
echo 'All six layout models and both table paths passed'
