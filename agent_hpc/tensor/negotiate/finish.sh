#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source negotiate/env.sh
root="${1:?output directory}"
"$py" -B negotiate/check.py "$root" & audit=$!
"$py" -B negotiate/summary.py "$root" & summary=$!
"$py" -B negotiate/stop.py "$root"
"$py" -B negotiate/budget.py "$root"
wait "$audit"
wait "$summary"
"$py" -B negotiate/page.py "$root"
node negotiate/test.js "$root/explore.html"
