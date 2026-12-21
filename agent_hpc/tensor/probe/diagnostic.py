"""Exhaust the one- and two-query responses for the follow-up; export concrete counterfactual placements."""

import csv
import json
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from experiment import MB, Q, Test, edges, graph, rank, read, solve, write
from grouped import F


def entries(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def analyze(root):
    data = Test(root)
    ix = {
        (int(x["epoch"]), int(x["menu"]), x["actor"]): x
        for x in entries(root / "grouped.csv")
    }
    results = []
    witnesses = []
    for t in read(root / "groups.jsonl"):
        e = t["epoch"]
        members = t["tenants"]
        slots = t["slots"]
        who = t["owner"]
        w = t["windows"]
        for m in F["menus"]:
            pub = [data.menu(members[i], m) for i in who]
            base = [edges(v, slots, b) for v, b in zip(pub, w, strict=True)]
            offers = {
                (i, q): data.open(n, q, data.menu(n, m))
                for i, n in enumerate(members)
                for q in Q
            }
            ready = {k: r for k, (r, s) in offers.items() if r and s <= F["prep"]}
            full = {k: r for k, (r, s) in offers.items() if r}
            assert all(r["hash"] in data.ten[members[k[0]]] for k, r in full.items())

            def extra(keys, pool=ready, who=who, pub=pub, w=w, slots=slots):
                return [
                    edges(
                        v + [pool[k] for k in keys if k in pool and k[0] == who[i]],
                        slots,
                        w[i],
                    )
                    for i, v in enumerate(pub)
                ]

            def evaluate(rows, slots=slots):
                picked = solve(rows)
                ok = 0
                assignments = []
                for i, j, h in picked:
                    real = data.real[h]
                    passed = (
                        real["peak"] <= slots[j][0] * MB
                        and real["seconds"] <= slots[j][1]
                    )
                    ok += passed
                    assignments.append(
                        {
                            "job": i,
                            "slot": j,
                            "hash": h,
                            "ok": passed,
                            "seconds": real["seconds"],
                            "mib": real["peak"] / MB,
                        }
                    )
                return {
                    "done": ok,
                    "placed": assignments,
                    "edges": [[int(bool(z)) for z in row] for row in rows],
                }

            before = evaluate(base)

            def counter(s, base=base, extra=extra, evaluate=evaluate, before=before):
                rows = extra(s)
                return (
                    evaluate(rows)
                    if rank(graph(rows)) > len(before["placed"])
                    else before
                )

            def keys(k, e=e, m=m):
                return [
                    tuple(map(int, z.split("@")))
                    for z in ix[e, m, k]["actions"].split()
                ]

            a = keys("joint")
            for k in ("joint", "greedy", "separate", "edges", "frequency", "static"):
                assert counter(keys(k))["done"] == int(ix[e, m, k]["done"])
            single = {k: counter([k])["done"] for k in ready}
            best1 = max([before["done"], *single.values()])
            eligible = [s for s in combinations(ready, 2) if s[0][0] != s[1][0]]
            best2 = max([best1] + [counter(z)["done"] for z in eligible])
            compiled = evaluate(extra(list(full), full))["done"]
            after = counter(a)
            singles = [counter([k]) for k in a]
            complementary = (
                len(a) == 2
                and all(x["done"] == before["done"] for x in singles)
                and after["done"] > before["done"]
            )
            row = {
                "epoch": e,
                "menu": m,
                "static": before["done"],
                "joint": after["done"],
                "greedy": int(ix[e, m, "greedy"]["done"]),
                "compiled": compiled,
                "best1": best1,
                "best2": best2,
                "pair_only": int(best1 == before["done"] < best2),
                "complement": int(complementary),
            }
            results.append(row)
            if complementary or row["joint"] != row["greedy"]:
                witnesses.append(
                    dict(
                        t,
                        **row,
                        queries=[
                            {
                                "tenant": i,
                                "q": q,
                                "paid": offers[i, q][1],
                                "ready": (i, q) in ready,
                            }
                            for i, q in a
                        ],
                        outcomes=[before, *singles, after],
                    )
                )
    write(root / "limits.csv", results)
    (root / "witness.json").write_text(json.dumps(witnesses, indent=1) + "\n")
    for m in F["menus"]:
        print(
            m,
            {
                k: sum(x[k] for x in results if x["menu"] == m)
                for k in list(results[0])[2:]
            },
        )
    primary = entries(root / "primary.csv")
    stats = defaultdict(dict)
    for r in primary:
        stats[r["epoch"]][r["actor"]] = r
    assert len(stats) == 300
    diffs = []
    for k in stats["0"]:
        pairs = [(d[k], d["stop"]) for d in stats.values()]
        diffs.append(
            {
                "other": k,
                "same_actions": sum(a["actions"] == b["actions"] for a, b in pairs),
                "stop_wins": sum(int(a["done"]) < int(b["done"]) for a, b in pairs),
                "stop_losses": sum(int(a["done"]) > int(b["done"]) for a, b in pairs),
            }
        )
    write(root / "pairs.csv", diffs)
    cohort = []
    for n in data.names:
        results = [data.open(n, q, data.menu(n, 5)) for q in Q]
        unique = {r["hash"]: r for r, c in results if r and "mode" not in r}
        cohort.append(
            {
                "case": n,
                "unique_extra": len(unique),
                "search_s": sum(data.offers[n, q]["search"] for q in Q),
                "calibration_s": sum(x["seconds"] for x in unique.values()),
            }
        )
    write(root / "compile.csv", cohort)


if __name__ == "__main__":
    analyze(Path(sys.argv[1]))
