"""Announced, protected windows. Select probes strictly from public menus before opening replies."""

import csv
import json
import random
import sys
from collections import defaultdict
from functools import lru_cache
from itertools import combinations, product
from pathlib import Path

from scipy.optimize import linear_sum_assignment

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / "design.json").read_text())
R = json.loads((HERE / "replay.json").read_text())
Q = D["tiers_mib"]
MB = 2**20


def read(p):
    return list(map(json.loads, p.read_text().splitlines()))


def write(p, rows):
    with p.open("w") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def scenarios(names):
    rng = random.Random(R["seed"])
    for t in range(D["epochs"]):
        members = rng.sample(names, D["requests"])
        slots = [
            (rng.choice(Q), rng.choice(D["slot_lengths"])) for _ in range(D["slots"])
        ]
        first = [rng.randrange(len(slots)) for _ in members]
        bounds = [(k, rng.randrange(k, len(slots))) for k in first]
        yield t, members, slots, bounds


@lru_cache(maxsize=80000)
def rank(masks):
    if not masks:
        return 0
    a, *b = masks
    if not a:
        return rank(tuple(b))
    result = rank(tuple(b))
    while a:
        bit = a & -a
        a -= bit
        result = max(result, 1 + rank(tuple(m & ~bit for m in b)))
    return result


def graph(rows):
    return tuple(
        sum(1 << j for j, x in enumerate(row) if x is not None) for row in rows
    )


def edges(paths, slots, window):
    def pick(j, q, d):
        if not window[0] <= j <= window[1]:
            return None
        return min(
            (x for x in paths if x["peak"] <= q * MB and x["seconds"] <= d),
            key=lambda x: (x["seconds"], x["hash"]),
            default=None,
        )

    return [pick(j, q, d) for j, (q, d) in enumerate(slots)]


def solve(rows):
    # One dummy column per row. A cardinality advantage dominates all runtime differences.
    k = len(rows)
    penalty = k * max(D["slot_lengths"]) + 1
    a = [[x["seconds"] if x else 2 * penalty for x in v] + [penalty] * k for v in rows]
    u, v = linear_sum_assignment(a)
    picked = [
        (int(i), int(j), rows[i][j]["hash"])
        for i, j in zip(u, v, strict=True)
        if j < len(rows[0])
    ]
    assert len(picked) == rank(graph(rows))
    return picked


def candidates(public, slots, windows, g, prep):
    result = []
    for i, menu in enumerate(public):
        for q in Q:
            cost = min(
                m["seconds"] * max(1, m["peak"] / (q * MB))
                for m in menu
                if m["mode"] in ("work1", "size1")
            )
            if cost > prep:
                continue
            y = sum(
                1 << j
                for j, (mem, dur) in enumerate(slots)
                if windows[i][0] <= j <= windows[i][1] and mem >= q and dur >= cost
            )
            if y & ~g[i]:
                result.append((i, q, y & ~g[i], cost))
    return result


def gain(g, subset):
    h = list(g)
    for i, q, m, _ in subset:
        h[i] |= m
    return rank(tuple(h)) - rank(g)


