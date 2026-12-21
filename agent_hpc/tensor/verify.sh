#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source env.sh
data="$(realpath "${1:-evidence}")"
(cd "$data"; sha256sum -c --quiet SHA256SUMS)
tmp="$(mktemp -d)"
trap '"$py" -c "import sys, shutil; shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
cp -a "$data/." "$tmp/"
"$py" -B data.py >/dev/null
"$py" -B library.py "$tmp"
"$py" -B assess.py "$tmp" "${2:-}"
"$py" -B effects.py "$tmp"
"$py" -B timing.py "$tmp"
"$py" -B page.py "$tmp"
node test.js "$tmp/explore.html"
(cd "$tmp"; sha256sum -c --quiet SHA256SUMS)
echo "Rebuilt the graphs, admission and delivery tables, and the offline page."
