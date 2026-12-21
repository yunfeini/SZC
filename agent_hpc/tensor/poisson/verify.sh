#!/usr/bin/env bash
set -euo pipefail
root=$(realpath "${1:-$(dirname "$0")/evidence}")
cd "$(dirname "$0")/.."
source scale/env.sh
for dir in scale/evidence negotiate/evidence stream/evidence "$root"; do
  (cd "$dir"; sha256sum --quiet -c SHA256SUMS)
done
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
cp -a "$root/." "$tmp/"
poisson/compute.sh "$tmp" "${2:-}"
(cd "$tmp"; sha256sum --quiet -c SHA256SUMS)
echo 'Verified source fingerprints, replay, matching audit, case reconstruction and offline view.'
