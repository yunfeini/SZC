#!/usr/bin/env bash
set -euo pipefail
out="$(realpath -m "${1:?provide a new result directory}")"
cd "$(dirname "$0")"
if [[ -e "$out" ]]; then echo "Output already exists" >&2; exit 1; fi
export LAB_GPU="${SERVICE_GPU:-3}"
source env.sh
"$py" -B kernel.py "$out"
export LAB_GPU="${MODEL_GPU:-1}"
source env.sh
"$py" -B plan.py "$out"
"$py" -B plan.py "$out" --conservative
"$py" -B library.py "$out"
export LAB_GPU="${SERVICE_GPU:-3}"
source env.sh
"$py" -B execute.py "$out"
export LAB_GPU="${OTHER_GPU:-1}"
source env.sh
"$py" -B repeat.py "$out"
export LAB_GPU="${CHALLENGE_GPU:-0}"
source env.sh
"$py" -B challenge.py "$out"
export LAB_GPU="${OTHER_GPU:-1}"
source env.sh
export LAB_GPU="${CHALLENGE_GPU:-0}"
"$py" -B race.py "$out"
"$py" -B race.py "$out" 43
"$py" -B race.py "$out" 44
"$py" -B assess.py "$out" --deep
"$py" -B effects.py "$out"
"$py" -B timing.py "$out"
"$py" -B page.py "$out"
node test.js "$out/explore.html"
../live/manifest.sh "$out"
