#!/usr/bin/env bash
set -euo pipefail
root="$(realpath -m "${1:?choose a new directory}")"
if [[ -e "$root" ]];then echo 'Output exists' >&2;exit 1;fi
cd "$(dirname "$0")/.."
export PROBE_GPUS="${PROBE_GPUS:-3,2}"
export LAB_GPU="${PROBE_GPUS%%,*}"
source probe/env.sh
for script in collect audit experiment grouped diagnostic witness check_case page;do "$py" -Bu "probe/$script.py" "$root";done
node probe/test.js "$root/explore.html"
bash ../live/manifest.sh "$root"
