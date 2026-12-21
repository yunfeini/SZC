"""Verify that all policies completed the identical submitted jobs and measure user impact."""

import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from audit import save

POLICIES = (
    "observe",
    "sjgg",
    "fifo_parallel",
    "fifo_adaptive",
    "pressure_parallel",
    "pressure_adaptive",
    "pressure_menu",
)


def aggregate(folder):
    allrows = {}
    metrics = {}
    results = []
    tenants = []
    for policy in POLICIES:
        run = folder / policy
        m = json.loads((run / "metrics.json").read_text())
        metrics[policy] = m
        rows = list(csv.DictReader((run / "jobs.csv").open()))
        assert len(rows) == m["n"] == 20000 and m["policy"] == policy
        assert len({r["job_id"] for r in rows}) == len(rows)
        assert m["sample_sha256"] == metrics["observe"]["sample_sha256"]
        assert m["trace_sha256"] == metrics["observe"]["trace_sha256"]
        assert (
            m["trace_sha256"]
            == "04b563bdf706dbb8d0dd167dec19e0a56a1b4c404d64df31e28bcb204ee1ac30"
        )
        wait = [int(j["jct"]) - int(j["duration"]) for j in rows]
        assert min(wait) >= 0 and statistics.mean(wait) == m["mean_wait"]
        assert statistics.mean(int(j["jct"]) for j in rows) == m["mean_jct"]
        if policy in ("observe", "sjgg"):
            assert (
                round(m["mean_jct"], 2) == {"observe": 7918.47, "sjgg": 6001.94}[policy]
            )
        by_user = defaultdict(list)
        for j, w in zip(rows, wait):
            by_user[j["user"]].append(w)
        assert len(by_user) == m["users"] == 245
        allrows[policy] = by_user
        base = (
            policy.replace("adaptive", "parallel")
            if "adaptive" in policy
            else "observe"
        )
        effects = []
        for user, waits in by_user.items():
            assert len(waits) == len(allrows[base][user])
            diff = statistics.mean(waits) - statistics.mean(allrows[base][user])
            effects.append(diff)
            tenants.append(
                {
                    "policy": policy,
                    "reference": base,
                    "user": user,
                    "n": len(waits),
                    "mean_wait_s": statistics.mean(waits),
                    "change_s": diff,
                }
            )
        results.append(
            {
                "policy": policy,
                "mean_jct": m["mean_jct"],
                "mean_wait": m["mean_wait"],
                "p95_wait": sorted(wait)[18999],
                "makespan": m["makespan"],
                "reference": base,
                "better": sum(e < 0 for e in effects),
                "worse": sum(e > 0 for e in effects),
                "worst_change_s": max(effects),
            }
        )
    save(folder / "closed_loop.csv", results)
    save(folder / "tenants.csv", tenants)
    for r in results:
        print(r)


if __name__ == "__main__":
    aggregate(Path(sys.argv[1]))
