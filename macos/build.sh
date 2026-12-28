#!/bin/bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
APP="${CHEESE_APP_DIR:-"$HERE/dist/Cheese-OCR Mac.app"}"
MODEL="${CHEESE_MODEL_DIR:-"$ROOT/cheese-ocr-V1"}"
if [[ -z "${CHEESE_PYTHON:-}" ]]; then
  PYTHON="${PYTHON:-python3}"
  "$PYTHON" -c 'import sys; assert sys.version_info >= (3,11), "Python 3.11+ required"'
  "$PYTHON" -m venv "$HERE/.runtime"
  CHEESE_PYTHON="$HERE/.runtime/bin/python"
  "$CHEESE_PYTHON" -m pip install --only-binary=:all: 'numpy<3' 'onnxruntime<2' 'opencv-python-headless<6' 'pymupdf<3' 'Pillow<14'
fi
"$CHEESE_PYTHON" -c 'import onnxruntime,cv2,pymupdf,PIL; print(onnxruntime.get_available_providers())'
"$CHEESE_PYTHON" - "$MODEL" <<'PY'
from pathlib import Path
import json,hashlib,sys
root=Path(sys.argv[1]);manifest=json.loads((root/"model.json").read_text())
for name in ('cheese-ocr-V1.onnx','dict.txt'):
 with (root/name).open('rb') as f: assert hashlib.file_digest(f,'sha256').hexdigest()==manifest['sha256'][name],f"{name} checksum mismatch. Obtain official v1.0.0 model."
PY
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$HERE/.build"
xcrun swiftc -O -module-cache-path "$HERE/.build" "$HERE/VisionLines.swift" -o "$APP/Contents/Resources/VisionLines"
xcrun swiftc -parse-as-library -O -module-cache-path "$HERE/.build" "$HERE/App.swift" -o "$APP/Contents/MacOS/CheeseMac"
cp "$HERE/backend.py" "$APP/Contents/Resources/"
"$CHEESE_PYTHON" - "$APP/Contents/Resources/runtime.json" "$CHEESE_PYTHON" "$MODEL" <<'PY'
import json,sys
from pathlib import Path
Path(sys.argv[1]).write_text(json.dumps({'python':str(Path(sys.argv[2]).absolute()),'model':str(Path(sys.argv[3]).absolute())}))
PY
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Cheese-OCR Mac</string>
<key>CFBundleDisplayName</key><string>Cheese-OCR Mac</string>
<key>CFBundleExecutable</key><string>CheeseMac</string>
<key>CFBundleIdentifier</key><string>org.cheeseocr.mac.experimental</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.1.0</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
codesign --force --sign - "$APP"
echo "Built: $APP"
