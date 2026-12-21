"""Validate the frozen tenant rows and compute paired contrasts within the same replay."""

import csv
import gzip
import hashlib
import json
import sys
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path
from statistics import fmean, median

from run import HEAD, KEY, USERS

sys.path[:0] = [str(Path(d).resolve()) for d in ("stream", "drift")]
from audit import mix
from catalog import read, write

fields = KEY.split(",")
metrics = HEAD.split(",")[9:]
tenant = [
    "done",
    "expired",
    "exposed",
    "certified",
    "failed",
    "tests",
    "direct",
    "denied",
    "paid",
    "exhausted",
    "tenants",
    "affected",
]
roles = ["retry", "limited", "verified"]
arms = ["withdraw", "always", "direct", "last", "backoff", "adaptive", "step", "retest"]
factors = ["direct", "last", "backoff", "adaptive"]
pairs = (
    [("adaptive", a) for a in arms if a != "adaptive"]
    + [(a, "direct") for a in ["backoff", "last", "retest", "always", "withdraw"]]
    + [("backoff", "withdraw"), ("adaptive", "direct", "last", "backoff")]
)


def avg(v):
    return round(fmean(v), 7)


def inputs(root):
    files = [
        "contract/" + p
        for p in (
            "sim.cpp",
            "memory.hpp",
            "build.py",
            "design.json",
            "run.py",
            "pressure.py",
        )
    ]
    files += ["drift/evidence/" + p for p in ("tables.txt", "plans.csv", "samples.csv")]
    files += [
        "stream/evidence/pai.txt",
        "stream/evidence/hpc.txt",
        "scale/search.cpp",
        "scale/bounded.cpp",
        "negotiate/replay.cpp",
        "stream/sim.cpp",
        "reuse/stage.py",
        "reuse/memory.hpp",
        "../experiments/platform.xml",
    ]
    (root / "inputs.json").write_text(
        json.dumps(
            {p: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in files},
            indent=2,
        )
        + "\n"
    )
    (root / "design.json").write_bytes(Path("contract/design.json").read_bytes())


