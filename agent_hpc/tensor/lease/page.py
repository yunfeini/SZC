"""Generate a stand-alone local view with no external scripts."""

import csv
import json
import sys
from pathlib import Path


def build(root):
    def rows(name):
        with (root / (name + ".csv")).open() as f:
            return list(csv.DictReader(f))

    data = {
        k: rows(k)
        for k in (
            "summary",
            "queue",
            "curves",
            "frontier",
            "split/replay",
            "split/accuracy",
        )
    }
    html = Path(__file__).with_name("view.html").read_text()
    (root / "explore.html").write_text(
        html.replace(
            "/*PAYLOAD*/", json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
        )
    )


if __name__ == "__main__":
    build(Path(sys.argv[1]))
