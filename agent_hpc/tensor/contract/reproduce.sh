#!/usr/bin/env bash
set -euo pipefail
root=$(realpath -m "${1:?new data directory}")
cd "$(dirname "$0")/.."
source scale/env.sh
mkdir "$root"
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
"$py" -B contract/run.py "$root" "$tmp"
"$py" -B contract/pressure.py "$root" "$tmp"
contract/report.sh "$root"
bash ../live/manifest.sh "$root"
