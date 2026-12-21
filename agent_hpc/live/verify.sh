#!/usr/bin/env bash
# Recompute derived tables on a scratch copy. Never start a model or modify the archive.
set -euo pipefail
cd "$(dirname "$0")"
source env.sh
archive="$(realpath "${1:-evidence}")"
(cd "$archive"; sha256sum -c --quiet SHA256SUMS)
tmp="$(mktemp -d)"
trap '"$py" -c "import sys, shutil; shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
cp -a "$archive/." "$tmp/"
"$py" -B assess.py "$tmp"
"$py" -B rule_a.py "$tmp"
"$py" -B attribution.py "$tmp"
"$py" -B local_effects.py "$tmp"
"$py" -B event_queue.py ../pai/results/observe "$tmp"/pai/{00,01,10,11}
(cd "$tmp"; sha256sum -c --quiet SHA256SUMS)
echo "Verified raw evidence and recomputed tables."
