#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scale/env.sh
tmp="${1:?working directory}"
lib="${SIMGRID_PREFIX:-$HOME/.cache/szc-simgrid/3.24/usr}"
"$py" -B reuse/stage.py "$tmp"
g++ -std=c++17 -O3 -march=native -I"$tmp" -isystem "$lib/include" reuse/sim.cpp -L"$lib/lib" -Wl,-rpath,"$lib/lib" -lsimgrid -o "$tmp/sim"
