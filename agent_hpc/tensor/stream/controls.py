"""Two actions after preflight: switch quota or switch tenant. Keep the same arrival model."""

import csv
import gzip
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

from input import D, dump
from report import parse, rows


def process(root):
    baseline = {parse(x): x for x in rows(root / "runs.csv")}
    with gzip.open(root / "tenants.csv.gz", "rt") as f:
        old = defaultdict(dict)
        for x in csv.DictReader(f):
            if x["priority"] == "fifo" and x["rate"] == "2":
                old[parse(x)][int(x["uid"])] = (int(x["done"]), int(x["expired"]))
    ctr = root / "controls"
    test = defaultdict(dict)
    with gzip.open(ctr / "tenants.csv.gz", "rt") as f:
        for x in csv.DictReader(f):
            test[parse(x)][int(x["uid"])] = (int(x["done"]), int(x["expired"]))
    data = {parse(x): x for x in rows(ctr / "runs.csv")}
    assert len(data) == len(test) == 9 * D["rotations"] * 4
    result = []
    pairs = []
    for src, p, k in D["scenarios"]:
        for r in range(D["rotations"]):
            prefix = src, p, k, r
            for priority, arm in [
                ("fifo", a) for a in ("fixed", "quota", "outside", "four", "replan")
            ] + [("age", a) for a in ("menu", "stop", "backup", "replan")]:
                key = (*prefix, priority, arm, 2.0)
                x = data[key]
                if arm == "replan" and priority == "fifo":
                    assert x == baseline[key] and test[key] == old[key]
                ref = (*prefix, "fifo", arm if priority == "age" else "replan", 2.0)
                rates = []
                up = down = 0
                assert test[key].keys() == old[ref].keys()
                for u, (done, lost) in test[key].items():
                    prev, missed = old[ref][u]
                    assert done + lost == prev + missed and min(done, lost) >= 0
                    rates.append(done / (done + lost))
                    up += done > prev
                    down += done < prev
                assert sum(d for d, l in test[key].values()) == int(x["served"])
                pairs.append(
                    {
                        "source": src,
                        "period": p,
                        "rotation": r,
                        "priority": priority,
                        "policy": arm,
                        "served": int(x["served"]),
                        "paid": float(x["paid"]),
                        "p95": float(x["p95"]),
                        "macro": 100 * mean(rates),
                        "jain": mean(rates) ** 2 / mean(t * t for t in rates),
                        "up": up,
                        "down": down,
                        "delta": int(x["served"]) - int(baseline[ref]["served"]),
                    }
                )
            a, b, c, d = [
                int(data[(*prefix, "fifo", arm, 2.0)]["served"])
                for arm in ("fixed", "quota", "outside", "replan")
            ]
            shortlist = int(data[(*prefix, "fifo", "four", 2.0)]["served"])
            result.append(
                {
                    "source": src,
                    "period": p,
                    "rotation": r,
                    "fixed": a,
                    "quota": b,
                    "outside": c,
                    "full": d,
                    "four": shortlist,
                    "quota_only": b - a,
                    "tenant_only": c - a,
                    "tenant_after_quota": d - b,
                    "quota_after_tenant": d - c,
                    "interaction": d - c - b + a,
                    "full_minus_four": d - shortlist,
                }
            )
    dump(ctr / "factorial.csv", result)
    dump(ctr / "paired.csv", pairs)
    for name, records, keys in [
        ("summary", pairs, ["source", "period", "priority", "policy"]),
        ("effects", result, ["source", "period"]),
    ]:
        grouped = defaultdict(list)
        for x in records:
            grouped[tuple(x[k] for k in keys)].append(x)
        output = []
        for g in grouped.values():
            x = {
                k: (g[0][k] if k in keys else round(mean(r[k] for r in g), 5))
                for k in g[0]
                if k != "rotation"
            }
            if name == "effects":
                for col in [
                    "full_minus_four",
                    "tenant_after_quota",
                    "quota_after_tenant",
                ]:
                    for sign in [-1, 1]:
                        x[col + ("_loss" if sign < 0 else "_win")] = sum(
                            r[col] * sign > 0 for r in g
                        )
            output.append(x)
        dump(ctr / (name + ".csv"), output)
    print("52 paired checks of the original policy passed. Extra controls:", len(data))


if __name__ == "__main__":
    process(Path(sys.argv[1]))
