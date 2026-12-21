"""Use paired trace outcomes, not the sum of gate-local matching changes."""

import csv
import gzip
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from input import D, dump

ARGS = ["source", "period", "slots", "rotation", "priority", "policy", "rate"]


def parse(row):
    s, p, k, r, priority, arm, rate = (row[x] for x in ARGS)
    return s, int(p), int(k), int(r), priority, arm, float(rate)


def rows(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def show(root):
    info = json.loads((root / "sources.json").read_text())
    counts = {}
    for src in ["pai", "hpc"]:
        counts[src] = Counter(
            int(s.split()[1]) for s in (root / f"{src}.txt").read_text().splitlines()
        )
    people = defaultdict(dict)
    with gzip.open(root / "tenants.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            key = parse(row)
            uid, served, lost = (int(row[k]) for k in ("uid", "done", "expired"))
            assert (
                uid not in people[key]
                and served + lost == counts[key[0]][uid]
                and min(served, lost) >= 0
            )
            people[key][uid] = served
    records = {}
    for row in rows(root / "runs.csv"):
        k = parse(row)
        assert k not in records
        records[k] = {a: float(b) for a, b in row.items() if a not in ARGS}
    assert len(records) == len(people) == 38 * D["rotations"] * len(D["scenarios"])
    full = []
    group = defaultdict(list)
    for key, row in records.items():
        src, p, slots, r, pri, arm, rate = key
        cnt = counts[src]
        done = people[key]
        assert done.keys() == cnt.keys()
        assert row["submitted"] == info[src]["jobs"] and row["served"] == sum(
            done.values()
        )
        assert 0 < row["p95"] <= p * 3 + 24 and row["paid"] <= 16 * row["asks"] + 1e-6
        assert (
            0 <= row["strict"] <= row["possible"] <= row["ticks"]
            and row["hit"] <= row["complement"] <= row["asks"]
        )
        assert (
            row["paid"]
            <= 32 + rate * ((info[src]["last"] - info[src]["first"]) // p + 4) + 1e-6
        )
        maj = [done[u] / cnt[u] for u in cnt if cnt[u] >= 20]
        fractions = sorted(done[u] / cnt[u] for u in cnt)
        fifo = people[src, p, slots, r, "fifo", arm, rate]
        stop = people[src, p, slots, r, pri, "stop", rate]
        base = people[src, p, slots, r, pri, "menu", 2.0]
        backup = people[src, p, slots, r, pri, "backup", rate]
        rec = dict(zip(ARGS, key, strict=True))
        rec.update(row)
        rec.update(
            gain=sum(done.values()) - sum(base.values()),
            delta_stop=sum(done.values()) - sum(stop.values()),
            delta_backup=sum(done.values()) - sum(backup.values()),
            delta_fifo=sum(done.values()) - sum(fifo.values()),
            up_fifo=sum(done[u] > fifo[u] for u in cnt),
            down_fifo=sum(done[u] < fifo[u] for u in cnt),
            up_stop=sum(done[u] > stop[u] for u in cnt),
            down_stop=sum(done[u] < stop[u] for u in cnt),
            throughput=100 * row["served"] / row["submitted"],
            users=len(cnt),
            eligible=len(maj),
            macro=100 * mean(fractions),
            major=100 * mean(maj),
            p10=100 * fractions[math.ceil(0.1 * len(cnt)) - 1],
            p10_major=100 * sorted(maj)[math.ceil(0.1 * len(maj)) - 1],
            jain=mean(fractions) ** 2 / mean(v * v for v in fractions),
            zero=fractions.count(0),
            multi_pct=100 * row["multi"] / row["ticks"],
        )
        full.append(rec)
        group[src, p, slots, pri, arm, rate].append(rec)
    summary = []
    for k, g in group.items():
        assert sorted(x["rotation"] for x in g) == list(range(D["rotations"]))
        agg = {
            a: (g[0][a] if a in ARGS else round(mean(x[a] for x in g), 5))
            for a in g[0]
            if a != "rotation"
        }
        for field in ["delta_stop", "delta_fifo", "delta_backup", "gain"]:
            agg[field + "_win"] = sum(x[field] > 0 for x in g)
            agg[field + "_loss"] = sum(x[field] < 0 for x in g)
            agg[field + "_min"] = min(x[field] for x in g)
            agg[field + "_max"] = max(x[field] for x in g)
        summary.append(agg)
    dump(root / "summary.csv", summary)
    dump(root / "paired.csv", full)
    print(
        "Checked all",
        len(full),
        "worlds and",
        sum(map(len, people.values())),
        "per-user records",
    )


if __name__ == "__main__":
    show(Path(sys.argv[1]))
