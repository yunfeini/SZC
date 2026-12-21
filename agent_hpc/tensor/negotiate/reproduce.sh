#!/usr/bin/env bash
set -euo pipefail
root="$(realpath -m "${1:?supply a new output path}")"
cd "$(dirname "$0")/.."
source negotiate/env.sh
"$py" -Bu negotiate/measure.py "$root"
negotiate/run.sh "$root"
negotiate/validation.sh "$root"
negotiate/finish.sh "$root"
bash ../live/manifest.sh "$root"
