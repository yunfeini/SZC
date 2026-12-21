"""Paired policy deltas and registration/online costs on full trajectories."""

import csv
import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from freeze import TR, D, read, write


def key(x):
    return x["source"], int(x["period"]), int(x["rotation"]), x["policy"], int(x["ttl"])


def avg(seq):
    return round(mean(seq), 6)


def summarize(root):
    rows = read(root / "runs.csv")
    data = {key(x): x for x in rows}
    assert len(data) == len(rows) == 52 * 49
    # Every matched baseline must retain the previous total cost and delivery count.
    prior = read(TR / "runs.csv") + read(TR / "controls/runs.csv")
    old = {
        (x["source"], int(x["period"]), int(x["rotation"]), x["policy"]): x
        for x in prior
        if x["priority"] == "fifo" and x["rate"] == "2"
    }
    oldstep = {
        (x["source"], int(x["period"]), int(x["rotation"])): x
        for x in read(Path("poisson/evidence/search.csv"))
        if x["info"] == "tensor" and x["policy"] == "replan_greedy"
    }
    count = 0
    for (src, p, r, k, t), x in data.items():
        if t != 0:
            continue
        prev = oldstep[src, p, r] if k == "step_replan" else old.get((src, p, r, k))
        if prev:
            assert all(
                x[v] == prev[v]
                for v in (
                    "paid",
                    "served",
                    "late",
                    "local_gain",
                    "complement",
                    "ticks",
                    "p95",
                    "hit",
                )
            ), (x, prev)
            count += 1
    assert count == 52 * 8
    people = defaultdict(dict)
    submissions = {
        s: Counter(
            int(x.split()[1]) for x in (TR / (s + ".txt")).read_text().splitlines()
        )
        for s in ("pai", "hpc")
    }
    with gzip.open(root / "users.csv.gz", "rt") as f:
        for x in csv.DictReader(f):
            k = key(x)
            u = int(x["uid"])
            v = int(x["done"])
            assert int(x["expired"]) + v == submissions[k[0]][u] and u not in people[k]
            people[k][u] = v
    for k, x in data.items():
        assert len(people[k]) == len(submissions[k[0]]) and sum(
            people[k].values()
        ) == int(x["served"])
        assert sum(submissions[k[0]].values()) == int(x["submitted"])
    summary = []
    effects = []
    for src, p, s in json.loads((TR / "design.json").read_text())["scenarios"]:
        meta = {"source": src, "period": p, "slots": s}

        def keys(name, t, src=src, p=p):
            return [(src, p, r, name, t) for r in range(13)]

        for name, t in dict.fromkeys((k[-2], k[-1]) for k in data):
            runs = [data[i] for i in keys(name, t)]
            record = {**meta, "policy": name, "ttl": t}
            for field in list(rows[0])[6:]:
                record[field] = avg(float(x[field]) for x in runs)
            summary.append(record)

        def compare(label, t, a, b, keys=keys, meta=meta):
            left = keys(*a)
            right = keys(*b)
            out = {**meta, "ttl": t, "effect": label}
            for v in ("served", "paid", "registration", "late", "asks", "hit", "p95"):
                delta = [
                    float(data[l][v]) - float(data[r][v]) for l, r in zip(left, right)
                ]
                out[v] = avg(delta)
                if v == "served":
                    out.update(
                        min=min(delta),
                        max=max(delta),
                        wins=sum(x > 0 for x in delta),
                        losses=sum(x < 0 for x in delta),
                    )
            changes = [
                [people[l][u] - people[r][u] for u in people[l]]
                for l, r in zip(left, right)
            ]
            out["more_users"] = avg(sum(x > 0 for x in g) for g in changes)
            out["fewer_users"] = avg(sum(x < 0 for x in g) for g in changes)
            effects.append(out)

        for t in D["durations"]:
            for other in ("fixed", "step_stop", "step_replan", "stop"):
                compare("replan-" + other, t, ("replan", t), (other, t))
            compare("replan-none", t, ("replan", t), ("replan", 0))
            compare("replan-static8", t, ("replan", t), ("static8", 0))
            if t:
                compare("hint-replan", t, ("hint", t), ("replan", t))
                compare("hint-hint_stop", t, ("hint", t), ("hint_stop", t))
                compare("hint-static8", t, ("hint", t), ("static8", 0))
                compare("hint_stop-static8", t, ("hint_stop", t), ("static8", 0))
            if t in (0, -1):
                for other in ("quota", "outside", "four"):
                    compare("replan-" + other, t, ("replan", t), (other, t))
        compare("replan-positive", -1, ("replan", -1), ("positive", -1))
        compare("positive-none", -1, ("positive", -1), ("replan", 0))
        for target, other in [
            ("refresh", "hint"),
            ("refresh", "static8"),
            ("refresh", "refresh_stop"),
            ("refresh_stop", "refresh_step"),
            ("refresh_stop", "hint_stop"),
            ("refresh_step", "static8"),
        ] + [("refresh", "warm" + str(t)) for t in range(3)]:
            compare(
                target + "-" + other,
                -1,
                (target, -1),
                (other, 0 if other.startswith(("warm", "static")) else -1),
            )
        compare("static8-menu", 0, ("static8", 0), ("menu", 0))
        compare("offline-static8", 0, ("offline", 0), ("static8", 0))
    # Separate the trace mapping which motivated the refresh experiment.
    held = []
    for src, p, s in json.loads((TR / "design.json").read_text())["scenarios"]:
        for r in range(13):
            a = data[src, p, r, "refresh", -1]
            b = data[src, p, r, "hint", -1]
            v = data[src, p, r, "static8", 0]
            z = data[src, p, r, "refresh_step", -1]
            held.append(
                {
                    "source": src,
                    "period": p,
                    "rotation": r,
                    "motivating_case": int((src, p, r) == ("hpc", 600, 10)),
                    "added": int(a["served"]) - int(b["served"]),
                    "delta_paid": round(float(a["paid"]) - float(b["paid"]), 6),
                    "vs_static8": int(a["served"]) - int(v["served"]),
                    "vs_step_stop": int(a["served"]) - int(z["served"]),
                    "retries": a["retries"],
                    "expanded": a["expanded"],
                }
            )
    write(root / "refresh.csv", held)
    write(root / "summary.csv", summary)
    write(root / "effects.csv", effects)
    print(
        len(data),
        "runs,",
        count,
        "baseline matches,",
        sum(map(len, people.values())),
        "user records",
    )


if __name__ == "__main__":
    summarize(Path(sys.argv[1]))
