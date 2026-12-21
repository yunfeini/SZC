#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source lease/env.sh
d="$1/sensitivity"
mkdir "$d"
for group in "delay1 delay2 delay3 delay4 fresh_4 tenant600_4" "fresh_8 tenant600_8 fresh_12 tenant600_12";do
 pids=()
 for mode in $group;do
  nice -n 10 "$tr" -Bu lease/cluster.py "$d" "$mode" >"$d/$mode.log" 2>&1 &
  pids+=("$!")
 done
 s=0
 for pid in "${pids[@]}";do wait "$pid" || s=1;done
 if ((s));then exit "$s";fi
done
tail -n 1 "$d/"*.log|cut -c1-125