def actions(proposals, g, budget, seed, initial):
    # Query budget <= 2, no more than one request to each tenant.
    answer = {"static": ()}
    for flex in (0, 1):
        choices = [x for x in proposals if flex or x[1] == min(Q)]
        bundles = [
            s
            for n in range(1, budget + 1)
            for s in combinations(choices, n)
            if len({x[0] for x in s}) == n
        ]

        def score(s):
            return sum(x[2].bit_count() for x in s), -sum(x[3] for x in s)

        independent = max(bundles, key=score, default=())
        joint = max(bundles, key=lambda s: (gain(g, s), *score(s)), default=())
        answer[f"g0{flex}"] = independent
        answer[f"g1{flex}"] = joint
        if flex:
            # Stop when deleting a query leaves the maximum expected matching unchanged.
            answer["stop"] = max(
                [()] + bundles, key=lambda s: (gain(g, s), -len(s), *score(s))
            )
            best = {}
            for x in choices:
                if x[0] not in best or x[3] < best[x[0]][3]:
                    best[x[0]] = x
            answer["first"] = tuple(list(best.values())[:budget])
            rng = random.Random(seed)
            order = choices.copy()
            rng.shuffle(order)
            randoms = {}
            for x in order:
                randoms.setdefault(x[0], x)
            answer["random"] = tuple(list(randoms.values())[:budget])
            # Greedy rematching after each forecast. Same features and tie-breaking.
            take = ()
            for _ in range(budget):
                possible = [
                    take + (x,) for x in choices if x[0] not in {y[0] for y in take}
                ]
                if possible:
                    take = max(possible, key=lambda s: (gain(g, s), *score(s)))
            answer["greedy"] = take
            # Follow-up after the primary grid. Let simpler strategies stop too.
            chosen = ()
            for x in take:
                if gain(g, chosen + (x,)) <= gain(g, chosen):
                    break
                chosen += (x,)
            answer["greedy_stop"] = chosen
            answer["rank_once"] = max(
                [()] + bundles,
                key=lambda s: (sum(gain(g, [x]) for x in s), -len(s), *score(s)),
            )
            unassigned = set(range(len(g))) - {i for i, j, h in initial}
            used = sum(1 << j for i, j, h in initial)
            for name, eligible in [
                ("unmatched", [v for v in choices if v[0] in unassigned]),
                (
                    "free_slot",
                    [v for v in choices if v[0] in unassigned and v[2] & ~used],
                ),
            ]:
                answer[name] = max(
                    [s for s in bundles if all(v in eligible for v in s)],
                    key=score,
                    default=(),
                )
    return {m: tuple(sorted((i, q) for i, q, y, c in s)) for m, s in answer.items()}


class Test:
    def __init__(self, root):
        self.root = root
        self.names = json.loads((root / "environment.json").read_text())["names"]
        self.fixed = read(Path("evidence/fixed.jsonl"))
        self.cal = {z["hash"]: z for z in self.fixed + read(root / "profile.jsonl")}
        self.real = {z["hash"]: z for z in read(root / "service.jsonl")}
        self.offers = {(r["case"], r["q"]): r for r in read(root / "offers.jsonl")}
        self.ten = {
            r["case"]: {z["hash"] for z in r["library"].values()}
            for r in json.loads(Path("evidence/library.json").read_text())
        }

    def menu(self, n, k):
        return [
            x
            for x in self.fixed
            if x["case"] == n and (k == 5 or x["mode"] in ("size1", "work1"))
        ]

    def open(self, n, q, menu):
        ans = self.offers[n, q]
        plan = ans["menu"].get(ans["choice"])
        if not plan:
            return None, ans["search"]
        r = self.cal[plan["hash"]]
        duplicate = r["hash"] in {z["hash"] for z in menu}
        return (r if r["peak"] <= q * MB and r["ok"] else None), ans["search"] + (
            0 if duplicate else r["seconds"]
        )

    def evaluation(self, members, slots, windows, menu, prep, budget, seed):
        public = [self.menu(n, menu) for n in members]
        base = [edges(x, slots, w) for x, w in zip(public, windows, strict=True)]
        g = graph(base)
        initial = solve(base)
        chosen = actions(
            candidates(public, slots, windows, g, prep), g, budget, seed, initial
        )
        # Everything below this boundary may inspect the hidden proposals.
        replies = {
            (i, q): self.open(n, q, public[i]) for i, n in enumerate(members) for q in Q
        }
        ready = {(i, q): r for (i, q), (r, c) in replies.items() if r and c <= prep}

        def actual(opts):
            return [self.real[z["hash"]] for z in opts if z["hash"] in self.real]

        oracle = graph(
            [edges(actual(v), slots, windows[i]) for i, v in enumerate(public)]
        )
        extra = []
        for (i, q), r in ready.items():
            mask = graph([edges(actual([r]), slots, windows[i])])[0] & ~oracle[i]
            if mask:
                extra.append((i, q, mask, 0))
        optimistic = rank(oracle) + max(
            (
                gain(oracle, s)
                for k in range(budget + 1)
                for s in combinations(extra, k)
                if len({x[0] for x in s}) == k
            ),
            default=0,
        )

        @lru_cache(None)
        def score(picks):
            rows = base.copy()
            for i, q in picks:
                if (i, q) in ready:
                    rows[i] = edges(public[i] + [ready[i, q]], slots, windows[i])
            # Do not replace a menu plan just to improve its predicted time.
            assigned = solve(rows) if rank(graph(rows)) > len(initial) else initial
            misses = late = memory = 0
            for i, j, h in assigned:
                z = self.real[h]
                fail = z["seconds"] > slots[j][1]
                over = z["peak"] > slots[j][0] * MB
                late += fail
                memory += over
                misses += fail or over or not z["ok"]
            delivered = len(assigned) - misses
            assert delivered <= optimistic
            return {
                "asks": len(picks),
                "ready": sum(x in ready for x in picks),
                "expired": sum(replies[x][1] > prep for x in picks),
                "paid": sum(min(prep, replies[x][1]) for x in picks),
                "scheduled": len(assigned),
                "done": delivered,
                "fail": misses,
                "late": late,
                "memory": memory,
                "menu_upper": rank(oracle),
                "upper": optimistic,
                "latent": optimistic - rank(oracle),
            }

        s0 = score(())["done"]
        for actor, keys in chosen.items():
            v = score(keys)
            yield dict(
                actor=actor,
                actions=" ".join(f"{i}@{q}" for i, q in keys),
                **v,
                net=v["done"] - s0,
            )


