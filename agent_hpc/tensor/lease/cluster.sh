#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source lease/env.sh
d="$1/queue"
mkdir "$d"
pids=()
for mode in fifo rule fresh shape180 tenant180 tenant600 tenant1200;do
 nice -n 10 "$tr" -Bu lease/cluster.py "$d" "$mode" >"$d/$mode.log" 2>&1 &
 pids+=("$!")
done
s=0
for pid in "${pids[@]}";do wait "$pid" || s=1;done
tail -n 2 "$d/"*.log |cut -c1-140
exit "$s"
