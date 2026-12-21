#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/../experiments"
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export ACCASIM="$HOME/.cache/szc-accasim/2a3c0e03ce770eddd4cb02b95ba84ebb552ea35b"
export PAI_SIM="$PWD/../../../clusterdata/cluster-trace-gpu-v2020/simulator"
out="$(realpath -m "$1")"
mkdir "$out"
pids=()
for cell in 00 01 10 11; do
  nice -n 5 "$HOME/.cache/szc-pai-venv/bin/python" -B -u -W ignore::SyntaxWarning -c 'from traces import workload,decide;import sys;workload.experiment(sys.argv[1],sys.argv[2],controller=decide)' "$cell" "$out/$cell" >"$out/$cell.log" 2>&1 &
  pids+=("$!")
done
for pid in "${pids[@]}"; do wait "$pid"; done
