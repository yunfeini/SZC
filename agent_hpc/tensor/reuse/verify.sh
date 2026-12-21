#!/usr/bin/env bash
set -euo pipefail
root=$(realpath "${1:-$(dirname "$0")/evidence}")
cd "$(dirname "$0")/.."
source scale/env.sh
(cd reuse/stress; sha256sum --quiet -c SHA256SUMS)
(cd "$root"; sha256sum --quiet -c SHA256SUMS)
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
if [[ "${2:-}" == --full ]];then
  reuse/reproduce.sh "$tmp/report"
else
  cp -a "$root" "$tmp/report"
  "$py" -B reuse/freeze.py "$tmp/report"
  reuse/build.sh "$tmp"
  "$tmp/sim" "$tmp/report" pai 60 5 0 "$tmp/one"
  gzip -cd "$root/decisions.csv.gz"|cmp - "$tmp/one.log"
  "$py" -B reuse/analyze.py "$tmp/report"
  "$py" -B reuse/check.py "$tmp/report"
  "$py" -B reuse/page.py "$tmp/report"
  node reuse/test.js "$tmp/report/explore.html"
fi
(cd "$tmp/report"; sha256sum --quiet -c "$root/SHA256SUMS")
echo 'Verified trace outcomes, matching, cached evidence, costs and dashboard.'
