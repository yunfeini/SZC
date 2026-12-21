#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scale/env.sh
out="${1:-scale/evidence}"
tmp="$(mktemp -d)"
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
g++ -O3 -march=native -std=c++17 scale/search.cpp -o "$tmp/search"
for input in "$out/"*-*.txt;do
 "$tmp/search" "$out/catalog.txt" "$input" "${input%.txt}.csv"
 echo "Finished $(basename "$input")"
done
