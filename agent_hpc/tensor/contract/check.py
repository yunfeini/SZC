"""Independent subset DP, contract and event accounting on two full logged worlds."""

import csv
import gzip
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

sys.path[:0] = [str(Path(d).resolve()) for d in ("stream", "drift")]
from audit import Ledger, edge, mix, optimum, pairs
from catalog import read, write

D = Path("drift/evidence")


class World(Ledger):
    def __init__(self):
        super().__init__()
        self.block = defaultdict(dict)
        self.bad = Counter()
        self.failed = Counter()
        self.events = Counter()


def check(root, reserve):
    arr = [
        tuple(map(int, line.split()))
        for line in Path("stream/evidence/pai.txt").read_text().splitlines()
    ]
    owner = [u for t, u in arr]
    subs = Counter(owner)
    task = {u: mix(u + 1931) % 13 for u in subs}
    role = {u: mix(u + 83129) % 3 for u in subs}
    menu = read(D / "plans.csv")
    base = {
        u: int(menu[f]["initial"]) & ~int(menu[f]["extra"]) for u, f in task.items()
    }
    extra = {u: int(menu[f]["extra"]) for u, f in task.items()}
    measured = {}
    for x in read(D / "samples.csv"):
        if x["gpu"] != "0":
            continue
        secs = float(x["seconds"])
        masks = sum(
            1 << j
            for j in range(18)
            if secs <= (100 - reserve) / 100 * 0.5 * 2 ** (j % 6)
        )
        measured[x["condition"], x["phase"], int(x["task"]), x["role"]] = (
            secs,
            int(x["mask"]) & masks,
        )
    states = defaultdict(World)
    with gzip.open(root / f"log{reserve}.csv.gz", "rt") as file:
        for row in csv.DictReader(file):
            c, p = row["rule"].split("/")
            w = states[c, p]
            t = int(row["tick"])
            assert t == (w.last + 1 if w.queue else arr[w.pos][0] // 60 + 1)
            w.credit = min(32, w.credit + 2 * (t - w.last))
            w.last = t
            w.n += 1
            while w.pos < len(arr) and arr[w.pos][0] < 60 * t:
                w.queue.append(w.pos)
                w.pos += 1
            assert int(row["pending"]) == len(w.queue)
            active = w.queue[:128]
            people = [owner[j] for j in active]
            counts = Counter(people)
            us = list(counts)
            phase = ("before", "middle", "after")[((t - 1) // 32) % 3]
            slots = tuple(mix(t * 1000003 + j) % 18 for j in range(5))
            forced = set()
            wanted = {}
            visible = {}
            allowed = set()
            profiles = len(us)
            for u in us:
                if not extra[u]:
                    continue
                left = 2 - w.failed[u] if role[u] == 1 else 128
                assert left >= 0
                if left == 0:
                    continue
                if left < counts[u]:
                    profiles += 1
                if (
                    role[u] == 2
                    or p == "always"
                    or (p in ("adaptive", "last", "step") and left == 1)
                ):
                    forced.add(u)
                healthy = extra[u] & ~sum(1 << j for j in w.block[u])
                visible[u] = 0 if u in forced else healthy
                ready = (
                    0
                    if p == "withdraw"
                    else sum(1 << j for j, end in w.block[u].items() if t > end)
                )
                if w.credit >= 16 or (u not in forced and p != "retest"):
                    wanted[u] = ready | (healthy if u in forced else 0)
                allowed.update([j for j in active if owner[j] == u][:left])
            assert profiles == int(row["users"])

            def score(
                add,
                visible=visible,
                allowed=allowed,
                slots=slots,
                active=active,
                people=people,
            ):
                return optimum(
                    tuple(
                        edge(
                            base[u]
                            | (
                                (visible.get(u, 0) | add.get(u, 0))
                                if j in allowed
                                else 0
                            ),
                            slots,
                        )
                        for j, u in zip(active, people)
                    )
                )

            bare = score({})
            assert bare == int(row["base"])
            chosen = pairs(row["chosen"])
            assert (
                chosen == pairs(row["initial"])
                and len(chosen) == len({i for i, q in chosen}) <= 2
            )
            wishes = {us[i]: wanted[us[i]] for i, q in chosen}
            if chosen:
                assert score(wishes) > bare
            single = bare
            if bare < 5:
                possible = [u for u, m in wanted.items() if edge(m, slots)]
                w.events["competitive"] += len(possible) > 2
                single = max([bare] + [score({u: wanted[u]}) for u in possible])
                best = max(
                    [single]
                    + [
                        score({a: wanted[a], b: wanted[b]})
                        for a, b in combinations(possible, 2)
                    ]
                )
                if p != "step":
                    assert (score(wishes) if chosen else bare) == best
                w.events["offers"] += bool(possible)
                w.events["multi"] += len(possible) >= 2
                w.events["strict"] += best > single == bare
            codes = ""
            cost = 0
            add = {}
            certified = set()
            negative = set()

            def deny(u, j, negative=negative, w=w, t=t, p=p):
                if (u, j) in negative:
                    return
                negative.add((u, j))
                k = min(3, w.bad[u, j]) if p in ("adaptive", "step", "backoff") else 0
                w.block[u][j] = t + 8 * 2**k
                w.bad[u, j] += 1

            for i, q in chosen:
                u = us[i]
                assert q == (2 if task[u] == 2 else 0) and edge(wanted[u], slots)
                if u not in forced and p != "retest":
                    codes += "D"
                    add[u] = wanted[u]
                    w.events["direct"] += 1
                    continue
                codes += "V"
                certified.add(u)
                secs, mask = measured[c, phase, task[u], "cal"]
                cost += min(8, secs)
                w.events["tests"] += 1
                add[u] = wanted[u] & mask if secs <= 8 else 0
                for j in range(18):
                    if (wanted[u] & ~add[u]) & (1 << j):
                        deny(u, j)
                    if u not in forced and add[u] & (1 << j):
                        w.block[u].pop(j, None)
            assert row["action"] == (codes or "off")
            w.credit -= cost
            w.paid += cost
            assert (
                w.credit >= 0
                and abs(cost - float(row["cost"])) < 1e-7
                and abs(w.credit - float(row["credit"])) < 1e-6
            )
            a = pairs(row["assignment"])
            assert (
                len(a)
                == len({j for j, s in a})
                == len({s if s >= 0 else -1 - s for j, s in a})
                == score(add)
            )
            if (
                len(add) == 2
                and len(a) > bare
                and all(score({u: m}) == bare for u, m in add.items())
            ):
                w.events["complement"] += 1
                w.events["strict_confirmed"] += single == bare
            done = set()
            for job, s in a:
                u = owner[job]
                j = slots[s if s >= 0 else -1 - s]
                assert job in active
                bit = 1 << j
                ok = True
                if extra[u] & bit:
                    assert job in allowed and (visible[u] | add.get(u, 0)) & bit
                    cert = u in certified and bool(add[u] & bit)
                    assert u not in forced or cert
                    w.events["certified"] += cert
                    w.events["exposed"] += 1
                    ok = bool(measured[c, phase, task[u], "service"][1] & bit)
                    if ok:
                        w.bad[u, j] = 0
                        w.block[u].pop(j, None)
                    else:
                        w.failed[u] += 1
                        w.events["failed"] += 1
                        w.events["failed_after_check"] += cert
                        assert role[u] != 1 or w.failed[u] <= 2
                        for v in range(j // 6 * 6, j + 1):
                            if extra[u] & (1 << v):
                                deny(u, v)
                else:
                    assert base[u] & bit
                assert ok == (s >= 0)
                if ok:
                    done.add(job)
                    w.done[u] += 1
            if len(add) == 2 and single == bare and len(done) > bare:
                w.events["net"] += 1
            keep = []
            for job in w.queue:
                age = t - arr[job][0] // 60
                assert 1 <= age <= 3
                if age == 3 or job in done:
                    w.resolved[owner[job]] += 1
                else:
                    keep.append(job)
            w.queue = keep
    rows = []
    for x in read(root / "runs.csv"):
        if (
            x["source"],
            x["rotation"],
            x["gpu"],
            x["reserve"],
            x["cap"],
            x["split"],
        ) != ("pai", "0", "0", str(reserve), "2", "0"):
            continue
        w = states[x["condition"], x["policy"]]
        assert (
            w.resolved == subs
            and not w.queue
            and sum(w.done.values()) == int(x["served"])
        )
        assert w.n == int(x["ticks"]) and abs(w.paid - float(x["paid"])) < 1e-6
        for k in (
            "tests",
            "direct",
            "exposed",
            "certified",
            "failed",
            "complement",
            "competitive",
        ):
            assert w.events[k] == int(x[k]), (k, x, w.events)
        rows.append(
            {
                "reserve": reserve,
                "condition": x["condition"],
                "policy": x["policy"],
                "epochs": w.n,
                "failed_after_check": w.events["failed_after_check"],
                "offers": w.events["offers"],
                "multi": w.events["multi"],
                "competitive": w.events["competitive"],
                "strict": w.events["strict"],
                "complement": w.events["complement"],
                "strict_confirmed": w.events["strict_confirmed"],
                "net": w.events["net"],
            }
        )
    assert len(rows) == len(states) == 16
    return rows


if __name__ == "__main__":
    root = Path(sys.argv[1])
    rows = check(root, 0) + check(root, 20)
    write(root / "audit.csv", rows)
    print("Verified", sum(x["epochs"] for x in rows), "epochs")
