#!/bin/bash
# 行人仿真核数/线程数对比：ped_threads_template -> ped_cores_<N> -> sbatch
#   CORES_LIST="1 2 4 8 16" REPEATS=3 POPULATION=1000 ./srun_batch_pedestrian.sh
#   DRY_RUN=1 ./srun_batch_pedestrian.sh        # 只打印将执行的 sbatch 命令
#   CHAIN=0 ./srun_batch_pedestrian.sh          # 不排队，所有配置并行（计时不可比）
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$SCRIPT_DIR"

TEMPLATE=${TEMPLATE:-ped_threads_template}
CORES_LIST=${CORES_LIST:-"1 2 4 8 16"}
REPEATS=${REPEATS:-3}
POPULATION=${POPULATION:-1000}
TIMEOUT_SECONDS=${TIMEOUT_SECONDS:-3600}
CHAIN=${CHAIN:-1}
DRY_RUN=${DRY_RUN:-0}

if [[ ! -f "$TEMPLATE/job.sbatch" ]]; then
    printf 'Template job not found: %s/%s/job.sbatch\n' "$SCRIPT_DIR" "$TEMPLATE" >&2
    exit 1
fi
if [[ ! -f "$TEMPLATE/input/case.json" ]]; then
    printf 'Template input not found: %s/%s/input/case.json\n' "$SCRIPT_DIR" "$TEMPLATE" >&2
    exit 1
fi
for value in "$REPEATS" "$POPULATION" "$TIMEOUT_SECONDS"; do
    if ! [[ "$value" =~ ^[1-9][0-9]*$ ]]; then
        printf 'Expected a positive integer, got: %s\n' "$value" >&2
        exit 64
    fi
done
if [[ "$DRY_RUN" != 1 ]] && ! command -v sbatch >/dev/null 2>&1; then
    printf 'sbatch not found; run this script on a Slurm login node\n' >&2
    exit 127
fi

previous=""
for cores in $CORES_LIST; do
    if ! [[ "$cores" =~ ^[1-9][0-9]*$ ]]; then
        printf 'Invalid core count: %s\n' "$cores" >&2
        exit 64
    fi
    workdir="ped_cores_${cores}"

    if [[ ! -d "$workdir" ]]; then
        cp -a -- "$TEMPLATE" "$workdir"
    fi
    mkdir -p -- "$workdir/logs" "$workdir/output"
    if [[ -n "$(ls -A -- "$workdir/output")" ]]; then
        printf 'Warning: %s/output is not empty; old attempts will mix into the summary\n' "$workdir" >&2
    fi

    sed -i -E \
        -e "s/^#SBATCH --job-name=.*/#SBATCH --job-name=pedestrian-cores-${cores}/" \
        -e "s/^#SBATCH --cpus-per-task=.*/#SBATCH --cpus-per-task=${cores}/" \
        -e "s/^export PED_CORES=.*/export PED_CORES=${cores}/" \
        -e "s/^export PED_REPEATS=.*/export PED_REPEATS=${REPEATS}/" \
        -e "s/^export ALGO_CONFIG='[^']*'/export ALGO_CONFIG='{\"population\":${POPULATION},\"timeout_seconds\":${TIMEOUT_SECONDS}}'/" \
        "$workdir/job.sbatch"

    dependency=()
    if [[ "$CHAIN" == 1 && -n "$previous" && "$DRY_RUN" != 1 ]]; then
        dependency=(--dependency=afterany:"$previous")
    fi

    printf 'Submitting %s (cores: %s, repeats: %s)\n' "$workdir" "$cores" "$REPEATS"
    if [[ "$DRY_RUN" == 1 ]]; then
        if (( ${#dependency[@]} > 0 )); then
            printf '  sbatch %s job.sbatch (in %s)\n' "${dependency[*]}" "$workdir"
        else
            printf '  sbatch job.sbatch (in %s)\n' "$workdir"
        fi
        previous="dry-run-${cores}"
        continue
    fi

    jobid=$(cd -- "$workdir" && sbatch --parsable "${dependency[@]}" job.sbatch)
    jobid=${jobid%%;*}
    printf '  job %s\n' "$jobid"
    previous=$jobid
done

printf 'After the jobs finish: python3 %s/summarize_pedestrian_threads.py\n' "$SCRIPT_DIR"
