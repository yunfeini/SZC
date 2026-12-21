"""Render the local interactive budget experiment."""

import json
import sys
from pathlib import Path

from report import read


def run(root):
    rows = read(root / "cap.csv")
    assert len(rows) == 210
    tpl = Path(__file__).with_name("view.html").read_text()
    (root / "explore.html").write_text(
        tpl.replace("@@ROWS@@", json.dumps(rows, separators=(",", ":")))
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
