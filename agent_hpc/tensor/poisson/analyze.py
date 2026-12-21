"""Paired differences for the same arrivals, mapping, clock and budget."""

import csv
import gzip
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

from catalog import TR, lines, load, read, write
from spec import MB, D, widths


def avg(a):
    return round(mean(a), 6)


def profile(root):
    rows = read(root / "static.csv")
    coverage = []
    for k in ("menu", "compact", "pair", "library"):
        cases = [x for x in rows if x["menu"] == k]
        coverage.append(
            {
                "menu": k,
                "plans": sum(
                    len(x["widths"].split("|")) for x in cases if x["trial"] == "0"
                ),
                "eligible": sum(
                    int(x["base"]).bit_count() for x in cases if x["trial"] == "0"
                ),
                "passed": sum(int(x["accepted"]).bit_count() for x in cases),
                "registration_s_per_grid": round(
                    sum(float(x["registration_s"]) for x in cases) / 13, 6
                ),
            }
        )
    write(root / "coverage.csv", coverage)
    table = {
        (x["role"], x["trial"], x["n"], x["width"]): x
        for x in lines(root / "measurements.jsonl")
    }
    paths = read(root / "paths.csv")
    # Post-hoc sensitivity, per (grid, quota), no trace weighting. Count deadline points, not jobs.
    sweep = []
    for n, c in D["grids"]:
        sec = {
            int(x["width"]): float(x["calibration_s"])
            for x in paths
            if int(x["n"]) == n
        }
        for q in D["quotas"]:
            ok = [
                w
                for w in widths(n)
                if all(
                    table["calibration", t, n, w]["peak"] <= q * MB for t in range(3)
                )
            ]
            if not ok:
                continue
            assert 1 in ok
            fast = min(ok, key=lambda w: (sec[w], w))
            row = {
                "n": n,
                "quota": q,
                "fastest": fast,
                "compact_ms": round(sec[1] * 1000, 3),
                "library_ms": round(sec[fast] * 1000, 3),
            }
            for name, w in [("compact", 1), ("library", fast)]:
                admitted = [i for i in range(50, 1001) if sec[w] <= i / 1000]
                passed = 0
                for t in range(3):
                    x = table["service", t, n, w]
                    passed += sum(
                        x["peak"] <= q * MB and x["seconds"] <= i / 1000
                        for i in admitted
                    )
                row[name + "_offers"] = len(admitted)
                row[name + "_passed"] = passed
            sweep.append(row)
    write(root / "sweep.csv", sweep)


def compare(root):
    profile(root)
    summaries = []
    effects = []
    search = []
    idx = {}
    for a in ("primary", "shape", "tensor"):
        data = read(TR / "runs.csv" if a == "tensor" else root / a / "runs.csv")
        if a == "tensor":
            data = [x for x in data if x["priority"] == "fifo" and x["rate"] == "2"]
        for x in data:
            idx[a, x["source"], int(x["period"]), int(x["rotation"]), x["policy"]] = x
        if a == "tensor":
            continue
        assert len(data) == 624
        grouped = defaultdict(dict)
        with gzip.open(root / a / "users.csv.gz", "rt") as f:
            for x in csv.DictReader(f):
                owner = x["source"], int(x["period"]), int(x["rotation"]), x["policy"]
                grouped[owner][int(x["uid"])] = (int(x["done"]), int(x["expired"]))
        for key, by_user in grouped.items():
            x = idx[(a, *key)]
            assert sum(z[0] for z in by_user.values()) == int(x["served"]) and sum(
                map(sum, by_user.values())
            ) == int(x["submitted"])
        for s, p, k in load(TR / "design.json")["scenarios"]:
            meta = {"info": a, "source": s, "period": p, "slots": k}

            def v(r, name, s=s, p=p, a=a):
                return int(idx[a, s, p, r, name]["served"])

            for name in dict.fromkeys(x["policy"] for x in data):
                rows = [idx[a, s, p, r, name] for r in range(13)]
                row = {**meta, "policy": name}
                for field in (
                    "submitted",
                    "served",
                    "paid",
                    "p95",
                    "ticks",
                    "rounds",
                    "choices",
                    "late",
                    "changed",
                    "failed",
                    "local_gain",
                    "complement",
                    "hit",
                    "possible",
                    "strict",
                ):
                    row[field] = avg(float(x[field]) for x in rows)
                row["tenant_differences_vs_library"] = sum(
                    u != grouped[s, p, r, "library"][i]
                    for r in range(13)
                    for i, u in grouped[s, p, r, name].items()
                )
                summaries.append(row)
            for expr in (
                "quota-fixed",
                "outside-fixed",
                "replan-quota",
                "replan-outside",
                "replan-fixed",
                "replan-four",
                "replan-direct",
                "compact-replan",
                "library-compact",
                "interaction",
            ):
                positive, negative = (
                    (["replan", "fixed"], ["outside", "quota"])
                    if expr == "interaction"
                    else [[name] for name in expr.split("-")]
                )
                values = [
                    sum(v(r, name) for name in positive)
                    - sum(v(r, name) for name in negative)
                    for r in range(13)
                ]
                effects.append(
                    {
                        **meta,
                        "contrast": expr,
                        "mean": avg(values),
                        "min": min(values),
                        "max": max(values),
                        "wins": sum(z > 0 for z in values),
                        "losses": sum(z < 0 for z in values),
                    }
                )
    write(root / "summary.csv", summaries)
    write(root / "effects.csv", effects)
    tab = {
        (x["info"], x["source"], int(x["period"]), int(x["rotation"]), x["policy"]): x
        for x in read(root / "search.csv")
    }
    assert len(tab) == 624
    for a in ("tensor", "primary", "shape"):
        for s, p, k in load(TR / "design.json")["scenarios"]:
            for policy in ("direct", "replan"):
                joint = [tab[a, s, p, r, policy + "_joint"] for r in range(13)]
                greedy = [tab[a, s, p, r, policy + "_greedy"] for r in range(13)]
                for r, x in enumerate(joint):
                    ref = idx[a, s, p, r, policy]
                    for field in (
                        "served",
                        "paid",
                        "complement",
                        "hit",
                        "local_gain",
                        "ticks",
                    ):
                        assert x[field] == ref[field], (field, x, ref)
                delta = [
                    int(x["served"]) - int(y["served"]) for x, y in zip(joint, greedy)
                ]
                row = {
                    "info": a,
                    "source": s,
                    "period": p,
                    "policy": policy,
                    "delta": avg(delta),
                    "wins": sum(z > 0 for z in delta),
                    "losses": sum(z < 0 for z in delta),
                    "min": min(delta),
                    "max": max(delta),
                }
                for label, cases in [("joint", joint), ("greedy", greedy)]:
                    for field in ["served", "paid", "complement", "hit", "local_gain"]:
                        row[label + "_" + field] = avg(float(x[field]) for x in cases)
                search.append(row)
    write(root / "joint.csv", search)


if __name__ == "__main__":
    compare(Path(sys.argv[1]))
