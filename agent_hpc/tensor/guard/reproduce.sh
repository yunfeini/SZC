#!/usr/bin/env bash
set -euo pipefail
root="$(realpath -m "${1:?new output directory}")"
if [[ -e "$root" ]]; then echo "Output exists" >&2; exit 1; fi
cd "$(dirname "$0")/.."
export LAB_GPU="${SERVICE_GPU:-3}"
source guard/env.sh
"$py" -Bu guard/setup_lab.py "$root"
mkdir "$root/logs"
"$py" -Bu guard/trial.py "$root" 2>&1 | tee "$root/logs/trials.log"
export LAB_GPU="${MODEL_GPU:-1}"
"$py" -Bu guard/online.py "$root" 2>&1 | tee "$root/logs/online.log"
"$py" -Bu guard/online.py "$root" --middle 2>&1 | tee "$root/logs/middle.log"
"$py" -B guard/check.py "$root"
"$py" -B guard/metrics.py "$root"
"$py" -B guard/contracts.py "$root"
"$py" -B guard/diagnose.py "$root"
"$py" -B guard/page.py "$root"
node guard/test.js "$root/explore.html"
bash ../live/manifest.sh "$root"
