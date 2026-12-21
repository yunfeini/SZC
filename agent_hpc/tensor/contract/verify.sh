#!/usr/bin/env bash
set -euo pipefail
root=$(realpath "${1:-$(dirname "$0")/evidence}")
cd "$(dirname "$0")/.."
source scale/env.sh
(cd "$root"; sha256sum --quiet -c SHA256SUMS)
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
cp -a "$root" "$tmp/work"
if [[ "${2:-}" == --full ]];then
  "$py" -B contract/run.py "$tmp/work" "$tmp"
  "$py" -B contract/pressure.py "$tmp/work" "$tmp"
else
  "$py" -B contract/build.py "$tmp"
  for reserve in 0 20; do
    "$tmp/sim" pai "$tmp/test" 60 0 0 "$reserve" 2 0
    gzip -dc "$root/log$reserve.csv.gz" | cmp - "$tmp/test.log"
  done
fi
contract/report.sh "$tmp/work"
(cd "$tmp/work"; sha256sum --quiet -c "$root/SHA256SUMS")
echo 'Verified contract replay, per-tenant totals, matching audit, case study and dashboard.'
