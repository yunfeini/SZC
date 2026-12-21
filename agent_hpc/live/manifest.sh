#!/usr/bin/env bash
set -euo pipefail
cd "${1:?experiment directory}"
find . -type f ! -name SHA256SUMS -print0 | LC_ALL=C sort -z | xargs -0 sha256sum >SHA256SUMS
