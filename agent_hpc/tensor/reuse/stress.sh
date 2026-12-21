#!/usr/bin/env bash
set -euo pipefail
root=$(realpath -m "${1:?new output directory}")
cd "$(dirname "$0")/.."
source negotiate/env.sh
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
if [[ "${2:-}" == --gpu ]];then
  "$py" -B reuse/retest.py "$root"
else
  mkdir "$root"
  cp reuse/stress/{device.json,records.jsonl} "$root/"
fi
"$py" -B reuse/risk.py "$root" "$tmp"
bash ../live/manifest.sh "$root"
if [[ "${2:-}" != --gpu ]];then
  file="$PWD/reuse/stress/SHA256SUMS"
  (cd "$root"; sha256sum --quiet -c "$file")
fi
