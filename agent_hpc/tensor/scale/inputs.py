"""Public predictions and separate measured lookup tables for a finite slot vocabulary."""

import hashlib
import json
import random
import sys
from itertools import product
from pathlib import Path

from experiment import MB, Q, Test, candidates, edges, graph

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / "design.json").read_text())
BASE = Path("probe/evidence")
CATS = list(product(Q, D["slots"]))


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build(root):
    root.mkdir(exist_ok=True)
    (root / "design.json").write_bytes((HERE / "design.json").read_bytes())
    test = Test(BASE)
    assert Q == D["quotas"] and len(test.names) == 13
    table = []
    for m, name in product(D["menus"], test.names):
        menu = test.menu(name, m)
        row = edges(menu, CATS, (0, 17))
        base = graph([row])[0]
        pred = {
            q: (mask, c)
            for _, q, mask, c in candidates(
                [menu], CATS, [(0, 17)], (base,), D["deadline"]
            )
        }
        for q in Q:
            reply, delay = test.open(name, q, menu)
            paths = menu + ([reply] if reply else [])
            y = edges(paths, CATS, (0, 17))
            # Check all possible scheduled edges, so any maximum matching has the same delivery count.
            for j, z in enumerate(row + y):
                if z:
                    cap, b = CATS[j % 18]
                    real = test.real[z["hash"]]
                    assert (
                        real["ok"] and real["seconds"] <= b and real["peak"] <= cap * MB
                    )
            actual = (graph([y])[0] & ~base) if delay <= D["deadline"] else 0
            proposal, c = pred.get(q, (0, 0))
            table.append(
                {
                    "menu": m,
                    "name": name,
                    "quota": q,
                    "base": base,
                    "pred": proposal,
                    "forecast": c,
                    "extra": actual,
                    "delay": delay,
                }
            )
    (root / "catalog.json").write_text(json.dumps(table, indent=1) + "\n")
    which = [
        BASE / r
        for r in [
            "environment.json",
            "offers.jsonl",
            "service.jsonl",
            "profile.jsonl",
            "groups.jsonl",
            "limits.csv",
            "grouped.csv",
        ]
    ] + [Path("evidence/fixed.jsonl")]
    (root / "sources.json").write_text(
        json.dumps({str(p): digest(p) for p in which}, indent=1) + "\n"
    )
    with (root / "catalog.txt").open("w") as f:
        for z in table:
            print(z["base"], z["pred"], z["forecast"], z["extra"], z["delay"], file=f)


def intervals(r, n, k):
    starts = [r.randrange(k) for i in range(n)]
    return [(a, r.randrange(a, k)) for a in starts]


def draw(seed, t, n, mode):
    if mode == "split":
        r = random.Random(f"{seed}:{t}:split")
        per = n // 4
        templates = [k for k in r.sample(range(13), 4) for _ in range(per)]
        order = list(range(128))
        r.shuffle(order)
        owner = [a // (128 // n) for a in order]
        slots = [r.randrange(18) for _ in range(112)]
        w = intervals(r, 128, 112)
    else:
        r = random.Random(f"{seed}:{t}:{n}")
        templates = []
        while len(templates) < n:
            templates.extend(r.sample(range(13), min(13, n - len(templates))))
        owner = [i for i in range(n) for _ in range([3, 2, 2, 1][i % 4])]
        r.shuffle(owner)
        slots = [r.randrange(18) for _ in range(7 if mode == "fixed" else n * 7 // 4)]
        w = intervals(r, len(owner), len(slots))
        if mode == "local":
            w = [(a, min(a + 6, b)) for a, b in w]
    return templates, owner, slots, w


def emit(f, t, templates, owner, slots, w):
    print(
        t,
        len(templates),
        len(owner),
        len(slots),
        *templates,
        *owner,
        *slots,
        *(v for row in w for v in row),
        file=f,
    )


def queues(root, mode, n):
    name = f"{mode}-{n}.txt"
    with (root / name).open("w") as f:
        if mode == "check":
            names = Test(BASE).names
            for line in (BASE / "groups.jsonl").read_text().splitlines():
                x = json.loads(line)
                emit(
                    f,
                    x["epoch"],
                    [names.index(k) for k in x["tenants"]],
                    x["owner"],
                    [CATS.index(tuple(z)) for z in x["slots"]],
                    x["windows"],
                )
        else:
            for s, seed in enumerate(D["seeds"]):
                for t in range(D["per_seed"]):
                    emit(f, s * D["per_seed"] + t, *draw(seed, t, n, mode))


if __name__ == "__main__":
    out = Path(sys.argv[1])
    build(out)
    queues(out, "check", 4)
    for mode in D["modes"]:
        for n in D["split_agents" if mode == "split" else "agents"]:
            queues(out, mode, n)
