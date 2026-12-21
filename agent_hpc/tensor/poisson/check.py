"""Check replay from raw arrivals and the logged choices, independent of C++ matching."""

import csv
import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from catalog import TR, read

sys.path.insert(0, str(TR.parent.resolve()))
from audit import Ledger, edge, mix, optimum, pairs


def check(root):
    arr = [
        tuple(map(int, s.split())) for s in (TR / "pai.txt").read_text().splitlines()
    ]
    owners = [u for _, u in arr]
    subs = Counter(owners)
    profiles = [mix(u + 1931) % 13 for u in range(len(subs))]
    static = {
        (x["menu"], int(x["trial"]), int(x["task"])): (
            int(x["base"]),
            int(x["accepted"]),
        )
        for x in read(root / "static.csv")
    }
    messages = {
        (int(x["trial"]), int(x["task"]), int(x["q"])): x
        for x in read(root / "messages.csv")
    }
    result = {}
    for arm in ("primary", "shape"):
        states = defaultdict(Ledger)
        failed = Counter()
        with gzip.open(root / arm / "decisions.csv.gz", "rt") as f:
            for x in csv.DictReader(f):
                name = x["rule"]
                book = states[name]
                book.n += 1
                t = int(x["tick"])
                assert t == (
                    book.last + 1 if book.queue else arr[book.pos][0] // 60 + 1
                )
                book.credit = min(32, book.credit + 2 * (t - book.last))
                book.last = t
                while book.pos < len(arr) and arr[book.pos][0] < 60 * t:
                    book.queue.append(book.pos)
                    book.pos += 1
                assert len(book.queue) == int(x["pending"])
                active = book.queue[:128]
                users = list(dict.fromkeys(owners[j] for j in active))
                assert len(users) == int(x["users"])
                seed = t * 1000003
                shapes = tuple(mix(seed + j) % 18 for j in range(5))
                trial = mix(seed + 421) % 3
                kind = name if name in ("pair", "compact", "library") else "menu"
                base = {u: static[kind, trial, profiles[u]] for u in users}
                assert optimum(
                    tuple(edge(base[owners[j]][0], shapes) for j in active)
                ) == int(x["base"])
                initial, chosen = pairs(x["initial"]), pairs(x["chosen"])
                for ids in (initial, chosen):
                    assert len(ids) == len({i for i, q in ids}) <= 2
                action = x["action"]
                if initial:
                    assert (
                        name not in ("pair", "library", "compact", "menu")
                        and action == name
                        and book.credit >= 16
                    )
                else:
                    assert not chosen and action == "off"
                if action == "direct":
                    assert initial == chosen
                if action in ("fixed", "stop"):
                    assert set(chosen) <= set(initial)
                if action == "quota":
                    assert {i for i, q in chosen} <= {i for i, q in initial}
                if action == "outside":
                    assert all(
                        k in initial or k[0] not in {i for i, q in initial}
                        for k in chosen
                    )
                offers = {
                    k: messages[trial, profiles[users[k[0]]], k[1]]
                    for k in initial + chosen
                }
                pre = () if action == "direct" else initial
                costs = [float(offers[k]["cpu"]) for k in pre]
                barrier = max(costs, default=0.0)
                spent = sum(costs)
                extra = {}
                for k in chosen:
                    a = offers[k]
                    left = float(a["tail"]) + (0 if k in pre else float(a["cpu"]))
                    ttl = 8 - (float(a["cpu"]) if action == "stop" else barrier)
                    spent += min(ttl, left)
                    if left <= ttl:
                        extra[users[k[0]]] = int(a["actual"]), int(a["accepted"])
                book.paid += spent
                book.credit -= spent
                assert (
                    abs(spent - float(x["cost"])) < 1e-7
                    and abs(book.credit - float(x["credit"])) < 1e-6
                    and book.credit >= 0
                )
                legal = {
                    u: edge(base[u][0] | extra.get(u, (0, 0))[0], shapes) for u in users
                }
                match = pairs(x["assignment"])
                slots = {s if s >= 0 else -s - 1 for j, s in match}
                assert (
                    len(match)
                    == len(slots)
                    == len({j for j, s in match})
                    == optimum(tuple(legal[owners[j]] for j in active))
                )
                served = set()
                for j, s in match:
                    u = owners[j]
                    slot = s if s >= 0 else -s - 1
                    assert j in active and legal[u] & (1 << slot)
                    box = 1 << shapes[slot]
                    accepted = base[u][1] if base[u][0] & box else extra[u][1]
                    assert bool(accepted & box) == (s >= 0)
                    if s >= 0:
                        served.add(j)
                        book.done[u] += 1
                    else:
                        failed[name] += 1
                keep = []
                for j in book.queue:
                    age = t - arr[j][0] // 60
                    assert 1 <= age <= 3
                    if j in served or age == 3:
                        book.resolved[owners[j]] += 1
                    else:
                        keep.append(j)
                book.queue = keep
        assert len(states) == 12
        for x in read(root / arm / "runs.csv"):
            if (x["source"], x["period"], x["rotation"]) != ("pai", "60", "0"):
                continue
            b = states[x["policy"]]
            assert b.resolved == subs and not b.queue and b.n == int(x["ticks"])
            assert (
                abs(b.paid - float(x["paid"])) < 1e-6
                and sum(b.done.values()) == int(x["served"])
                and failed[x["policy"]] == int(x["failed"])
            )
        with gzip.open(root / arm / "users.csv.gz", "rt") as f:
            for x in csv.DictReader(f):
                if (x["source"], x["period"], x["rotation"]) == ("pai", "60", "0"):
                    b = states[x["policy"]]
                    u = int(x["uid"])
                    assert b.done[u] == int(x["done"]) and b.resolved[u] - b.done[
                        u
                    ] == int(x["expired"])
        result[arm] = sum(b.n for b in states.values())
    print(result)
    (root / "audit.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
