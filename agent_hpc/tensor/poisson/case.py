"""Reconstruct a strict two-reply example on the audited FIFO trajectory."""

import csv
import gzip
import json
import sys
from pathlib import Path

from catalog import CATS, TR, read, write
from check import edge, mix, optimum, pairs
from spec import D


def reconstruct(root, arm):
    profiles = {i: mix(i + 1931) % 13 for i in range(252)}
    arr = [
        tuple(map(int, s.split())) for s in (TR / "pai.txt").read_text().splitlines()
    ]
    static = {
        int(x["task"]): int(x["base"])
        for x in read(root / "static.csv")
        if x["menu"] == "menu"
    }
    messages = {
        (int(x["trial"]), int(x["task"]), int(x["q"])): x
        for x in read(root / "messages.csv")
    }
    pos = 0
    queue = []
    examples = []
    epochs = []
    with gzip.open(root / arm / "decisions.csv.gz", "rt") as f:
        for x in csv.DictReader(f):
            if x["rule"] != "replan":
                continue
            t = int(x["tick"])
            while pos < len(arr) and arr[pos][0] < 60 * t:
                queue.append(pos)
                pos += 1
            assert len(queue) == int(x["pending"])
            active = queue[:128]
            ids = [arr[j][1] for j in active]
            users = list(dict.fromkeys(ids))
            seed = t * 1000003
            trial = mix(seed + 421) % 3
            slots = tuple(mix(seed + j) % 18 for j in range(5))
            match = pairs(x["assignment"])
            b = int(x["base"])
            old = {u: edge(static[profiles[u]], slots) for u in users}
            replies = {
                (u, q): messages[trial, profiles[u], q] for u in users for q in range(3)
            }
            key = "cpu_mask" if arm == "shape" else "pred"
            sizes = [
                sum(edge(int(replies[u, q][key]), slots) != 0 for q in range(3))
                for u in users
            ]
            combos = (sum(sizes) ** 2 - sum(k * k for k in sizes)) // 2
            bundle = [(users[i], q) for i, q in pairs(x["chosen"])]
            joint = strict = False
            if len(bundle) == 2 and len(match) > b:
                new = {
                    k: edge(int(a["actual"]), slots)
                    if float(a["cpu"]) + float(a["tail"]) <= 8
                    else 0
                    for k, a in replies.items()
                }

                def single(k, old=old, new=new, ids=ids):
                    return optimum(
                        tuple(old[u] | (new[k] if k[0] == u else 0) for u in ids)
                    )

                joint = all(single(k) == b for k in bundle)
                strict = joint and all(single(k) == b for k in replies)
                if strict:

                    def indexes(bits):
                        return [i for i in range(5) if bits & (1 << i)]

                    examples.append(
                        {
                            "info": arm,
                            "tick": t,
                            "trial": trial,
                            "slot_mib_s": [CATS[i] for i in slots],
                            "base": b,
                            "best_single": max(map(single, replies)),
                            "joint": len(match),
                            "public_pairs": combos,
                            "requests": [
                                {
                                    "job": j,
                                    "tenant": u,
                                    "grid": D["grids"][profiles[u]][0],
                                    "registered": indexes(old[u]),
                                    "assigned": dict(match).get(j),
                                }
                                for j, u in zip(active, ids)
                            ],
                            "chosen": [
                                {
                                    "tenant": u,
                                    "quota": int(replies[u, q]["quota"]),
                                    "width": int(replies[u, q]["width"]),
                                    "adds": indexes(new[u, q]),
                                }
                                for u, q in bundle
                            ],
                            "all_single": [
                                {
                                    "tenant": u,
                                    "quota": int(a["quota"]),
                                    "adds": indexes(new[u, q]),
                                    "count": single((u, q)),
                                }
                                for (u, q), a in replies.items()
                            ],
                        }
                    )
            epochs.append((combos, len(bundle) == 2, int(joint), int(strict)))
            served = {j for j, s in match if s >= 0}
            queue = [j for j in queue if j not in served and t - arr[j][0] // 60 < 3]
    row = next(
        x
        for x in read(root / arm / "runs.csv")
        if x["source"] == "pai"
        and x["period"] == "60"
        and x["rotation"] == "0"
        and x["policy"] == "replan"
    )
    assert int(row["complement"]) == sum(x[2] for x in epochs) and int(
        row["hit"]
    ) == len(examples)
    groups = []
    for lo, hi in [(0, 0), (1, 9), (10, 49), (50, 199), (200, 100000)]:
        subset = [x for x in epochs if lo <= x[0] <= hi]
        if subset:
            groups.append(
                {
                    "info": arm,
                    "min_pairs": lo,
                    "max_observed": max(x[0] for x in subset),
                    "epochs": len(subset),
                    "two": sum(x[1] for x in subset),
                    "complement": sum(x[2] for x in subset),
                    "strict_hits": sum(x[3] for x in subset),
                }
            )
    return examples, groups


if __name__ == "__main__":
    root = Path(sys.argv[1])
    cases = []
    groups = []
    for arm in ("primary", "shape"):
        xs, g = reconstruct(root, arm)
        cases.extend(xs)
        groups.extend(g)
    cases.sort(key=lambda x: (len(x["requests"]), x["tick"]))
    (root / "cases.json").write_text(json.dumps(cases, indent=2) + "\n")
    write(root / "pairs.csv", groups)
