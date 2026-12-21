#!/usr/bin/env bash
set -euo pipefail
root=$(realpath "${1:?data directory}")
cd "$(dirname "$0")/.."
source scale/env.sh
for step in analyze baseline check page;do
  "$py" -B "horizon/$step.py" "$root"
done
node horizon/test.js "$root/explore.html"
