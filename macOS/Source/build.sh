#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ $(uname -m) != arm64 ]]; then echo "请在 Apple 芯片 Mac 上原生运行。" >&2; exit 1; fi
mkdir -p .build/cache .build/AppIcon.iconset
# Stage outside iCloud Drive so the file provider cannot add FinderInfo mid-signature.
staging=$(mktemp -d "${TMPDIR:-/tmp}/CheeseBuild.XXXXXXXX")
trap 'rm -rf "$staging"' EXIT
name="cheese-ocr-v1.1.0-macOS-arm64.app"
app="$staging/$name"
dst="$app/Contents"
lib=libonnxruntime.1.23.2.dylib
mkdir -p "$dst/Helpers" "$dst/MacOS" "$dst/Frameworks" "$dst/Resources"
cmp ../LICENSE LICENSE
cmp LICENSE Resources/Licenses/LICENSE
cmp LICENSE Resources/Licenses/软件许可.txt
cp -R Resources/. "$dst/Resources/"
# The original Mac archive stores six large models only in its signed app.
# Read these into the staging bundle, not into the sources or the old app.
base=CheeseOCR-Mac-1.2.0
archive="../../$base-arm64.zip"
returned="../../CheeseOCR-v1.0.0-preview.2-macOS-arm64.zip"
returnroot="CheeseOCR-v1.0.0-preview.2-macOS-arm64/cheese-ocr-v1.0.0-macOS-arm64-preview.2.app/Contents"
while read -r hash file; do
    input="$file"
    if [[ "$file" == Resources/Models/Layout/*.onnx ]]; then
        input="$dst/$file"
        if [[ ! -f "$input" ]]; then
            mkdir -p "$(dirname "$input")"
            for bundle in "../$name" "../cheese-ocr-v1.0.0-macOS-arm64-preview.2.app" ../CheeseOCR-1.2.0.app "../$base/CheeseOCR-1.2.0.app" "../../$base/CheeseOCR-1.2.0.app" "../../$base-arm64/$base/CheeseOCR-1.2.0.app"; do
                if [[ -f "$bundle/Contents/$file" ]]; then
                    cp "$bundle/Contents/$file" "$input"
                    break
                fi
            done
            if [[ ! -f "$input" && -f "$returned" ]]; then
                /usr/bin/unzip -p "$returned" "$returnroot/$file" > "$input"
            fi
            if [[ ! -f "$input" && -f "$archive" ]]; then
                /usr/bin/unzip -p "$archive" "$base/CheeseOCR-1.2.0.app/Contents/$file" > "$input"
            fi
        fi
    fi
    if [[ ! -f "$input" ]]; then
        echo "缺少 $file，请检查源码或将原始 $base-arm64.zip 与新版目录并排放置。" >&2
        exit 1
    fi
    printf '%s  %s\n' "$hash" "$input" | shasum -a 256 -c -
done < Support/SHA256SUMS
cp Support/Info.plist "$dst/"
plutil -lint "$dst/Info.plist"
cp "Vendor/ORT/lib/$lib" "$dst/Frameworks/"
for size in 16 32 128 256 512; do
    sips -z "$size" "$size" Support/AppIcon.png --out ".build/AppIcon.iconset/icon_$size""x$size.png" >/dev/null
    twice=$((size*2))
    sips -z "$twice" "$twice" Support/AppIcon.png --out ".build/AppIcon.iconset/icon_$size""x$size@2x.png" >/dev/null
done
swift -module-cache-path .build/cache Support/Icon.swift "$dst/Resources/AppIcon.icns"
clang++ -arch arm64 -mmacosx-version-min=13.4 -std=c++17 -O2 -I Vendor/ORT/include -c Sources/Runtime.cpp -o .build/Runtime.o
# Cheese layout extension. Test the SDK feature before enabling its optional path.
clang++ -arch arm64 -mmacosx-version-min=13.4 -std=c++17 -O2 -c Sources/LayoutBridge.cpp -o .build/LayoutBridge.o
LAYOUT_FLAGS=""
if [[ "$(xcrun --sdk macosx --show-sdk-version | cut -d. -f1)" -ge 26 ]]; then
    if swiftc -target arm64-apple-macos13.4 -swift-version 5 -module-cache-path .build/cache \
         -import-objc-header Sources/LayoutBridge.h -D CHEESE_VISION -typecheck \
         Sources/LayoutVision.swift Support/LayoutVisionProbe.swift 2>.build/layout-vision.log; then
        LAYOUT_FLAGS="-D CHEESE_VISION"
        echo '已编入 macOS 26 Vision 版面增强。'
    else
        echo 'Vision 接口检查未通过，保留本地像素分析。见 .build/layout-vision.log'
    fi
fi
swiftc $LAYOUT_FLAGS -target arm64-apple-macos13.4 -swift-version 5 -module-cache-path .build/cache \
    -import-objc-header Sources/Runtime.h -O -whole-module-optimization -module-name CheeseOCR \
    Sources/*.swift .build/Runtime.o .build/LayoutBridge.o -lc++ \
    -Xlinker -rpath -Xlinker '@executable_path/../Frameworks' -o "$dst/MacOS/CheeseOCR"
swiftc $LAYOUT_FLAGS -target arm64-apple-macos13.4 -swift-version 5 -module-cache-path .build/cache \
    -import-objc-header Sources/Runtime.h -O -whole-module-optimization -module-name CheeseCLI \
    Sources/{CLI,Documents,Engine,Detector,Lines,Linguistics,Layout,LayoutVision,LayoutMarkdown,LayoutWord,FullLayout,FullTensor,FullSession,LayoutDetr,LayoutSlanet}.swift Support/Headless.swift .build/Runtime.o .build/LayoutBridge.o \
    -lc++ -o "$dst/Helpers/cheese-cli"
codesign --force --sign - --timestamp=none "$dst/Helpers/cheese-cli"
codesign --force --sign - --timestamp=none "$dst/Frameworks/$lib"
codesign --force --sign - --timestamp=none "$app"
codesign --verify --deep --strict --verbose=2 "$app"
# Avoid stale files in a previous local build.
if [[ -e ".build/$name" ]]; then
    prior=$(mktemp -d ".build/previous.XXXXXXXX")
    mv ".build/$name" "$prior/"
fi
cp -R "$app" .build/
codesign --verify --deep ".build/$name"
echo "完成：$PWD/.build/$name"
