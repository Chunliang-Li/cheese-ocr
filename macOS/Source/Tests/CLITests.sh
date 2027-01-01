#!/bin/bash
# Usage: Tests/CLITests.sh /path/to/Contents/MacOS/CheeseOCR /path/to/fixtures
set -euo pipefail
if [[ $# != 2 || ! -x "$1" || ! -f "$2/language.pdf" ]]; then
    echo "Usage: $0 EXECUTABLE FIXTURES_DIRECTORY" >&2
    exit 2
fi
exe=$1
samples=$2
out=$(mktemp -d "${TMPDIR:-/tmp}/CheeseCLI.XXXXXXXX")
trap 'rm -rf "$out"' EXIT

run() { "$exe" --cli "$@"; }
reject() {
    if run "$@" > "$out/stdout" 2> "$out/stderr"; then
        echo "Unexpected success: $*" >&2
        exit 1
    fi
    [[ ! -s "$out/stdout" && -s "$out/stderr" ]]
}
read_json() { plutil -extract "$2" raw "$out/$1.json"; }

run --help > "$out/usage"
grep -q -- '--pages' "$out/usage"
grep -Fq -- 'cheeseocrV1.1' "$out/usage"
reject --mode unknown "$samples/line.png"
reject --mode line
reject --dpi 0 "$samples/language.pdf"
reject --pages 3 --mode extract "$samples/language.pdf"
reject --mode extract "$samples/page-1.png"
sips -s format pdf "$samples/line.png" --out "$out/scan.pdf" >/dev/null
reject --mode extract "$out/scan.pdf"
grep -q '没有可提取的文字层' "$out/stderr"
reject --output "$out/output.exe" "$samples/language.pdf"
reject --unrecognized

# Do not let an invalid second page or an output conflict damage an existing file.
cp "$samples/language.pdf" "$out/existing.pdf"
reject --mode extract "$out/existing.pdf" -o "$out/existing.pdf"
reject --mode extract "$samples/language.pdf" "$samples/line.png" -o "$out/existing.pdf"
cmp "$samples/language.pdf" "$out/existing.pdf"
ln "$out/existing.pdf" "$out/existing.json"
reject --mode extract "$out/existing.pdf" -o "$out/existing.json"

run --mode extract --pages '2，1-2' --dpi 144 "$samples/language.pdf" -o "$out/pages.json"
[[ $(read_json pages pages) == 2 ]]
[[ $(read_json pages pages.0.page) == 2 && $(read_json pages pages.1.page) == 1 ]]
[[ $(read_json pages pages.0.width) == 1008 && $(read_json pages pages.0.height) == 1296 ]]
[[ $(read_json pages pages.1.lines.0.text) == "普通话的声调与标音" ]]
[[ $(read_json pages pages.1.lines.0.box) == 4 ]]
read_json pages pages.1.lines.0.box.1 | awk '{ exit !($1 >= 60 && $1 <= 120) }'
run --mode extract --pages 2 "$samples/language.pdf" -o "$out/第 2 页.md"
grep -q '第 2 页' "$out/第 2 页.md"
grep -q '方言调查中的语音记录' "$out/第 2 页.md"
if grep -q '普通话的声调与标音' "$out/第 2 页.md"; then exit 1; fi

run --mode line "$samples/line.png" > "$out/one"
test -s "$out/one"
run --mode line --refine --no-orient "$samples/line.png" "$samples/line.png" -o "$out/lines.json"
[[ $(read_json lines pages) == 2 && $(read_json lines pages.1.lines) == 1 ]]
[[ $(read_json lines pages.0.lines.0.raw) == "$(cat "$out/one")" ]]
[[ $(read_json lines pages.0.lines.0.box.2) == "$(read_json lines pages.0.width)" ]]
run --no-orient "$samples/page-1.png" -o "$out/auto.txt"
grep -q '普通话' "$out/auto.txt"
run --mode two "$samples/columns.png" -o "$out/columns.txt"
awk '/声母辨音/{left=NR} /声调辨音/{right=NR} END {exit !(left>0 && right>left)}' "$out/columns.txt"
run --mode book "$samples/page-1.png" -o "$out/searchable.pdf"
run --mode extract "$out/searchable.pdf" > "$out/roundtrip"
grep -q '普通话' "$out/roundtrip"
echo "CLI tests passed"
