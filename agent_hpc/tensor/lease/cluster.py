"""Scope and lifetime of a revocable delegation for PAI batches. No predicted durations."""

import csv
import json
import sys
from collections import defaultdict
from math import ceil
from pathlib import Path
from statistics import mean, median

from mixed import BASE, ROOT, csvrows, match, read, run

sys.path.insert(0, str(ROOT / "pai"))
from negotiate import fits, proposals, remaining, solve, use

POLICIES = {
    "fifo": 0,
    "rule": 0,
    "fresh": 0,
    "shape180": 180,
    "tenant180": 180,
    "tenant600": 600,
    "tenant1200": 1200,
}


def dump(path, rows):
    with path.open("w") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def replay(out, policy):
    scenario = policy
    policy, _, offset = policy.partition("_")
    fixed = int(policy[5:]) if policy.startswith("delay") else None
    if fixed is not None:
        policy = "rule"
    assert policy in POLICIES
    if policy == "fifo":
        match(BASE)
    delay = defaultdict(dict)
    for x in read(ROOT / "live/evidence/online/calls.jsonl"):
        if x["mode"] == "paid" and x["role"] in ("A", "B"):
            delay[x["t"]][x["role"]] = x["elapsed_s"]
    assert len(delay) == 16 and all(len(z) == 2 for z in delay.values())
    if offset:
        keys = sorted(delay)
        delay = {
            k: delay[keys[(idx + int(offset)) % len(keys)]]
            for idx, k in enumerate(keys)
        }
    typical = {k: median(v[k] for v in delay.values()) for k in ("A", "B")}
    cache = {}

    def decide(t, q, cap):
        pair = next(proposals(q, cap, "pressure"), None)
        if not pair:
            return None
        a, b = pair
        byid = {row[0]: row for row in q}
        hits = []
        wait = 0
        proposed = []
        keys = []
        for role, anchor, quota in [("A", a, remaining(cap, [b[1]])), ("B", b, None)]:
            if role == "B":
                quota = remaining(cap, [byid[j] for j in proposed])
            u = anchor[0]
            eligible = [x for x in q if x[1] == u and fits(x[2:4], quota)]
            assert eligible[0] == anchor[1]
            key = (u, tuple(anchor[1][2:4]) if policy.startswith("shape") else ())
            # A lease delegates only this tenant's anchor-constrained packing rule.
            # Recompute the entire choice on current rows and quota, never reuse IDs.
            hit = key in cache and cache[key][0] <= t < cache[key][1]
            if hit:
                hits.append(role)
            elif policy != "rule":
                wait += delay.get(t, typical)[role]
                keys.append(key)
            selected = solve(
                {"private": eligible, "cap": quota, "must": [anchor[1][0]]}
            )["reply"]
            assert anchor[1][0] in selected and all(byid[j][1] == u for j in selected)
            proposed.extend(selected)
        assert fits(use([byid[j] for j in proposed]), cap)
        if fixed is not None:
            wait = fixed
        arrive = t + ceil(wait)
        assert arrive < t + 60
        if POLICIES[policy]:
            for key in keys:
                cache[key] = (arrive, arrive + POLICIES[policy])
        return {
            "start": t,
            "selected": proposed,
            "latency_ticks": ceil(wait),
            "seconds": wait,
            "requests": len(keys),
            "hits": hits,
            "users": [a[0], b[0]],
            "cap": cap,
        }

    starts, events = run(None if policy == "fifo" else decide, conditional=True)
    reference = csvrows(BASE / "jobs.csv")
    assert len(reference) == len(starts) == 20000
    rows = []
    for r in reference:
        i, t, d, jct = map(
            int, [r["job_id"], r["submit_time"], r["duration"], r["jct"]]
        )
        w = starts[i] - t
        rows.append(
            {
                "job": i,
                "user": r["user"],
                "start": starts[i],
                "wait": w,
                "jct": w + d,
                "delta": w + d - jct,
            }
        )
    if policy == "fifo":
        assert not any(x["delta"] for x in rows)
    dump(out / (scenario + ".csv"), rows)
    (out / (scenario + ".json")).write_text(
        json.dumps(events, separators=(",", ":")) + "\n"
    )
    print(
        scenario,
        len(events),
        sum(x["requests"] for x in events),
        mean(x["jct"] for x in rows),
        flush=True,
    )


if __name__ == "__main__":
    replay(Path(sys.argv[1]), sys.argv[2])
