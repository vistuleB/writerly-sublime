#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
grammar=${1:-../tree-sitter-writerly}/src
test -f "$grammar/parser.c" || { echo "Generate the Writerly parser first." >&2; exit 1; }
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# Pin the C runtime, including its archive digest. No install scripts run.
archive=tree-sitter-0.25.0.tgz
npm pack tree-sitter@0.25.0 --silent --ignore-scripts --pack-destination "$tmp"
(cd "$tmp" && echo "016448ee8e2c23aed7e1155c118cd66cd026e6436f7394b3f3606d30bf9aaa4a  $archive" | shasum -a 256 -c - && tar xzf "$archive")
runtime="$tmp/package/vendor/tree-sitter/lib"
cc -std=c11 -O2 -D_DEFAULT_SOURCE -I"$runtime/include" -I"$runtime/src" -I"$grammar" \
    tools/parse.c "$runtime/src/lib.c" "$grammar/parser.c" "$grammar/scanner.c" -o "$tmp/writerly-parse"
mkdir -p bin
mv "$tmp/writerly-parse" bin/writerly-parse
