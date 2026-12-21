#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scale/env.sh
root="${1:?output directory}"
tmp=$(mktemp -d)
trap '"$py" -c "import sys,shutil;shutil.rmtree(sys.argv[1])" "$tmp"' EXIT
"$py" -B stream/input.py "$root"
stream/build.sh "$tmp/sim"
if [[ "${2:-}" == "--full" ]];then
 "$py" -B stream/run.py "$root" "$tmp"
 "$py" -B stream/run.py "$root" "$tmp" controls
fi
mkdir "$tmp/prefix"
head -50000 "$root/pai.txt" > "$tmp/prefix/pai.txt"
"$tmp/sim" "$tmp/prefix" pai 60 5 0 "$tmp/prefix/half"
"$py" -B stream/audit.py "$root" "$tmp/prefix/half.log" & audit=$!
"$py" -B stream/report.py "$root" & stats=$!
"$py" -B stream/controls.py "$root"
wait "$audit"
wait "$stats"
