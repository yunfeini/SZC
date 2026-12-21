"""Rebuild all public paths, private search outputs and numerical evidence without CUDA."""

import hashlib
import json
import random
import sys
from itertools import product
from pathlib import Path

from collect import inputs
from experiment import MB, D, Q, Test, read, write
from setup_lab import tree

from kernel import Task, cfg
from plan import options, rule


def run(root):
    names, fixed = inputs()
    x = Test(root)
    assert x.names == names and len(names) == 13 and len(fixed) == 65
    env = json.loads((root / "environment.json").read_text())
    assert (
        env["menu_sha"]
        == hashlib.sha256(Path("evidence/fixed.jsonl").read_bytes()).hexdigest()
    )
    tasks = {n: Task(n, False) for n in names}
    rng = random.Random(D["seed"])
    order = names.copy()
    rng.shuffle(order)
    expected = []
    physical = []
    for n in order:
        qs = Q.copy()
        rng.shuffle(qs)
        keys = {
            r["hash"]: r for r in fixed if r["case"] == n and r["peak"] <= max(Q) * MB
        }
        for q in qs:
            expected.append((n, q))
            offer = x.offers[n, q]
            opts = options(tasks[n], q * MB)
            assert (
                offer["menu"] == opts
                and offer["choice"] == rule(opts)
                and offer["search"] > 0
            )
            val = opts.get(offer["choice"])
            if val:
                keys[val["hash"]] = val
        seq = list(keys)
        rng.shuffle(seq)
        physical.extend(seq)
    assert expected == list(x.offers) and len(expected) == len(
        read(root / "offers.jsonl")
    )
    oldhashes = {z["hash"] for z in fixed}
    service = read(root / "service.jsonl")
    cal = read(root / "profile.jsonl")
    assert [z["hash"] for z in service] == physical
    assert [z["hash"] for z in cal] == [h for h in physical if h not in oldhashes]
    assert all(r["known"] == (r["hash"] in oldhashes) for r in service)
    for row in fixed + cal + service:
        t = tasks[row["case"]]
        tree(t, row)
        assert (
            0 < row["peak"]
            and row["seconds"] > 0
            and row["ok"]
            and row["dtype"] == t.dtype
        )
        assert complex(*row["ref"]) == t.check
        assert (
            row["rel"]
            == abs(complex(*row["value"]) - t.check) / abs(t.check)
            <= cfg["rtol"][t.dtype]
        )
    # Verify the exact hash of each member of the expanded static library.
    for n, t in tasks.items():
        s = {
            t.describe(k, t.build(k, count))["hash"]
            for k, count in product(["size", "work"], [1, 2, 4, 8, 16])
        }
        assert s == x.ten[n]
    rows = []
    for (n, q), offer in sorted(x.offers.items()):
        choice = offer["menu"].get(offer["choice"])
        h = choice["hash"] if choice else ""
        p = x.cal.get(h)
        r = x.real.get(h)
        rows.append(
            {
                "case": n,
                "quota": q,
                "choice": offer["choice"],
                "candidates": len(offer["menu"]),
                "hash": h,
                "in2": int(h in {z["hash"] for z in x.menu(n, 2)}),
                "in5": int(h in oldhashes),
                "in10": int(h in x.ten[n]),
                "search": offer["search"],
                "cal_s": p["seconds"] if p else "",
                "real_s": r["seconds"] if r else "",
                "fits": int(p is not None and p["peak"] <= q * MB),
                "peak_mib": r["peak"] / MB if r else "",
            }
        )
    write(root / "paths.csv", rows)
    print(
        "Verified",
        len(fixed),
        "menu records,",
        len(expected),
        "graph searches,",
        len(cal),
        "calibrations and",
        len(service),
        "fresh measurements.",
    )
    print(
        "Offers, in 2/5/10 menus:",
        sum(bool(z["hash"]) for z in rows),
        *[sum(r[k] for r in rows) for k in ["in2", "in5", "in10"]],
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
