"""Post-hoc controls: fresh queue seeds with identical measurements, plus a template deletion."""

import random
import sys
from pathlib import Path

from inputs import draw, emit
from report import write
from summary import data

SEEDS = [96101, 96102, 96103, 96104, 96105]


def create(root):
    for mode in ["fresh", "omit4"]:
        with (root / f"{mode}-128.txt").open("w") as f:
            for i, seed in enumerate(SEEDS):
                for t in range(100):
                    profiles, owners, slots, windows = draw(seed, t, 128, "local")
                    if mode == "omit4":
                        rng = random.Random(f"{seed}:{t}:exclude")
                        profiles = [
                            n
                            if n != 4
                            else rng.choice([j for j in range(13) if j != 4])
                            for n in profiles
                        ]
                    emit(f, i * 100 + t, profiles, owners, slots, windows)


def analyze(root):
    results = []
    for mode in ["fresh", "omit4"]:
        for (m, h, d, r), arms in data(root, mode, 128).items():
            assert len(arms) == 8 and (m, h, d) == ("5", "8", "0")
            for (solver, phase), rows in arms.items():
                assert len(rows) == 500

                def sm(k, rows=rows):
                    return sum(float(x[k]) for x in rows)

                def diff(key, arms=arms, solver=solver, rows=rows):
                    ref = arms[solver, key]
                    assert all(
                        x["initial"] == y["initial"]
                        for x, y in zip(rows, ref, strict=True)
                    )
                    delta = [
                        int(x["gain"]) - int(y["gain"])
                        for x, y in zip(rows, ref, strict=True)
                    ]
                    cost = sum(float(y["paid_s"]) for y in ref)
                    matched = min(sm("paid_s"), cost) * (
                        sm("gain") / sm("paid_s")
                        - sum(int(y["gain"]) for y in ref) / cost
                    )
                    return {
                        key + "_delta": sum(delta),
                        key + "_wins": sum(v > 0 for v in delta),
                        key + "_losses": sum(v < 0 for v in delta),
                        key + "_matched": round(matched, 4),
                    }

                results.append(
                    dict(
                        mode=mode,
                        trial=r,
                        solver=solver,
                        phase=phase,
                        base=int(sm("base")),
                        gain=int(sm("gain")),
                        cost=round(sm("paid_s"), 4),
                        checks=int(sm("checks")),
                        late=int(sm("late")),
                        **diff("direct"),
                        **diff("staticcpu"),
                        **diff("shortlist"),
                    )
                )
    assert len(results) == 48
    write(root / "validation.csv", results)


if __name__ == "__main__":
    (create if sys.argv[2] == "inputs" else analyze)(Path(sys.argv[1]))
