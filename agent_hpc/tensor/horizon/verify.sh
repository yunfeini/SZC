#!/usr/bin/env bash
set -euo pipefail
root=$(realpath "${1:-$(dirname "$0")/evidence}")
cd "$(dirname "$0")/.."
source scale/env.sh
(cd "$root";sha256sum -c --quiet SHA256SUMS)
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
if [[ "${2:-}" == --full ]]; then
  horizon/reproduce.sh "$tmp/work"
else
  cp -a "$root" "$tmp/work"
  "$py" -B horizon/build.py "$tmp"
  "$tmp/sim" pai "$tmp/sample" 60 0 0 0
  "$tmp/sim" pai "$tmp/guard" 60 0 0 0 gate
  gzip -dc "$root/decisions.csv.gz" | cmp - "$tmp/sample.log"
  sed -n '2,25p' "$root/runs.csv" | cmp - "$tmp/sample.csv"
  sed -n '2,9p' "$root/gates.csv" | cmp - "$tmp/guard.csv"
  horizon/report.sh "$tmp/work"
fi
(cd "$tmp/work";sha256sum --quiet -c "$root/SHA256SUMS")
echo 'Replay, reference cases, matching, request differences and dashboard verified.'
