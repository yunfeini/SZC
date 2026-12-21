"""Build a portable, local-only view of the paired evidence."""

import json
import sys
from pathlib import Path

from report import rows


def build(root):
    tables = {}
    for key, file in [
        ("main", "summary"),
        ("raw", "raw"),
        ("effect", "controls/effects"),
        ("control", "controls/summary"),
    ]:
        data = rows(root / (file + ".csv"))
        tables[key] = [
            {
                a: (
                    v
                    if a in ["source", "priority", "policy", "trace"]
                    else json.loads(v)
                )
                for a, v in row.items()
            }
            for row in data
        ]
    template = Path(__file__).with_name("view.html").read_text()
    (root / "explore.html").write_text(
        template.replace("@@DATA@@", json.dumps(tables, separators=(",", ":")))
    )


if __name__ == "__main__":
    build(Path(sys.argv[1]))