def analyze(root):
    inputs(root)
    counts = {
        s: Counter(
            int(line.split()[1])
            for line in Path(f"stream/evidence/{s}.txt").read_text().splitlines()
        )
        for s in ("pai", "hpc")
    }
    run_data = read(root / "runs.csv")
    assert len(run_data) == 12480
    groups = defaultdict(dict)
    byrole = defaultdict(list)
    movements = defaultdict(list)
    joint = []
    n = 0
    people = {}
    with gzip.open(root / "users.csv.gz", "rt") as f:
        reader = csv.reader(f)
        assert next(reader) == USERS.split(",")
        for x, (key, rows) in zip(
            run_data, groupby(reader, lambda a: a[:9]), strict=True
        ):
            assert [x[k] for k in fields] == key
            s, period, r, g, h, b, l, c, p = key
            assert (
                int(period) == {"pai": 60, "hpc": 600}[s]
                and h in ("0", "20")
                and (b == "2" or (s == "pai" and c == "dynamic" and b in ("1", "8")))
            )
            case = s, period, h, b, c
            rep = int(r), int(g), int(l)
            cur = groups[case].setdefault(rep, {})
            assert p not in cur
            cur[p] = {k: float(x[k]) for k in metrics}
            if p == ("withdraw" if b == "2" else "direct"):
                people = {}
            totals = [[0] * len(tenant) for _ in roles]
            people[p] = jobs = []
            limit = int(b)
            for a in rows:
                u, role, done, lost, ex, cert, fail, tests, direct, denied = map(
                    int, a[9:19]
                )
                paid = float(a[-1])
                assert (
                    len(jobs) == u
                    and counts[s][u] == done + lost
                    and role == (mix(u + 83129) % 3 + rep[2]) % 3
                )
                assert (
                    0 <= cert <= ex
                    and 0 <= fail <= ex
                    and denied <= tests
                    and 0 <= paid <= 8 * tests
                )
                assert role != 1 or fail <= limit
                assert role != 2 or (cert == ex and direct == 0)
                if p == "always":
                    assert cert == ex and not direct
                eligible = (mix(u + 1931) % 13 + rep[0]) % 13 in (2, 6, 11)
                assert eligible or ex + tests + direct == 0
                jobs.append((role, done))
                row = totals[role]
                for i, v in enumerate(
                    (
                        done,
                        lost,
                        ex,
                        cert,
                        fail,
                        tests,
                        direct,
                        denied,
                        paid,
                        role == 1 and fail == limit,
                        1,
                        int(fail > 0),
                    )
                ):
                    row[i] += v
                n += 1
            assert len(jobs) == len(counts[s])
            total = dict(zip(tenant, map(sum, zip(*totals))))
            assert total["done"] + total["expired"] == int(x["submitted"]) and total[
                "done"
            ] == int(x["served"])
            for k in (
                "exposed",
                "certified",
                "failed",
                "tests",
                "direct",
                "paid",
                "exhausted",
            ):
                assert abs(total[k] - float(x[k])) < 1e-5
            for i, t in enumerate(totals):
                byrole[case + (p, roles[i])].append(t)
            if p == ("retest" if b == "2" else "adaptive"):
                for a, q in [
                    ("adaptive", "direct"),
                    ("adaptive", "step"),
                    ("adaptive", "backoff"),
                    ("backoff", "direct"),
                    ("retest", "direct"),
                ]:
                    if q not in people or a not in people:
                        continue
                    changes = [[], [], []]
                    for (role, v), (other, w) in zip(people[a], people[q], strict=True):
                        assert role == other
                        changes[role].append(v - w)
                    if q == "step":
                        v1, v2 = cur[a], cur[q]
                        delta = [v for group in changes for v in group]
                        assert sum(delta) == v1["served"] - v2["served"]
                        joint.append(
                            {
                                "source": s,
                                "period": period,
                                "reserve": h,
                                "condition": c,
                                "rotation": r,
                                "gpu": g,
                                "split": l,
                                "epochs": int(v1["ticks"]),
                                "competitive": int(v1["competitive"]),
                                "complement": int(v1["complement"]),
                                "delta": sum(delta),
                                "better": sum(v > 0 for v in delta),
                                "worse": sum(v < 0 for v in delta),
                                "failure_delta": int(v1["failed"] - v2["failed"]),
                                "paid_delta": round(v1["paid"] - v2["paid"], 7),
                            }
                        )
                    for i, y in enumerate(changes):
                        movements[case + (a + "-" + q, roles[i])].append(
                            (
                                sum(y),
                                sum(k > 0 for k in y),
                                sum(k < 0 for k in y),
                                min(y),
                                max(y),
                            )
                        )
    assert len(joint) == 1248
    write(root / "joint.csv", joint)
    summary = []
    effects = []
    names = ["source", "period", "reserve", "cap", "condition"]
    assert len(groups) == 12
    for case, reps in groups.items():
        info = dict(zip(names, case))
        assert set(reps) == {
            (r, g, l) for r in range(13) for g in range(4) for l in range(3)
        }
        policies = arms if case[3] == "2" else factors
        assert all(list(w) == policies for w in reps.values())
        for p in policies:
            summary.append(
                dict(
                    **info,
                    policy=p,
                    n=len(reps),
                    **{k: avg(x[p][k] for x in reps.values()) for k in metrics},
                )
            )
        for terms in pairs:
            if not set(terms) <= set(policies):
                continue
            sign = [1, -1] if len(terms) == 2 else [1, 1, -1, -1]
            contrast = "-".join(terms) if len(terms) == 2 else "interaction"
            vals = {
                k: [
                    sum(d * x[p][k] for d, p in zip(sign, terms)) for x in reps.values()
                ]
                for k in metrics
            }
            y = vals["served"]
            effects.append(
                dict(
                    **info,
                    contrast=contrast,
                    n=len(y),
                    **{k: avg(v) for k, v in vals.items()},
                    win=sum(v > 0 for v in y),
                    tie=y.count(0),
                    loss=sum(v < 0 for v in y),
                    minimum=min(y),
                    median=median(y),
                    maximum=max(y),
                    **{
                        f"gpu{g}": avg(v for rep, v in zip(reps, y) if rep[1] == g)
                        for g in range(4)
                    },
                )
            )
    write(root / "summary.csv", summary)
    write(root / "effects.csv", effects)
    write(
        root / "roles.csv",
        [
            dict(
                zip(
                    names + ["policy", "role"] + tenant, [*key, *map(avg, zip(*values))]
                )
            )
            for key, values in byrole.items()
        ],
    )
    write(
        root / "movement.csv",
        [
            dict(
                zip(
                    names
                    + [
                        "contrast",
                        "role",
                        "done",
                        "better",
                        "worse",
                        "min_one",
                        "max_one",
                    ],
                    [
                        *key,
                        *map(avg, list(zip(*values))[:3]),
                        min(v[3] for v in values),
                        max(v[4] for v in values),
                    ],
                )
            )
            for key, values in movements.items()
        ],
    )
    print("Checked", n, "tenant rows in", len(run_data), "runs")


if __name__ == "__main__":
    analyze(Path(sys.argv[1]))
