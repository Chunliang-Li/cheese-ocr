#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
compiler="${CXX:-c++}"
args=(-std=c++17 -O2 -Wall -Wextra -Wpedantic)
for test in Grid Reading Figures TableMarkdown; do
    "$compiler" "${args[@]}" "Tests/${test}Test.cpp" -o "$work/$test"
    "$work/$test"
done
if [[ "$(uname -s)" == Darwin ]]; then
    lib="$work/layout.dylib"
    "$compiler" "${args[@]}" -dynamiclib Sources/LayoutBridge.cpp -o "$lib"
else
    lib="$work/layout.so"
    "$compiler" "${args[@]}" -fPIC -shared Sources/LayoutBridge.cpp -o "$lib"
fi
python3 Tests/BridgeTest.py "$lib" -v
if [[ "$(uname -s)" == Darwin ]]; then
    "$compiler" "${args[@]}" -c Sources/LayoutBridge.cpp -o "$work/layout.o"
    swiftc -module-cache-path .build/cache -swift-version 5 -import-objc-header Sources/LayoutBridge.h -parse-as-library \
        Sources/Layout.swift Sources/LayoutVision.swift Sources/LayoutMarkdown.swift \
        Tests/LayoutTests.swift "$work/layout.o" -lc++ -o "$work/layout-tests"
    "$work/layout-tests"
fi
