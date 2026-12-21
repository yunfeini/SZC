"""Independent resource sweep and permission checks for exported start vectors."""

import hashlib
import json
import sys
from collections import defaultdict
from math import ceil
from pathlib import Path
from statistics import mean, median

from measurements import save
from mixed import BASE, CAP, ROOT, csvrows, read


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run(root):
    bg = BASE / "jobs.csv"
    calls = ROOT / "live/evidence/online/calls.jsonl"
    inputs = {
        str(p.relative_to(ROOT)): sha(p)
        for p in [bg, calls, ROOT / "pai/negotiate.py", ROOT / "live/event_queue.py"]
    }
    (root / "inputs.json").write_text(json.dumps(inputs, indent=2) + "\n")
    jobs = {
        int(z["job_id"]): (
            z["user"],
            *[
                int(z[k])
                for k in ("submit_time", "num_gpu", "num_cpu", "duration", "jct")
            ],
        )
        for z in csvrows(bg)
    }
    assert len(jobs) == 20000
    costs = defaultdict(dict)
    for z in read(calls):
        if z["mode"] == "paid" and z["role"] in ("A", "B"):
            costs[z["t"]][z["role"]] = z["elapsed_s"]
    epochs = sorted(costs)
    cases = [
        "fifo",
        "rule",
        "fresh",
        "shape180",
        "tenant180",
        "tenant600",
        "tenant1200",
        "delay1",
        "delay2",
        "delay3",
        "delay4",
    ] + [m + "_" + str(k) for k in [4, 8, 12] for m in ["fresh", "tenant600"]]
    totals = []
    byuser = []
    for mode in cases:
        folder = root / ("queue" if mode in cases[:7] else "sensitivity")
        entries = csvrows(folder / (mode + ".csv"))
        assert len(entries) == 20000
        starts = {}
        flow = defaultdict(lambda: [0, 0])
        users = defaultdict(list)
        for z in entries:
            key, t = int(z["job"]), int(z["start"])
            assert key not in starts
            u, arr, g, c, d, jct = jobs[key]
            assert (
                t >= arr
                and u == z["user"]
                and t - arr == int(z["wait"])
                and t - arr + d == int(z["jct"])
            )
            assert int(z["delta"]) == t - arr + d - jct
            if mode == "fifo":
                assert t - arr + d == jct
            users[u].append(int(z["delta"]))
            starts[key] = t
            for index, n in enumerate([g, c]):
                flow[t][index] += n
                flow[t + d][index] -= n
        used = [0, 0]
        for t in sorted(flow):
            for k in (0, 1):
                used[k] += flow[t][k]
                assert 0 <= used[k] <= CAP[k]
        assert used == [0, 0] and len(users) == 245
        events = json.loads((folder / (mode + ".json")).read_text())
        previously = {}
        policy, _, shift = mode.partition("_")
        ttl = {
            "tenant180": 180,
            "shape180": 180,
            "tenant600": 600,
            "tenant1200": 1200,
        }.get(policy, 0)
        for ev in events:
            t = ev["start"]
            due = ev["received"]
            assert len(set(ev["users"])) == 2 and t <= due < t + 60
            assert set(ev["applied"]) <= set(ev["selected"]) and len(
                set(ev["selected"])
            ) == len(ev["selected"])
            assert all(
                jobs[j][0] in ev["users"] and jobs[j][1] <= t <= starts[j]
                for j in ev["selected"]
            )
            assert all(due <= starts[j] == ev["at"] < t + 60 for j in ev["applied"])
            for k in range(2):
                active = sum(
                    jobs[j][k + 2] for j, v in starts.items() if v < t < v + jobs[j][4]
                )
                assert active + ev["cap"][k] == CAP[k]
                assert sum(jobs[j][k + 2] for j in ev["selected"]) <= ev["cap"][k]
            hits = []
            delay = 0
            for user, role in zip(ev["users"], "AB", strict=True):
                eligible = [j for j in ev["selected"] if jobs[j][0] == user]
                anchor = min(eligible, key=lambda j: (jobs[j][1], j))
                # The B anchor was reserved before A was packed.
                key = (user, jobs[anchor][2:4] if policy == "shape180" else ())
                if previously.get(key, -1) > t:
                    hits.append(role)
                elif policy != "rule" and not policy.startswith("delay"):
                    if ttl:
                        previously[key] = due + ttl
                    delay += (
                        costs[
                            epochs[(epochs.index(t) + int(shift or 0)) % len(epochs)]
                        ][role]
                        if t in epochs
                        else median(x[role] for x in costs.values())
                    )
            assert hits == ev["hits"]
            assert ev["requests"] == (
                0 if policy == "rule" or policy.startswith("delay") else 2 - len(hits)
            )
            if policy.startswith("delay"):
                delay = int(policy[5:])
            assert delay == ev["seconds"] and due - t == ceil(delay)
        for u, ds in users.items():
            byuser.append(
                {
                    "policy": mode,
                    "user": u,
                    "n": len(ds),
                    "delta": mean(ds),
                    "worst": max(ds),
                }
            )
        diff = [int(x["delta"]) for x in entries]
        waits = sorted(int(x["wait"]) for x in entries)
        totals.append(
            {
                "policy": mode,
                "epochs": len(events),
                "requests": sum(e["requests"] for e in events),
                "hits": sum(len(e["hits"]) for e in events),
                "applied": sum(len(e["applied"]) for e in events),
                "mean_jct": mean(int(x["jct"]) for x in entries),
                "mean_wait": mean(waits),
                "p95": waits[18999],
                "p99": waits[19799],
                "faster": sum(d < 0 for d in diff),
                "slower": sum(d > 0 for d in diff),
                "over60": sum(d > 60 for d in diff),
                "over600": sum(d > 600 for d in diff),
                "worst": max(diff),
                "users_worse": sum(sum(ds) > 0 for ds in users.values()),
                "slowest_user": max(mean(ds) for ds in users.values()),
            }
        )
    save(root / "queue.csv", totals)
    save(root / "users.csv", byuser)
    print(
        "Audited 17 simulations with 20000 jobs each, including all allocations and affected tenants."
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
