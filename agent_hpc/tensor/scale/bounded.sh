#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scale/env.sh
out="${1:-scale/evidence}"
tmp="$(mktemp -d)"
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
g++ -O3 -march=native -std=c++17 scale/bounded.cpp -o "$tmp/bounded"
mkdir -p "$out/bounds"
for path in "$out/"*-*.txt;do
  "$tmp/bounded" "$out/catalog.txt" "$path" "$out/bounds/$(basename "${path%.txt}").csv"
  echo "Checked $(basename "$path")"
done
