#!/usr/bin/env bash
set -euo pipefail
root="$(realpath "${1:-$(dirname "$0")/evidence}")"
cd "$(dirname "$0")/.."
source scale/env.sh
(cd probe/evidence; sha256sum --quiet -c SHA256SUMS)
(cd "$root"; sha256sum --quiet -c SHA256SUMS)
temp="$(mktemp -d)"
trap '"$py" -c "import sys, shutil; shutil.rmtree(sys.argv[1])" "$temp"' EXIT
cp -a "$root/." "$temp/"
"$py" -B scale/inputs.py "$temp"
pids=()
for x in replay check settle perfect;do "$py" -B "scale/$x.py" "$temp" & pids+=("$!");done
status=0
for pid in "${pids[@]}";do wait "$pid" || status=1;done
if ((status)); then exit 1; fi
scale/finish.sh "$temp"
(cd "$temp"; sha256sum --quiet -c SHA256SUMS)
echo 'Verified trial records, decisions, clock replay, live model log and offline views.'
