#!/usr/bin/env bash
set -euo pipefail
root="$(realpath -m "${1:?new output directory}")"
if [[ -e "$root" ]]; then echo "Output exists" >&2; exit 1; fi
cd "$(dirname "$0")/.."
export LAB_GPU="${SERVICE_GPU:-3}"
source lease/env.sh
export LAB_GPU="${MODEL_GPU:-1}"
"$py" -Bu lease/collect.py "$root"
"$py" -Bu lease/split.py "$root"
./lease/cluster.sh "$root"
./lease/sensitivity.sh "$root"
for script in audit measurements split_check queue_audit page;do "$py" -Bu "lease/$script.py" "$root";done
node lease/test.js "$root/explore.html"
bash ../live/manifest.sh "$root"
