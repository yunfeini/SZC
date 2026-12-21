#!/usr/bin/env bash
set -euo pipefail
root=$(realpath -m "${1:?new output directory}")
mkdir "$root"
cd "$(dirname "$0")/.."
source scale/env.sh
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
reuse/build.sh "$tmp"
"$py" -B reuse/run.py "$root" "$tmp"
"$py" -B reuse/analyze.py "$root"
"$py" -B reuse/check.py "$root"
"$py" -B reuse/page.py "$root"
node reuse/test.js "$root/explore.html"
bash ../live/manifest.sh "$root"
