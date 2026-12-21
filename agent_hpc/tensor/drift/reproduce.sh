#!/usr/bin/env bash
set -euo pipefail
root=$(realpath -m "${1:?new data directory}")
cd "$(dirname "$0")/.."
if [[ "${2:-}" == --gpu ]];then
  drift/collect.sh "$root"
else
  mkdir "$root"
  cp -a drift/evidence/{design.json,gpu0,gpu1,gpu2,gpu3} "$root/"
fi
drift/compute.sh "$root" --full
bash ../live/manifest.sh "$root"
