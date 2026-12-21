#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source negotiate/env.sh
out="${1:?output directory}"
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
"$py" -B negotiate/catalog.py "$out"
g++ -O3 -march=native -std=c++17 negotiate/replay.cpp -o "$tmp/replay"
mkdir -p "$out/runs"
for mode in local wide; do
 for n in 16 32 64 128;do
  key="$mode-$n"
  kind=main; if [[ "$key" = local-128 ]];then kind=sensitivity;fi
  "$tmp/replay" scale/evidence/catalog.txt "$out/messages.txt" "scale/evidence/$key.txt" "$out/runs/$key.csv" "$kind"
  echo "$key"
 done
done
