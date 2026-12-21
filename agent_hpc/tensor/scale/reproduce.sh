#!/usr/bin/env bash
set -euo pipefail
out="$(realpath -m "${1:?new output directory required}")"
mkdir "$out"
cd "$(dirname "$0")/.."
source scale/env.sh
"$py" -B scale/inputs.py "$out"
scale/run.sh "$out"
scale/bounded.sh "$out"
"$py" -B scale/panel.py "$out"
"$py" -B scale/settle.py "$out"
"$py" -B scale/perfect.py "$out"
scale/finish.sh "$out"
bash ../live/manifest.sh "$out"
scale/verify.sh "$out"
