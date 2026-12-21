#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
lib="${SIMGRID_PREFIX:-$HOME/.cache/szc-simgrid/3.24/usr}"
g++ -std=c++17 -O3 -march=native -isystem "$lib/include" poisson/sim.cpp -L"$lib/lib" -Wl,-rpath,"$lib/lib" -lsimgrid -o "${1:?binary}"
