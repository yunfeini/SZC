#!/usr/bin/env bash
# Runs only against official inputs. Writes to a fresh folder.
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1
export PAI_SIM="${PAI_SIM:-$PWD/../../../clusterdata/cluster-trace-gpu-v2020/simulator}"
export ACCASIM="${ACCASIM:-${XDG_CACHE_HOME:-$HOME/.cache}/szc-accasim/2a3c0e03ce770eddd4cb02b95ba84ebb552ea35b}"
PY="${PYTHON:-python3}"
if [[ -n "${SZC_OUTPUT:-}" ]]; then
    mkdir "$SZC_OUTPUT"
    out="$(realpath "$SZC_OUTPUT")"
else
    out="$(mktemp -d "${TMPDIR:-/tmp}/szc-results.XXXXXXXX")"
fi
echo "Output in $out"
step() { "$PY" -W ignore::SyntaxWarning -B "$@"; }
if [[ ! -f "$ACCASIM/config/HPC2N.config" ]]; then
    curl -fLsS --retry 2 https://codeload.github.com/cgalleguillosm/accasim/tar.gz/2a3c0e03ce770eddd4cb02b95ba84ebb552ea35b -o "$out/acc.tgz"
    echo "74c759e3fd991ff706303ed6e95093607c07e2b9e1f422663066679d4714e8fe  $out/acc.tgz" | sha256sum -c -
    mkdir -p "$ACCASIM"
    tar -xzf "$out/acc.tgz" --strip-components=1 -C "$ACCASIM"
fi
echo "04b563bdf706dbb8d0dd167dec19e0a56a1b4c404d64df31e28bcb204ee1ac30  $PAI_SIM/traces/pai/pai_job_duration_estimate_100K.csv" | sha256sum -c -
if [[ "${1:-audit}" == full ]]; then
    for policy in observe sjgg fifo_parallel fifo_adaptive pressure_parallel pressure_adaptive pressure_menu; do
        step workload.py "$policy" "$out/$policy"
    done
    step hpc2n.py "$out/hpc" > "$out/hpc.log" 2>&1
    cp "$out/hpc.log" "$out/hpc/"
else
    cp -r results/. "$out/"
fi
export SZC_CALLS="$out/calls.jsonl"
if [[ "${SZC_LIVE:-0}" == 1 ]]; then
    export SZC_CALLS="$out/new_calls.jsonl"
    curl -fsS "http://127.0.0.1:${PORT:-18479}/api/ps" > "$out/resident.json"
else
    cp -f results/calls.jsonl "$out/calls.jsonl"
fi
step matched.py "$out/observe/arrivals.jsonl" "$out/fifo.jsonl" fifo pressure
step matched.py "$out/observe/arrivals.jsonl" "$out/qwen.jsonl" qwen
if [[ "$SZC_CALLS" != "$out/calls.jsonl" ]]; then cp "$SZC_CALLS" "$out/calls.jsonl"; fi
step replay_step.py "$out"
step audit.py "$out"
step redirect.py "$out"
step fit_first.py "$out"
if [[ "${1:-audit}" != snapshots ]]; then step full_run.py "$out"; step verify_records.py "$out"; fi
if [[ "${SZC_LIVE:-0}" != 1 ]]; then
    for f in matched.csv pai_redirect.csv hpc2n.csv hpc2n_redirect.csv firstfit.csv closed_loop.csv tenants.csv; do
        if [[ "${1:-audit}" == snapshots && ( "$f" == closed_loop.csv || "$f" == tenants.csv ) ]]; then continue; fi
        diff -q "results/$f" "$out/$f"
    done
fi
echo "Finished in $out"
