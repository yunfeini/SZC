#!/usr/bin/env bash
set -euo pipefail
root=$(realpath -m "${1:?new record directory}")
cd "$(dirname "$0")/.."
source scale/env.sh
"$py" -B poisson/measure.py "$root"
poisson/compute.sh "$root" --full
bash ../live/manifest.sh "$root"
