"""Recompute the key paired results from frozen evidence, with the standard library."""

import csv
import re
import statistics
from collections import defaultdict
from pathlib import Path

root = Path(__file__).resolve().parent
base = root.parent.parent
md = (root / "README.md").read_text()


def rows(name):
    with (base / name).open() as f:
        return list(csv.DictReader(f))


s = rows("plan_lab/compose01/sessions.csv")
assert len(s) == 12 and [
    sum(int(x[m]) for x in s) for m in ["valid", "live", "won"]
] == [9, 3, 3]
assert round(statistics.median(float(x["generation_s"]) for x in s), 3) == 2.119
for x in rows("tensor/scale/evidence/summary.csv"):
    if (
        x["mode"] == "local"
        and x["menu"] == "5"
        and x["n"] in ["8", "16", "32", "64", "128"]
    ):
        assert (
            "|"
            + "|".join(
                x[k]
                for k in (
                    "n",
                    "any_pair",
                    "strict",
                    "joint_strict_hit",
                    "greedy_gain",
                    "joint_gain",
                )
            )
            + "|"
            in md
        )
h = "tensor/horizon/evidence/"


def key(x):
    return tuple(
        x[k]
        for k in ("source", "policy", "rotation", "gpu", "split", "chances", "access")
    )


runs = rows(h + "runs.csv")
gates = rows(h + "gates.csv")
assert len(runs) == 7488 and len(gates) == 2496
index = {(key(x), x["solver"]): x for x in runs}
main = defaultdict(dict)
for (k, m), x in index.items():
    if m == "joint":
        s, p, r, g, l, t, a = k
        main[s, p, t, a][r, g, l] = int(x["served"]) - int(index[k, "step"]["served"])
for s, p in [
    ("pai", "direct"),
    ("hpc", "direct"),
    ("pai", "always"),
    ("hpc", "always"),
]:
    cells = [main[s, p, t, a] for t in ["1", "3"] for a in ("fifo", "all")]
    assert all(len(c) == 156 and c.keys() == cells[0].keys() for c in cells)
    changes = [cells[1][k] - cells[0][k] - cells[3][k] + cells[2][k] for k in cells[0]]
    result = statistics.mean(changes)
    vals = [statistics.mean(c.values()) for c in cells]
    label = (
        f"|{vals[0]:.3f} → {vals[1]:.3f}|{vals[2]:.3f} → {vals[3]:.3f}|"
        + (f"{result:.3f}" if result else "0").replace("-", "−")
        + "|"
    )
    assert label in md, label
    print(s, p, label)
cases = [x for x in gates if x["solver"] == "gate"]
assert len(cases) == len({key(x) for x in cases}) == 1248
for x in cases:
    assert all(
        x[k] == index[key(x), "joint"][k]
        for k in ("served", "paid", "failed", "exhausted")
    )
assert [sum(int(x[m]) for x in cases) for m in ["multi", "triggers", "activated"]] == [
    192973,
    71864,
    4359,
]
assert max(int(x["largest"]) for x in runs) == 6
for path in re.findall(r"\]\(([^)]+)\)", md):
    if not path.startswith("https://"):
        assert (root / path).is_file(), path
print(
    "Verified paired interactions, fallback controls, scale table, solver pilot and local links."
)
