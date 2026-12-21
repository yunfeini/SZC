#!/usr/bin/env bash
set -euo pipefail
root=$(realpath "${1:-$(dirname "$0")/evidence}")
cd "$(dirname "$0")/.."
source scale/env.sh
(cd "$root"; sha256sum --quiet -c SHA256SUMS)
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
cp -a "$root" "$tmp/work"
drift/compute.sh "$tmp/work" "${2:-}"
(cd "$tmp/work"; sha256sum --quiet -c "$root/SHA256SUMS")
echo 'Verified timing tables, replay, per-user totals, selected dispatches and dashboard.'
