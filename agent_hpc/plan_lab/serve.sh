#!/usr/bin/env bash
# Start one local, offline instance, with the installed Ollama library.
set -eu
gpu="${1:-1}"
export CUDA_VISIBLE_DEVICES="$(nvidia-smi -i "$gpu" --query-gpu=uuid --format=csv,noheader)"
test -n "$CUDA_VISIBLE_DEVICES"
export OLLAMA_HOST="127.0.0.1:${PORT:-18479}"
export OLLAMA_MODELS="${OLLAMA_MODELS:-/usr/share/ollama/.ollama/models}"
export OLLAMA_NOPRUNE=1 OLLAMA_NO_CLOUD=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1
export OLLAMA_VULKAN=0 VK_DRIVER_FILES=/dev/null GGML_VK_VISIBLE_DEVICES=-1
exec ollama serve
