#!/usr/bin/env bash
set -euo pipefail
root="$(realpath -m "${1:?new output path}")"
mkdir "$root"
cd "$(dirname "$0")/.."
source scale/env.sh
stream/compute.sh "$root" --full
"$py" -B stream/page.py "$root"
node stream/test.js "$root/explore.html"
bash ../live/manifest.sh "$root"
