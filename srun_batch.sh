#!/bin/bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$SCRIPT_DIR"

if [[ ! -f fds_template/job.sbatch ]]; then
    printf 'Template job not found: %s/fds_template/job.sbatch\n' "$SCRIPT_DIR" >&2
    exit 1
fi
if ! command -v sbatch >/dev/null 2>&1; then
    printf 'sbatch not found; run this script on a Slurm login node\n' >&2
    exit 127
fi

for openfoam_ranks in 8 16; do
    for fds_ranks in 8 16; do
        workdir="fds_${openfoam_ranks}_${fds_ranks}"

        if [[ ! -d "$workdir" ]]; then
            cp -a -- fds_template "$workdir"
        fi

        mkdir -p -- "$workdir/logs" "$workdir/output"

        sed -i \
            -E "s/export ALGO_CONFIG='[^']*'/export ALGO_CONFIG='{\"openfoam_ranks\":${openfoam_ranks},\"fds_ranks\":${fds_ranks}}'/;" \
            "$workdir/job.sbatch"
        cpus_per_task=$((openfoam_ranks + fds_ranks + 1))
        sed -i \
            -E "s/^#SBATCH --cpus-per-task=.*/#SBATCH --cpus-per-task=${cpus_per_task}/" \
            "$workdir/job.sbatch"

        printf 'Submitting %s (OpenFOAM: %d, FDS: %d)\n' \
            "$workdir" "$openfoam_ranks" "$fds_ranks"
        (
            cd -- "$workdir"
            sbatch job.sbatch
        )
    done
done

