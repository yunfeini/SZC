#!/usr/bin/env bash
set -euo pipefail
root=$(realpath -m "${1:?new output directory}")
cd "$(dirname "$0")/.."
source scale/env.sh
mkdir "$root"
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
"$py" -B horizon/run.py "$root" "$tmp"
"$py" -B horizon/gates.py "$root" "$tmp"
horizon/report.sh "$root"
bash ../live/manifest.sh "$root"
