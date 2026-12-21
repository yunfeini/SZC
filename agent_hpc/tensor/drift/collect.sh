#!/usr/bin/env bash
set -euo pipefail
root=$(realpath -m "${1:?new data folder}")
cd "$(dirname "$0")/.."
mkdir "$root"
cp drift/design.json "$root/"
pids=()
for card in 0 1 2 3; do
  (export LAB_GPU="$card"; source negotiate/env.sh; "$py" -Bu drift/collect.py "$root/gpu$card") >"$root/$card.log" 2>&1 &
  pids+=("$!")
done
fail=0
for p in "${pids[@]}";do wait "$p" || fail=1;done
exit "$fail"
