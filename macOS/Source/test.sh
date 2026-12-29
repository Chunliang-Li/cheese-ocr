#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
exe=".build/cheese-ocr-v1.1.0-macOS-arm64.app/Contents/MacOS/CheeseOCR"
if [[ ! -x "$exe" ]]; then bash ./build.sh; fi
mkdir -p .build/checks
function swift_test() {
    local name="$1"
    shift
    swiftc -target arm64-apple-macos13.4 -swift-version 5 -module-cache-path .build/cache -O "$@" "Tests/$name.swift" -o ".build/checks/$name"
    ".build/checks/$name"
}
swift_test DocumentTests Sources/Documents.swift
swift_test LineTests Sources/Lines.swift
swift_test DetectorTests Sources/Detector.swift
swift_test LinguisticsTests Sources/Linguistics.swift
swiftc -target arm64-apple-macos13.4 -swift-version 5 -module-cache-path .build/cache Sources/Documents.swift Tests/Fixtures.swift -o .build/checks/fixtures
.build/checks/fixtures .build/checks/samples
bash Tests/CLITests.sh "$exe" .build/checks/samples

bash Tests/LayoutCLI.sh "$exe" .build/checks/samples
swift_test LayoutDetrTests Sources/FullTensor.swift Sources/LayoutDetr.swift
swift_test SlanetTests Sources/FullTensor.swift Sources/LayoutSlanet.swift
bash Tests/FullTests.sh "$exe"
