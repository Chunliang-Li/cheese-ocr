#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
work="$(mktemp -d "${TMPDIR:-/tmp}/CheeseFrontend.XXXXXXXX")"
trap 'rm -rf "$work"' EXIT
flags=(-target arm64-apple-macos13.4 -swift-version 5 -parse-as-library -module-cache-path "$work/cache")
swiftc "${flags[@]}" Sources/ComponentVersions.swift Tests/ComponentVersionTests.swift -o "$work/version-tests"
"$work/version-tests"
# This harness provides a small in-memory page renderer and layout fixtures.
swiftc "${flags[@]}" Sources/LayoutWord.swift Tests/LayoutWordTests.swift -o "$work/word-tests"
"$work/word-tests"
