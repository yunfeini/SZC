#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scale/env.sh
out="${1:?evidence directory}"
"$py" -B - "$out" <<'PY'
import sys
sys.path.insert(0, "scale")
from pathlib import Path
import report, witness, panel_check, page
root=Path(sys.argv[1])
report.run(root)
witness.show(root)
panel_check.run(root,root)
page.build(root)
PY
node scale/test.js "$out/explore.html"
