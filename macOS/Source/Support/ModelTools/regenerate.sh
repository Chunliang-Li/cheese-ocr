#!/bin/bash
# Optional conversion for developers. Run in a clean copy of Source with the
# Python environment described in README.md. Does not change existing weights.
set -euo pipefail
cd "$(dirname "$0")/../.."
tools=Support/ModelTools
out=Resources/Models/Layout
mkdir -p "$out"
for file in "$out"/*.onnx; do
    if [[ -f "$file" ]]; then echo "Existing models in $out. Use a clean copy of Source." >&2; exit 1; fi
done
root="$(mktemp -d)"
trap 'rm -rf "$root"' EXIT
python3 "$tools/fetch_models.py" --output "$root/originals"
mkdir -p "$root/converted"
for dir in "$tools/Configs"/*; do
    name="$(basename "$dir")"
    cmp "$dir/inference.yml" "$root/originals/$name/inference.yml"
    python3 "$tools/export_one.py" "$root/originals/$name" "$root/export.onnx"
    case "$name" in
        SLANeXt_*) python3 "$tools/fix_loop.py" "$root/export.onnx" "$root/converted/$name.onnx" ;;
        *) mv "$root/export.onnx" "$root/converted/$name.onnx" ;;
    esac
done
cp "$root"/converted/*.onnx "$out/"
python3 "$tools/manifest.py"