def aggregate(groups):
    out = []
    for (scenario, menu, prep, budget, actor), rs in groups.items():
        counts = {
            k: sum(x[k] for x in rs)
            for k in (
                "asks",
                "ready",
                "expired",
                "paid",
                "scheduled",
                "done",
                "fail",
                "late",
                "memory",
                "menu_upper",
                "upper",
                "latent",
                "net",
            )
        }
        out.append(
            dict(
                scenario=scenario,
                menu=menu,
                prep=prep,
                budget=budget,
                actor=actor,
                n=len(rs),
                **counts,
            )
        )
    return out


def run(root):
    test = Test(root)
    assert json.loads((root / "design.json").read_text()) == D
    (root / "replay.json").write_bytes((HERE / "replay.json").read_bytes())
    groups = defaultdict(list)
    traces = []
    examples = []
    rows = []
    for t, members, slots, window in scenarios(test.names):
        traces.append(
            {"epoch": t, "members": members, "slots": slots, "intervals": window}
        )
        for scenario, m, p, b in product(
            R["scenarios"], D["menus"], D["preparation_seconds"], D["budgets"]
        ):
            w = (
                window
                if scenario == "interval"
                else [(0, len(slots) - 1)] * len(members)
            )
            obs = list(test.evaluation(members, slots, w, m, p, b, seed=t + 916))
            common = {"scenario": scenario, "menu": m, "prep": p, "budget": b}
            for v in obs:
                groups[scenario, m, p, b, v["actor"]].append(v)
                rows.append(dict(epoch=t, **common, **v))
            if (scenario, m, p, b) == ("interval", 5, 8, 2):
                examples.extend(dict(epoch=t, **v) for v in obs)
    (root / "scenarios.jsonl").write_text("".join(json.dumps(x) + "\n" for x in traces))
    write(root / "trials.csv", rows)
    write(root / "primary.csv", examples)
    write(root / "results.csv", aggregate(groups))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
