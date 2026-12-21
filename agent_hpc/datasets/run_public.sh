#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-3}"
export CUDA_PATH="${CUDA_PATH:-/usr/local/cuda-12.9}"
export LD_LIBRARY_PATH="$CUDA_PATH/lib64:${LD_LIBRARY_PATH:-}"
export PYTHONPATH="${SZC_DATA_CACHE:-$HOME/.cache/szc-sparse}/cupy:${PYTHONPATH:-}"
exec nice -n 10 ../../../.venv/bin/python -B public.py "$1"
