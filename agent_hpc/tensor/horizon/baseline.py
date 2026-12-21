"""Compare simple online fallbacks with step and joint under the same hard constraints."""

import sys
from collections import defaultdict
from pathlib import Path

from analyze import avg, distribution, keys, read, write


def analyze(root):
    pairs = {
        tuple(x[k] for k in keys): x
        for x in read(root / "paired.csv")
        if x["access"] == "all"
    }
    bycase = defaultdict(list)
    seen = set()
    for x in read(root / "gates.csv"):
        key = tuple(x[k] for k in keys)
        ref = pairs[key]
        solver = x["solver"]
        assert solver in ("gate", "two") and (key, solver) not in seen
        seen.add((key, solver))
        assert 0 <= int(x["activated"]) <= int(x["triggers"]) <= int(x["multi"])
        case = x["source"], x["policy"], x["chances"], solver
        row = {
            k: float(x[k])
            for k in [
                "served",
                "failed",
                "paid",
                "exhausted",
                "multi",
                "triggers",
                "activated",
            ]
        }
        for k in ("served", "paid", "failed", "exhausted"):
            row["over_step_" + k] = row[k] - float(ref["step_" + k])
            row["joint_minus_" + k] = float(ref["joint_" + k]) - row[k]
        bycase[case].append(row)
    assert len(seen) == 2496 and len(bycase) == 16
    summary = []
    for case, rows in bycase.items():
        assert len(rows) == 156
        info = dict(zip(["source", "policy", "chances", "solver"], case))
        summary.append(
            dict(
                **info,
                n=len(rows),
                **{k: avg(x[k] for x in rows) for k in rows[0]},
                **distribution([x["joint_minus_served"] for x in rows]),
            )
        )
    write(root / "baseline.csv", summary)
    print("Checked", len(seen), "fallback replays")


if __name__ == "__main__":
    analyze(Path(sys.argv[1]))
