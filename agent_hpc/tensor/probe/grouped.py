"""Additional test. A single plan can cover repeated requests within an announced version."""

import json
import random
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from experiment import (
    HERE,
    MB,
    D,
    Q,
    Test,
    candidates,
    edges,
    graph,
    rank,
    solve,
    write,
)

F = json.loads((HERE / "followup.json").read_text())["reuse"]


def one(test, names, owner, slots, w, menu):
    service = [names[i] for i in owner]
    public = [test.menu(n, menu) for n in service]
    base = [edges(v, slots, b) for v, b in zip(public, w, strict=True)]
    g = graph(base)
    plans = defaultdict(dict)
    costs = {}
    for i, q, m, c in candidates(public, slots, w, g, F["prep"]):
        plans[owner[i], q][i] = m
        costs[owner[i], q] = c
    options = (
        [()]
        + [(p,) for p in plans]
        + [s for s in combinations(plans, 2) if s[0][0] != s[1][0]]
    )

    def gain(bundle):
        h = list(g)
        for p in bundle:
            for i, v in plans[p].items():
                h[i] |= v
        return rank(tuple(h)) - rank(g)

    def volume(bundle):
        return sum(mask.bit_count() for p in bundle for mask in plans[p].values())

    def cost(bundle):
        return sum(costs[p] for p in bundle)

    def score(bundle):
        return gain(bundle), -len(bundle), volume(bundle), -cost(bundle)

    picks = {
        "static": (),
        "joint": max(options, key=score),
        "separate": max(
            options,
            key=lambda s: (sum(gain((p,)) for p in s), -len(s), volume(s), -cost(s)),
        ),
        "frequency": max(
            options,
            key=lambda s: (sum(owner.count(p[0]) for p in s), volume(s), -cost(s)),
        ),
        "edges": max(options, key=lambda s: (volume(s), -cost(s))),
    }
    best = ()
    for _ in range(F["budget"]):
        best = max(
            [s for s in options if set(best) <= set(s) and len(s) <= len(best) + 1],
            key=score,
        )
    picks["greedy"] = best
    # Reveal hidden records only after every policy has made its choices.
    actual = {
        (i, q): test.open(n, q, test.menu(n, menu))
        for i, n in enumerate(names)
        for q in Q
    }
    ready = {k: z for k, (z, c) in actual.items() if z and c <= F["prep"]}
    start = solve(base)

    def replay(keys):
        rows = base.copy()
        for p in keys:
            if p not in ready:
                continue
            for i, a in enumerate(owner):
                if a == p[0]:
                    rows[i] = edges(public[i] + [ready[p]], slots, w[i])
        chosen = solve(rows) if rank(graph(rows)) > len(start) else start
        ok = sum(
            test.real[h]["seconds"] <= slots[j][1]
            and test.real[h]["peak"] <= slots[j][0] * MB
            for i, j, h in chosen
        )
        return {
            "asks": len(keys),
            "pred": gain(keys),
            "scheduled": len(chosen),
            "done": ok,
            "fail": len(chosen) - ok,
            "seconds": sum(min(F["prep"], actual[k][1]) for k in keys),
        }

    return {
        k: dict(actions=" ".join(f"{i}@{q}" for i, q in keys), **replay(keys))
        for k, keys in picks.items()
    }


def run(root):
    (root / "followup.json").write_bytes((HERE / "followup.json").read_bytes())
    test = Test(root)
    result = []
    traces = []
    rng = random.Random(F["seed"])
    for t in range(F["epochs"]):
        names = rng.sample(test.names, len(F["copies"]))
        who = [i for i, n in enumerate(F["copies"]) for _ in range(n)]
        rng.shuffle(who)
        slots = [
            (rng.choice(Q), rng.choice(D["slot_lengths"])) for _ in range(F["slots"])
        ]
        w = [
            (a, rng.randrange(a, len(slots)))
            for a in [rng.randrange(len(slots)) for _ in who]
        ]
        traces.append(
            {"epoch": t, "tenants": names, "owner": who, "slots": slots, "windows": w}
        )
        for m in F["menus"]:
            rows = one(test, names, who, slots, w, m)
            for k, x in rows.items():
                result.append(dict(epoch=t, menu=m, actor=k, **x))
    (root / "groups.jsonl").write_text("".join(json.dumps(x) + "\n" for x in traces))
    write(root / "grouped.csv", result)
    grouped = defaultdict(list)
    for r in result:
        grouped[r["menu"], r["actor"]].append(r)
    sums = [
        dict(
            menu=m,
            actor=k,
            n=len(rs),
            **{
                key: sum(r[key] for r in rs)
                for key in ("asks", "pred", "scheduled", "done", "fail", "seconds")
            },
        )
        for (m, k), rs in grouped.items()
    ]
    write(root / "groups.csv", sums)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
