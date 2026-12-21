#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scale/env.sh
root="${1:?data directory}"
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
"$py" -B drift/build.py "$tmp"
if [[ "${2:-}" == --full ]]; then
  "$py" -B drift/run.py "$root" "$tmp"
  "$py" -B drift/sensitivity.py "$root" "$tmp"
else
  "$py" -B drift/catalog.py "$root"
  "$tmp/sim" "$root" pai 60 5 0 "$tmp/test" 3 8 32
  gzip -dc "$root/decisions.csv.gz" | cmp - "$tmp/test.log"
fi
"$py" -B drift/analyze.py "$root"
"$py" -B drift/check.py "$root"
"$py" -B drift/page.py "$root"
node drift/test.js "$root/explore.html"
