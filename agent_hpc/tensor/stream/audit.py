"""Independent accounting and exact matching verification on every primary rotation-zero dispatch."""

import csv
import gzip
import hashlib
import json
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import takewhile
from pathlib import Path

from report import parse, rows

MASK = (1 << 64) - 1


def mix(x):
    a = (x + 0x9E3779B97F4A7C15) & MASK
    a = ((a ^ (a >> 30)) * 0xBF58476D1CE4E5B9) & MASK
    a = ((a ^ (a >> 27)) * 0x94D049BB133111EB) & MASK
    return a ^ (a >> 31)


@lru_cache(maxsize=50000)
def pairs(s):
    return tuple(tuple(map(int, k.split("@"))) for k in s.split("|") if k)


@lru_cache(maxsize=50000)
def optimum(allowed):
    # One bit for each of five slots. For every reachable occupied subset try each free slot.
    reached = {0}
    for edges in allowed:
        if not edges:
            continue
        for used in reached.copy():
            free = edges & ~used
            while free:
                reached.add(used | (free & -free))
                free &= free - 1
        if 31 in reached:
            return 5
    return max(n.bit_count() for n in reached)


@lru_cache(maxsize=100000)
def edge(mask, shapes):
    return sum(1 << j for j, c in enumerate(shapes) if mask & (1 << c))


def prefix_check(root, half, limit):
    full = root / "decisions.csv.gz"
    cutoff = limit // 60

    def before(f):
        return takewhile(lambda x: int(x.split(b",", 3)[2]) <= cutoff, f)

    with gzip.open(full, "rb") as a, half.open("rb") as b:
        assert next(a) == next(b)
        h = hashlib.sha256()
        count = 0
        for x, y in zip(before(a), before(b), strict=True):
            assert x == y
            h.update(x)
            count += 1
        assert count > 10000
    return {"rows": count, "cutoff_tick": cutoff, "digest": h.hexdigest()}


class Ledger:
    def __init__(self):
        self.queue = []
        self.pos = 0
        self.done = Counter()
        self.resolved = Counter()
        self.paid = 0.0
        self.credit = 32
        self.last = 0
        self.n = 0


def check(root, half):
    arr = [
        tuple(map(int, s.split())) for s in (root / "pai.txt").read_text().splitlines()
    ]
    prefix = prefix_check(root, half, arr[49999][0])
    owners = [u for t, u in arr]
    submissions = Counter(owners)
    profiles = [mix(u + 1931) % 13 for u in range(len(submissions))]
    public = [
        x
        for x in json.loads(Path("scale/evidence/catalog.json").read_text())
        if x["menu"] == 5
    ]
    messages = {
        (int(x["trial"]), int(x["task"]), int(x["q"])): x
        for x in rows(Path("negotiate/evidence/messages.csv"))
        if x["menu"] == "5"
    }
    states = defaultdict(Ledger)
    num = 0
    with gzip.open(root / "decisions.csv.gz", "rt") as f:
        for x in csv.DictReader(f):
            name = x["priority"], x["rule"]
            book = states[name]
            book.n += 1
            tick = int(x["tick"])
            now = tick * 60
            assert tick > book.last
            if book.queue:
                assert tick == book.last + 1
            else:
                assert tick == arr[book.pos][0] // 60 + 1
            book.credit = min(32, book.credit + (tick - book.last) * 2)
            book.last = tick
            while book.pos < len(arr) and arr[book.pos][0] < now:
                book.queue.append(book.pos)
                book.pos += 1
            assert len(book.queue) == int(x["pending"])
            if name[0] == "fair":
                book.queue.sort(
                    key=lambda j: (
                        (book.done[owners[j]] + 1) / (book.resolved[owners[j]] + 2),
                        j,
                    )
                )
            active = book.queue[:128]
            users = list(dict.fromkeys(owners[j] for j in active))
            assert len(users) == int(x["users"])
            seed = tick * 1000003
            shapes = tuple(mix(seed + j) % 18 for j in range(5))
            trial = mix(seed + 421) % 3

            def choices(extra, active=active, shapes=shapes):
                return tuple(
                    edge(
                        public[3 * profiles[owners[j]]]["base"]
                        | extra.get(owners[j], 0),
                        shapes,
                    )
                    for j in active
                )

            assert optimum(choices({})) == int(x["base"])
            initial, chosen = pairs(x["initial"]), pairs(x["chosen"])
            for ids in [initial, chosen]:
                assert len(ids) == len({i for i, q in ids}) <= 2
            action = x["action"]
            if initial:
                assert book.credit >= 16 and name[1] != "menu"
                if name[1].startswith("gate_"):
                    assert action == (
                        name[1][5:] if book.credit >= 24 and len(users) >= 2 else "stop"
                    )
                else:
                    assert action == name[1]
            else:
                assert not chosen and action == "off"
            spent = 0.0
            barrier = 0.0
            extra = {}
            pre = () if action in ("off", "direct") else initial
            if action == "direct":
                assert initial == chosen
            if action == "stop":
                assert set(chosen) <= set(pre)
            offers = {
                (i, q): messages[trial, profiles[users[i]], q]
                for i, q in set(initial + chosen)
            }
            for k in pre:
                duration = float(offers[k]["cpu"])
                spent += duration
                if action != "stop":
                    barrier = max(barrier, duration)
            for k in chosen:
                a = offers[k]
                remaining = (
                    float(a["first"])
                    + float(a["tail"])
                    + (0 if k in pre else float(a["cpu"]))
                )
                ttl = 8 - (float(a["cpu"]) if action == "stop" else barrier)
                spent += min(ttl, remaining)
                if remaining <= ttl:
                    extra[users[k[0]]] = int(a["extra"])
            book.credit -= spent
            book.paid += spent
            assert (
                abs(spent - float(x["cost"])) < 1e-7
                and abs(book.credit - float(x["credit"])) < 1e-6
                and book.credit >= 0
            )
            match = pairs(x["assignment"])
            legal = choices(extra)
            assert (
                len(match)
                == len({j for j, s in match})
                == len({s for j, s in match})
                == optimum(legal)
            )
            served = set()
            for j, s in match:
                assert legal[active.index(j)] & (1 << s)
                served.add(j)
                book.done[owners[j]] += 1
            keep = []
            for j in book.queue:
                age = tick - arr[j][0] // 60
                assert 1 <= age <= 3
                if j in served or age == 3:
                    book.resolved[owners[j]] += 1
                else:
                    keep.append(j)
            book.queue = keep
            num += 1
    assert len(states) == 14
    for x in rows(root / "runs.csv"):
        src, p, k, r, priority, policy, rate = parse(x)
        if (src, p, r, rate) != ("pai", 60, 0, 2):
            continue
        b = states[priority, policy]
        assert b.resolved == submissions and not b.queue and b.n == int(x["ticks"])
        assert abs(b.paid - float(x["paid"])) < 1e-6 and sum(b.done.values()) == int(
            x["served"]
        )
    with gzip.open(root / "tenants.csv.gz", "rt") as f:
        for x in csv.DictReader(f):
            if (
                x["source"] == "pai"
                and x["period"] == "60"
                and x["rotation"] == "0"
                and x["rate"] == "2"
            ):
                assert states[x["priority"], x["policy"]].done[int(x["uid"])] == int(
                    x["done"]
                )
    result = {"verified_epochs": num, "prefix": prefix}
    print(result)
    (root / "audit.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    check(Path(sys.argv[1]), Path(sys.argv[2]))
