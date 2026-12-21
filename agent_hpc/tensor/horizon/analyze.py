"""Fully paired contrasts, independent checks against contract and job-by-job accounting."""

import csv
import gzip
import hashlib
import json
import sys
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path
from statistics import fmean, median

from run import EXTRA, KEY, METRICS

sys.path.insert(0, str(Path("drift").resolve()))
from catalog import read, write

keys = KEY.split(",")
metrics = METRICS.split(",")
extra = EXTRA.split(",")
summed = [
    "saved",
    "lost",
    "earlier",
    "later",
    "lead",
    "lag",
    "better",
    "worse",
    "episodes",
    "pending_rounds",
]


def avg(v):
    return round(fmean(v), 8)


def distribution(y):
    return {
        "win": sum(d > 0 for d in y),
        "tie": y.count(0),
        "loss": sum(d < 0 for d in y),
        "minimum": min(y),
        "median": median(y),
        "maximum": max(y),
    }


def inputs(root):
    paths = [
        "horizon/" + f
        for f in [
            "design.json",
            "sim.cpp",
            "select.inc",
            "build.py",
            "run.py",
            "gates.py",
        ]
    ]
    paths += [
        "contract/memory.hpp",
        "contract/evidence/runs.csv",
        "contract/evidence/sequential.csv",
        "stream/evidence/pai.txt",
        "stream/evidence/hpc.txt",
        "stream/sim.cpp",
        "scale/search.cpp",
        "scale/bounded.cpp",
        "negotiate/replay.cpp",
        "reuse/stage.py",
        "reuse/memory.hpp",
        "../experiments/platform.xml",
        "drift/evidence/tables.txt",
        "drift/evidence/plans.csv",
        "drift/evidence/samples.csv",
    ]
    (root / "inputs.json").write_text(
        json.dumps(
            {f: hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in paths},
            indent=2,
        )
        + "\n"
    )
    (root / "design.json").write_bytes(Path("horizon/design.json").read_bytes())


def compare_old(runs):
    count = 0
    for solver, file in [("joint", "runs"), ("step", "sequential")]:
        for x in read(Path("contract/evidence") / (file + ".csv")):
            if (x["reserve"], x["cap"], x["condition"]) != ("0", "2", "dynamic") or x[
                "policy"
            ] not in ("direct", "always"):
                continue
            k = tuple(x[f] for f in keys[:6]) + ("3", "all")
            y = runs[k][solver]
            assert all(float(y[m]) == float(x[m]) for m in metrics), (x, y)
            count += 1
    assert count == 1248
    print("Matched", count, "reference trajectories")


def jobs(arr, period, h, changed):
    counter = Counter()
    net = Counter()
    pending = set()
    for job, (j, s) in changed.items():
        t, u = arr[job]
        first = t // period + 1
        deadline = first + h - 1
        assert j != s and all(not v or first <= v <= deadline for v in [j, s])
        if j and s:
            counter["earlier" if j < s else "later"] += 1
            counter["lead" if j < s else "lag"] += abs(j - s)
        else:
            counter["saved" if j else "lost"] += 1
            net[u] += 1 if j else -1
        left, right = sorted((j or deadline, s or deadline))
        pending.update(range(left, right))
    counter["better"] = sum(d > 0 for d in net.values())
    counter["worse"] = sum(d < 0 for d in net.values())
    counter["episodes"] = sum(t - 1 not in pending for t in pending)
    counter["pending_rounds"] = len(pending)
    counter["longest"] = max((end - t + 1 for t, end in intervals(pending)), default=0)
    return {k: counter[k] for k in summed + ["longest"]}


def intervals(mark):
    if not mark:
        return
    start = last = min(mark)
    for t in sorted(mark)[1:]:
        if t != last + 1:
            yield start, last
            start = t
        last = t
    yield start, last


