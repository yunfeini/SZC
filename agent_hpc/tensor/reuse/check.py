"""Independent FIFO replay with tenant-keyed cache reconstruction and 5-slot subset DP."""

import csv
import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from freeze import TR, read, write

sys.path.insert(0, str(TR.parent.resolve()))
from audit import Ledger, edge, mix, optimum, pairs


class Book(Ledger):
    def __init__(self):
        super().__init__()
        self.cache = {}
        self.hints = {}
        self.count = Counter()
        self.failures = Counter()


def check(root):
    arr = [
        tuple(map(int, x.split())) for x in (TR / "pai.txt").read_text().splitlines()
    ]
    owners = [u for t, u in arr]
    subs = Counter(owners)
    profiles = [mix(u + 1931) % 13 for u in range(len(subs))]
    static = {
        (x["mode"], int(x["task"])): int(x["base"]) for x in read(root / "menus.csv")
    }
    public = [
        x
        for x in json.loads(Path("scale/evidence/catalog.json").read_text())
        if x["menu"] == 5
    ]
    msg = {
        (int(x["trial"]), int(x["task"]), int(x["q"])): x
        for x in read(Path("negotiate/evidence/messages.csv"))
        if x["menu"] == "5"
    }
    states = defaultdict(Book)
    with gzip.open(root / "decisions.csv.gz", "rt") as logs:
        for x in csv.DictReader(logs):
            name, duration = x["rule"].split("/")
            ttl = int(duration)
            b = states[name, ttl]
            t = int(x["tick"])
            assert t == (b.last + 1 if b.queue else arr[b.pos][0] // 60 + 1)
            b.credit = min(32, b.credit + 2 * (t - b.last))
            b.last = t
            b.n += 1
            while b.pos < len(arr) and arr[b.pos][0] < 60 * t:
                b.queue.append(b.pos)
                b.pos += 1
            assert len(b.queue) == int(x["pending"])
            active = b.queue[:128]
            people = [owners[j] for j in active]
            us = list(dict.fromkeys(people))
            assert int(x["users"]) == len(us)
            mode = (
                name
                if name.startswith("warm") or name in ["static8", "offline"]
                else "menu"
            )
            orig = {u: static[mode, profiles[u]] for u in us}
            visible = orig.copy()
            for u in us:
                for q in range(3):
                    end, mask = b.cache.get((u, q), (0, 0))
                    if end >= t:
                        visible[u] |= mask
                        if name != "refresh" or not mask:
                            b.count["suppressed"] += 1
            seed = t * 1000003
            slots = tuple(mix(seed + j) % 18 for j in range(5))
            trial = mix(seed + 421) % 3
            assert optimum(tuple(edge(visible[u], slots) for u in people)) == int(
                x["base"]
            )
            first, chosen = pairs(x["initial"]), pairs(x["chosen"])
            if first:
                assert b.credit >= 16 and x["action"] == (
                    "stop" if name == "stop" else "replan"
                )
                b.count["asks"] += 1
            else:
                assert not chosen and x["action"] == "off"
            for batch in (first, chosen):
                assert len(batch) == len({i for i, q in batch}) <= 2
            if name == "stop":
                assert set(chosen) <= set(first)
            offers = {}
            for i, q in set(first + chosen):
                u = us[i]
                f = profiles[u]
                until, valid = b.cache.get((u, q), (0, 0))
                if until >= t:
                    assert name == "refresh" and valid and (u, q) in b.hints
                    if (i, q) in chosen:
                        b.count["retries"] += 1
                p = public[3 * f + q]
                pred = p["pred"]
                est = p["forecast"]
                if b.hints.get((u, q), (0,))[0] >= t:
                    _, pred, est = b.hints[u, q]
                assert edge(pred & ~visible[u], slots) and est <= 8
                offers[i, q] = msg[trial, f, q]
            costs = [float(offers[k]["cpu"]) for k in first]
            delay = max(costs, default=0)
            spent = sum(costs)
            end = t + ttl if ttl >= 0 else 10**9
            final = visible.copy()
            for k in chosen:
                i, q = k
                u = us[i]
                a = offers[k]
                f = profiles[u]
                left = (
                    float(a["first"])
                    + float(a["tail"])
                    + (0 if k in first else float(a["cpu"]))
                )
                deadline = 8 - (float(a["cpu"]) if name == "stop" else delay)
                spent += min(deadline, left)
                b.count["confirmed"] += 1
                if left > deadline:
                    b.count["late"] += 1
                    b.failures[f, q] += 1
                else:
                    bits = int(a["extra"]) & ~visible[u]
                    final[u] |= bits
                    if ttl and bits:
                        until, valid = b.cache.get((u, q), (0, 0))
                        if until >= t:
                            b.count["expanded"] += 1
                        b.cache[u, q] = (end, bits | (valid if until >= t else 0))
                        b.count["positive"] += 1
            for (i, q), a in offers.items():
                u = us[i]
                assert float(a["cpu"]) + delay <= 8
                if ttl and a["status"] != "new" and name != "positive":
                    b.cache[u, q] = (end, 0)
                    b.count["negative"] += 1
                if (
                    name == "refresh" or (name == "hint" and (u, q) not in b.cache)
                ) and a["status"] == "new":
                    b.hints[u, q] = (
                        end,
                        int(a["cpu_mask"]) & ~visible[u],
                        float(a["cpu_est"]),
                    )
            b.paid += spent
            b.credit -= spent
            assert (
                abs(spent - float(x["cost"])) < 1e-7
                and abs(b.credit - float(x["credit"])) < 1e-6
                and b.credit >= 0
            )
            match = pairs(x["assignment"])
            done = set()
            assert (
                len(match)
                == len({j for j, s in match})
                == len({s for j, s in match})
                == optimum(tuple(edge(final[u], slots) for u in people))
            )
            for j, s in match:
                u = owners[j]
                box = 1 << slots[s]
                assert j in active and final[u] & box
                done.add(j)
                b.done[u] += 1
                if not orig[u] & box:
                    b.count["cached" if visible[u] & box else "fresh"] += 1
            remains = []
            for j in b.queue:
                age = t - arr[j][0] // 60
                assert 1 <= age <= 3
                if j in done or age == 3:
                    b.resolved[owners[j]] += 1
                else:
                    remains.append(j)
            b.queue = remains
    assert len(states) == 16

    def state(x):
        if (x["source"], x["period"], x["rotation"]) == ("pai", "60", "0"):
            return states.get((x["policy"], int(x["ttl"])))

    for x in read(root / "runs.csv"):
        b = state(x)
        if b:
            assert b.resolved == subs and not b.queue and int(x["ticks"]) == b.n
            assert (
                int(x["served"]) == sum(b.done.values())
                and abs(b.paid - float(x["paid"])) < 1e-6
            )
            for k in [
                "asks",
                "confirmed",
                "late",
                "positive",
                "negative",
                "cached",
                "fresh",
                "suppressed",
                "retries",
                "expanded",
            ]:
                assert int(x[k]) == b.count[k], (k, x, b.count)
    with gzip.open(root / "users.csv.gz", "rt") as f:
        for x in csv.DictReader(f):
            b = state(x)
            if b:
                u = int(x["uid"])
                assert (
                    int(x["done"]) == b.done[u]
                    and int(x["expired"]) == subs[u] - b.done[u]
                )
    rows = [
        {
            "policy": n,
            "ttl": d,
            "epochs": b.n,
            "timeouts": sum(b.failures.values()),
            "task4_low": b.failures[4, 0],
            "task3_low": b.failures[3, 0],
        }
        for (n, d), b in states.items()
    ]
    print("Verified", sum(x["epochs"] for x in rows), "dispatches")
    write(root / "audit.csv", rows)


if __name__ == "__main__":
    check(Path(sys.argv[1]))
