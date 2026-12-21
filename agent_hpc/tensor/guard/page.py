"""Produce an offline, denominator-preserving view of action sweeps and decisions."""

import csv
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(file):
    with (root / file).open() as f:
        return list(csv.DictReader(f))


def combined(file):
    return read("online/" + file) + read("middle/" + file)


data = {
    "bounds": read("contracts.csv"),
    "held": read("holdout.csv"),
    "grid": read("grid.csv"),
    "outcomes": combined("summary.csv"),
    "windows": combined("windows.csv"),
    "names": [[r["a"], r["b"]] for r in json.loads((root / "frozen.json").read_text())],
}
template = Path(__file__).with_name("view.html").read_text()
(root / "explore.html").write_text(
    template.replace(
        "/*DATA*/",
        json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace(
            "</", "<\\/"
        ),
    )
)
