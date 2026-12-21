#!/usr/bin/env bash
set -euo pipefail
root="$(realpath "${1:-$(dirname "$0")/evidence}")"
cd "$(dirname "$0")/.."
source probe/env.sh
(cd "$root"; sha256sum --quiet -c SHA256SUMS)
temp="$(mktemp -d)"
trap '"$py" -c "import sys, shutil; shutil.rmtree(sys.argv[1])" "$temp"' EXIT
cp -a "$root/." "$temp/"
for script in audit experiment grouped diagnostic check_case page;do "$py" -Bu "probe/$script.py" "$temp";done
node probe/test.js "$temp/explore.html"
(cd "$temp"; sha256sum --quiet -c SHA256SUMS)
echo 'All schedules, trial evidence and offline views reproduced.'
