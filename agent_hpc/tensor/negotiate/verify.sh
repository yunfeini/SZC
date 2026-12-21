#!/usr/bin/env bash
set -euo pipefail
root="$(realpath "${1:-$(dirname "$0")/evidence}")"
cd "$(dirname "$0")/.."
source negotiate/env.sh
for dir in probe/evidence scale/evidence "$root";do (cd "$dir";sha256sum --quiet -c SHA256SUMS);done
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
cp -a "$root/." "$tmp/"
if [[ "${2:-}" == "--full" ]];then
 negotiate/run.sh "$tmp"
 negotiate/validation.sh "$tmp"
else
 "$py" -B negotiate/catalog.py "$tmp"
 "$py" -B negotiate/validation.py "$tmp" inputs
 "$py" -B negotiate/validation.py "$tmp" summarize
fi
negotiate/finish.sh "$tmp"
(cd "$tmp";sha256sum --quiet -c SHA256SUMS)
echo 'Verified measured hashes, numeric acceptance, charges, assignments and all summaries.'