def analyze(root):
    inputs(root)
    arr = {
        s: [
            tuple(map(int, x.split()))
            for x in Path(f"stream/evidence/{s}.txt").read_text().splitlines()
        ]
        for s in ("pai", "hpc")
    }
    runs = defaultdict(dict)
    for row in read(root / "runs.csv"):
        key = tuple(row[k] for k in keys)
        solver = row["solver"]
        assert solver not in runs[key] and int(row["submitted"]) == len(arr[key[0]])
        stats = {
            m: float(row[m]) if m in ("p95", "paid") else int(row[m])
            for m in metrics + extra
        }
        runs[key][solver] = stats
        assert (
            0
            <= stats["competitive"]
            <= stats["multi"]
            <= stats["available"]
            <= stats["ticks"]
        )
        assert (
            stats["visible_pairs"]
            == stats["raw_pairs" if key[-1] == "all" else "multi"]
        )
        assert stats["gap"] == stats["two_gap"] + stats["many_gap"]
        if key[-1] == "all":
            assert (
                stats["many_gap"] - stats["fifo_gap"]
                == stats["wide_joint"] - stats["wide_step"]
            )
        if solver == "step":
            assert stats["complement"] == stats["gap"] == 0
    assert len(runs) == 3744 and all(set(d) == {"joint", "step"} for d in runs.values())
    compare_old(runs)
    changes = defaultdict(dict)
    with gzip.open(root / "changes.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            k = tuple(row[m] for m in keys)
            job = int(row["job"])
            assert k in runs and job not in changes[k] and 0 <= job < len(arr[k[0]])
            changes[k][job] = (int(row["joint_tick"]), int(row["step_tick"]))
    pairs = []
    groups = defaultdict(dict)
    for k, d in runs.items():
        s, p, r, g, l, policy, h, mode = k
        j, w = d["joint"], d["step"]
        moved = jobs(arr[s], int(p), int(h), changes[k])
        assert moved["saved"] - moved["lost"] == j["served"] - w["served"]
        row = dict(zip(keys, k))
        for m in ["served", "paid", "failed", "tests", "exhausted", "ticks"]:
            row["joint_" + m] = j[m]
            row["step_" + m] = w[m]
            row[m] = round(j[m] - w[m], 8)
        row.update({m: j[m] for m in ["complement", "competitive"] + extra})
        row.update(moved)
        pairs.append(row)
        groups[s, policy, h, mode][r, g, l] = row
    write(root / "paired.csv", pairs)
    reps = list(product(map(str, range(13)), map(str, range(4)), map(str, range(3))))
    assert len(groups) == 24 and all(set(v) == set(reps) for v in groups.values())
    summary = []
    for key, case in groups.items():
        vals = list(case.values())
        y = [v["served"] for v in vals]
        info = dict(zip(["source", "policy", "chances", "access"], key))
        summary.append(
            dict(
                **info,
                n=len(y),
                **{m: avg(v[m] for v in vals) for m in vals[0] if m not in keys},
                **distribution(y),
                max_pool=max(v["largest"] for v in vals),
                max_pending=max(v["longest"] for v in vals),
                ties_with_swaps=sum(v["served"] == 0 and v["saved"] > 0 for v in vals),
            )
        )
    write(root / "summary.csv", summary)
    effects = []
    blocks = []
    for s, policy, mode in product(
        ("pai", "hpc"), ("direct", "always"), ("fifo", "hash")
    ):
        for tag, terms in [
            ("1", [("1", 1)]),
            ("3", [("3", 1)]),
            ("interaction", [("1", 1), ("3", -1)]),
        ]:
            info = {"source": s, "policy": policy, "restricted": mode, "contrast": tag}
            data = []
            for rep in reps:
                block = {}
                for m in [
                    "served",
                    "joint_served",
                    "step_served",
                    "paid",
                    "failed",
                    "joint_paid",
                    "step_paid",
                    "saved",
                    "lost",
                    "earlier",
                    "later",
                    "visible_pairs",
                    "complement",
                    "gap",
                ]:
                    block[m] = round(
                        sum(
                            sign
                            * (
                                groups[s, policy, h, "all"][rep][m]
                                - groups[s, policy, h, mode][rep][m]
                            )
                            for h, sign in terms
                        ),
                        8,
                    )
                block["same_state"] = sum(
                    sign
                    * (
                        groups[s, policy, h, "all"][rep]["many_gap"]
                        - groups[s, policy, h, "all"][rep][mode + "_gap"]
                    )
                    for h, sign in terms
                )
                assert (
                    block["served"]
                    == block["joint_served"] - block["step_served"]
                    == block["saved"] - block["lost"]
                )
                blocks.append(
                    dict(**info, rotation=rep[0], gpu=rep[1], split=rep[2], **block)
                )
                data.append(block)
            y = [v["served"] for v in data]
            effects.append(
                dict(
                    **info,
                    n=len(y),
                    **{m: avg(v[m] for v in data) for m in data[0]},
                    **distribution(y),
                    **{
                        f"gpu{g}": avg(v for rep, v in zip(reps, y) if rep[1] == str(g))
                        for g in range(4)
                    },
                )
            )
    write(root / "effects.csv", effects)
    write(root / "blocks.csv", blocks)
    print(
        len(pairs),
        "paired trajectories;",
        sum(map(len, changes.values())),
        "request differences",
    )


if __name__ == "__main__":
    analyze(Path(sys.argv[1]))
