"""Verify a complete 14-policy paired replay with an independent five-slot subset DP."""

import csv
import gzip
import sys
from collections import Counter, defaultdict
from pathlib import Path

from catalog import TR, D, read, write

sys.path.insert(0, str(TR.parent.resolve()))
from audit import Ledger, edge, mix, optimum, pairs


class State(Ledger):
    def __init__(self):
        super().__init__()
        self.block = defaultdict(dict)
        self.events = Counter()


def check(root):
    arr = [
        tuple(map(int, line.split()))
        for line in (TR / "pai.txt").read_text().splitlines()
    ]
    owner = [u for t, u in arr]
    subs = Counter(owner)
    tasks = [mix(u + 1931) % 13 for u in range(len(subs))]
    plans = read(root / "plans.csv")
    initial = [int(x["initial"]) for x in plans]
    extra = [int(x["extra"]) for x in plans]
    measured = {
        (x["condition"], x["phase"], int(x["task"]), x["role"]): (
            float(x["seconds"]),
            int(x["mask"]),
        )
        for x in read(root / "samples.csv")
        if x["gpu"] == "3"
    }
    states = defaultdict(State)
    with gzip.open(root / "decisions.csv.gz", "rt") as file:
        for row in csv.DictReader(file):
            c, policy = row["rule"].split("/")
            b = states[c, policy]
            t = int(row["tick"])
            assert t == (b.last + 1 if b.queue else arr[b.pos][0] // 60 + 1)
            b.credit = min(32, b.credit + 2 * (t - b.last))
            b.last = t
            b.n += 1
            while b.pos < len(arr) and arr[b.pos][0] < 60 * t:
                b.queue.append(b.pos)
                b.pos += 1
            assert len(b.queue) == int(row["pending"])
            active = b.queue[:128]
            people = [owner[j] for j in active]
            us = list(dict.fromkeys(people))
            assert len(us) == int(row["users"])
            slots = tuple(mix(t * 1000003 + j) % 18 for j in range(5))
            phase = D["phases"][((t - 1) // D["phase_ticks"]) % 3]
            ready = {}
            visible = {}
            for u in us:
                cooldown = b.block[u]
                ready[u] = sum(1 << j for j, end in cooldown.items() if t > end)
                if policy == "timer":
                    for j in list(cooldown):
                        if t > cooldown[j]:
                            del cooldown[j]
                            b.events["reopened"] += 1
                visible[u] = initial[tasks[u]] & ~sum(1 << j for j in cooldown)
            bare = optimum(tuple(edge(visible[u], slots) for u in people))
            assert bare == int(row["base"])
            chosen = pairs(row["chosen"])
            assert (
                chosen == pairs(row["initial"])
                and len({i for i, q in chosen}) == len(chosen) <= 2
            )
            if chosen:
                assert (
                    policy in ("active", "step", "hybrid", "demand")
                    and b.credit >= 16
                    and row["action"] == ("real" if policy == "demand" else "probe")
                )
                assert (
                    optimum(
                        tuple(
                            edge(
                                visible[u]
                                | (
                                    ready[u]
                                    if (us.index(u), 0 if tasks[u] != 2 else 2)
                                    in chosen
                                    else 0
                                ),
                                slots,
                            )
                            for u in people
                        )
                    )
                    > bare
                )
            else:
                assert row["action"] == "off"
            cost = 0
            for i, q in chosen:
                u = us[i]
                f = tasks[u]
                assert q == (2 if f == 2 else 0) and edge(ready[u], slots)
                if policy == "demand":
                    visible[u] |= ready[u]
                    continue
                seconds, mask = measured[c, phase, f, "cal"]
                cost += min(8, seconds)
                b.events["tests"] += 1
                for j in list(b.block[u]):
                    if ready[u] & (1 << j):
                        if seconds <= 8 and mask & (1 << j):
                            del b.block[u][j]
                            b.events["reopened"] += 1
                            visible[u] |= 1 << j
                        else:
                            b.block[u][j] = t + D["cooldown"]
            b.credit -= cost
            b.paid += cost
            assert (
                abs(cost - float(row["cost"])) < 1e-7
                and abs(b.credit - float(row["credit"])) < 1e-6
                and b.credit >= 0
            )
            assigned = pairs(row["assignment"])
            assert (
                len(assigned)
                == len({j for j, s in assigned})
                == len({s if s >= 0 else -1 - s for j, s in assigned})
                == optimum(tuple(edge(visible[u], slots) for u in people))
            )
            done = set()
            for job, s in assigned:
                u = owner[job]
                f = tasks[u]
                j = slots[s if s >= 0 else -1 - s]
                assert job in active and visible[u] & (1 << j)
                ok = True
                if extra[f] & (1 << j):
                    b.events["exposed"] += 1
                    _, mask = measured[c, phase, f, "service"]
                    ok = bool(mask & (1 << j))
                    if ok and policy == "demand" and j in b.block[u]:
                        del b.block[u][j]
                        b.events["reopened"] += 1
                    if ok and policy in ("observe", "hybrid"):
                        for v in list(b.block[u]):
                            if mask & (1 << v):
                                del b.block[u][v]
                                b.events["reopened"] += 1
                    if not ok and policy != "frozen":
                        for v in range(j // 6 * 6, j + 1):
                            if extra[f] & (1 << v):
                                b.events["revoked"] += v not in b.block[u]
                                b.block[u][v] = t + D["cooldown"]
                assert ok == (s >= 0)
                if ok:
                    done.add(job)
                    b.done[u] += 1
                else:
                    b.events["failed"] += 1
            keep = []
            for job in b.queue:
                age = t - arr[job][0] // 60
                assert 1 <= age <= 3
                if job in done or age == 3:
                    b.resolved[owner[job]] += 1
                else:
                    keep.append(job)
            b.queue = keep
    assert len(states) == 16
    result = []
    for row in read(root / "runs.csv"):
        if (row["gpu"], row["rotation"], row["source"], row["period"]) != (
            "3",
            "0",
            "pai",
            "60",
        ):
            continue
        b = states[row["condition"], row["policy"]]
        assert (
            b.resolved == subs
            and not b.queue
            and sum(b.done.values()) == int(row["served"])
        )
        assert b.n == int(row["ticks"]) and abs(b.paid - float(row["paid"])) < 1e-6
        for k in ("tests", "revoked", "reopened", "exposed", "failed"):
            assert b.events[k] == int(row[k]), (row, k, b.events)
        result.append(
            {
                "condition": row["condition"],
                "policy": row["policy"],
                "epochs": b.n,
                "tests": b.events["tests"],
                "failed": b.events["failed"],
            }
        )
    assert len(result) == 16
    write(root / "audit.csv", result)
    print("Verified", sum(b.n for b in states.values()), "epochs")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
