#!/usr/bin/env bash
unset PYTHONOPTIMIZE
export PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 BLIS_NUM_THREADS=1
export LAB_GPU="${LAB_GPU:-3}" CUDA_PATH="${CUDA_PATH:-/usr/local/cuda-12.9}"
export CUDA_VISIBLE_DEVICES="$LAB_GPU" LD_LIBRARY_PATH="$CUDA_PATH/lib64:${LD_LIBRARY_PATH:-}"
export ACCASIM="$HOME/.cache/szc-accasim/2a3c0e03ce770eddd4cb02b95ba84ebb552ea35b"
export PAI_SIM="$PWD/../../../clusterdata/cluster-trace-gpu-v2020/simulator"
export PYTHONPATH="$HOME/.cache/szc-sparse/cupy:$PWD/../experiments"
export py="$PWD/../../../.venv/bin/python" tr="$HOME/.cache/szc-pai-venv/bin/python"
