#!/usr/bin/env bash
set -euo pipefail
root="$(realpath "${1:-$(dirname "$0")/evidence}")"
cd "$(dirname "$0")/.."
source guard/env.sh
(cd "$root"; sha256sum --quiet -c SHA256SUMS)
tmp="$(mktemp -d)"
trap '"$py" -c "import sys, shutil; shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
cp -a "$root/." "$tmp/"
"$py" -B guard/check.py "$tmp"
"$py" -B guard/metrics.py "$tmp"
"$py" -B guard/contracts.py "$tmp"
"$py" -B guard/diagnose.py "$tmp"
"$py" -B guard/page.py "$tmp"
node guard/test.js "$tmp/explore.html"
(cd "$tmp"; sha256sum --quiet -c SHA256SUMS)
echo "Rebuilt and verified all action, policy, live-decision and page artifacts."
