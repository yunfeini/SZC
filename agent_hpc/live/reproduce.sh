#!/usr/bin/env bash
# New requests and new executions. Never reuse answers from another run.
set -euo pipefail
root="$(realpath -m "${1:?provide a new directory for the experiment}")"
cd "$(dirname "$0")"
mkdir "$root"
export LAB_GPU="${FIRST_GPU:-3}"
source env.sh
mkdir "$root/baselines"
{
    ../experiments/lab verify --out "$PWD/../experiments/evidence/smoke"
    "$py" -B ../paper/audit.py --check
    "$py" -B ../datasets/aslib.py "$root/baselines"
    ARCHIVED_SLURM=1 "$py" -B ../datasets/local_cases.py "$root/baselines"
    cp ../datasets/results/{device.json,solves.csv,sources.json} "$root/baselines/"
    "$py" -B ../datasets/summarize.py "$root/baselines"
} >"$root/baselines/check.log" 2>&1
./queue.sh "$root/pai"
"$tr" -B -W ignore::SyntaxWarning -u hpc.py "$root/hpc" >"$root/hpc.log" 2>&1
../experiments/build.sh "$root/simgrid"
"$py" -B -u collect.py "$root/trial" >"$root/collect.log" 2>&1
"$py" -B -u collect.py "$root/assisted" --tools >"$root/assisted.log" 2>&1
"$py" -B -u execute.py "$root" >"$root/execute.log" 2>&1
export LAB_GPU="${PILOT_GPU:-0}"
source env.sh
"$py" -B -u collect.py "$root/refined" --tools --pilot >"$root/refined.log" 2>&1
"$py" -B -u execute.py "$root" --pilot >"$root/refined-exec.log" 2>&1
"$py" -B -u correction.py "$root" >"$root/correction.log" 2>&1
"$py" -B -u assess.py "$root" --science-only >"$root/science.log" 2>&1
"$py" -B rule_a.py "$root" --collect
"$py" -B attribution.py "$root"
export LAB_GPU="${FIRST_GPU:-3}"
source env.sh
"$tr" -B -W ignore::SyntaxWarning -u queue_agent.py "$root/online" >"$root/online.log" 2>&1
"$tr" -B -W ignore::SyntaxWarning -u queue_agent.py "$root/feedback" --feedback >"$root/feedback.log" 2>&1
"$tr" -B -W ignore::SyntaxWarning -u queue_agent.py "$root/contrast" --contrast >"$root/contrast.log" 2>&1
"$py" -B assess.py "$root" --queue-only >"$root/queues.log" 2>&1
"$py" -B local_effects.py "$root"
"$py" -B event_queue.py ../pai/results/observe "$root"/pai/{00,01,10,11} >"$root/conformance.log"
./manifest.sh "$root"
