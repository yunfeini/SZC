#!/usr/bin/env bash
# Isolate the three pure-Python packages from the workspace's PyTorch installation.
set -euo pipefail
cd "$(dirname "$0")"
source env.sh
mkdir -p "$TENSOR_HOME/lib"
cp wheels.sha256 "$TENSOR_HOME/"
(
 cd "$TENSOR_HOME"
 if ! sha256sum -c --quiet wheels.sha256 2>/dev/null; then
    "$tr" -m pip download --only-binary=:all: --no-deps --dest . opt_einsum==3.4.0 cotengra==0.7.5 autoray==0.8.0
 fi
 sha256sum -c wheels.sha256
 while read -r digest file; do
    "$py" -B -m zipfile -e "$file" lib
 done < wheels.sha256
)
"$py" -B data.py
