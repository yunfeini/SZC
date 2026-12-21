#!/usr/bin/env bash
set -euo pipefail
root=$(realpath "${1:?data directory}")
cd "$(dirname "$0")/.."
source scale/env.sh
for step in analyze contrast check witness page;do
  "$py" -B "contract/$step.py" "$root"
done
node contract/test.js "$root/explore.html"
