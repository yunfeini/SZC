#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
root="${SIMGRID_PREFIX:-$HOME/.cache/szc-simgrid/3.24/usr}"
g++ -std=c++17 -O2 -Wall -Wextra -isystem "$root/include" replay.cpp -L"$root/lib" -Wl,-rpath,"$root/lib" -lsimgrid -o "$1"
