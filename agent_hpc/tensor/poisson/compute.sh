#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scale/env.sh
root="${1:?record directory}"
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
poisson/build.sh "$tmp/solver"
if [[ "${2:-}" == --full ]];then
  "$py" -B poisson/run.py "$root" "$tmp"
  "$py" -B poisson/search.py "$root" "$tmp"
else
  "$py" -B poisson/catalog.py "$root"
  for name in primary shape;do
    if [[ "$name" == primary ]];then f=tables;else f=shape;fi
    cp "$root/$f.txt" "$tmp/tables.txt"
    "$tmp/solver" "$tmp" pai 60 5 0 "$tmp/base"
    gzip -cd "$root/$name/decisions.csv.gz"|cmp - "$tmp/base.log"
  done
fi
"$py" -B poisson/analyze.py "$root"
"$py" -B poisson/case.py "$root"
"$py" -B poisson/check.py "$root"
"$py" -B poisson/page.py "$root"
node poisson/test.js "$root/explore.html"
