#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source negotiate/env.sh
out="${1:?output directory}"
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
"$py" -B negotiate/validation.py "$out" inputs
g++ -O3 -march=native -std=c++17 negotiate/replay.cpp -o "$tmp/replay"
for mode in fresh omit4; do
 "$tmp/replay" scale/evidence/catalog.txt "$out/messages.txt" "$out/$mode-128.txt" "$out/runs/$mode-128.csv" validation
done
"$py" -B negotiate/validation.py "$out" summarize
