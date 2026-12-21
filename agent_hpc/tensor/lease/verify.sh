#!/usr/bin/env bash
set -euo pipefail
root="$(realpath "${1:-$(dirname "$0")/evidence}")"
cd "$(dirname "$0")/.."
source lease/env.sh
(cd "$root"; sha256sum -c --quiet SHA256SUMS)
tmp="$(mktemp -d)"
trap '"$py" -c "import sys, shutil; shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
cp -a "$root/." "$tmp/"
if [[ "${2:-}" == "--replay" ]];then
  mkdir "$tmp/rebuilt"
  ./lease/cluster.sh "$tmp/rebuilt"
  ./lease/sensitivity.sh "$tmp/rebuilt"
  for path in queue sensitivity;do
    for f in "$tmp/rebuilt/$path/"*.{json,csv};do cmp "$f" "$tmp/$path/$(basename "$f")";done
  done
fi
for script in audit measurements split_check queue_audit page;do "$py" -Bu "lease/$script.py" "$tmp";done
node lease/test.js "$tmp/explore.html"
(cd "$tmp"; sha256sum -c --quiet SHA256SUMS)
echo "Verified physical results, paired costs, cluster allocations, tables and interactive view."
