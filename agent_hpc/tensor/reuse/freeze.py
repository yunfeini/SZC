import csv
import hashlib
import json
import sys
from itertools import combinations
from pathlib import Path

from inputs import BASE, CATS, MB, Q, Test, edges, graph

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / "design.json").read_text())
TR = Path("stream/evidence")


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def write(path, rows):
    with path.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def mask(plans):
    return graph([edges(plans, CATS, (0, 17))])[0]


def compact(plans):
    full = mask(plans)
    for k in range(1, len(plans) + 1):
        feasible = [ps for ps in combinations(plans, k) if mask(ps) == full]
        if feasible:
            return min(feasible, key=lambda ps: sum(x["seconds"] for x in ps))
    raise ValueError("No cover")


def freeze(root):
    root.mkdir(exist_ok=True)
    (root / "design.json").write_bytes((HERE / "design.json").read_bytes())
    paths = (
        [
            Path(x)
            for x in (
                "scale/search.cpp",
                "scale/bounded.cpp",
                "negotiate/replay.cpp",
                "stream/sim.cpp",
                "../experiments/platform.xml",
                "scale/evidence/catalog.json",
                "scale/evidence/catalog.txt",
                "negotiate/evidence/messages.txt",
                "negotiate/evidence/messages.csv",
                "evidence/fixed.jsonl",
                "evidence/library.json",
                "poisson/evidence/search.csv",
            )
        ]
        + [
            TR / x
            for x in (
                "runs.csv",
                "controls/runs.csv",
                "pai.txt",
                "hpc.txt",
                "design.json",
            )
        ]
        + [
            BASE / x
            for x in (
                "environment.json",
                "offers.jsonl",
                "profile.jsonl",
                "service.jsonl",
            )
        ]
    )
    (root / "inputs.json").write_text(
        json.dumps(
            {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
            indent=1,
        )
        + "\n"
    )
    t = Test(BASE)
    pub = [
        x
        for x in json.loads(Path("scale/evidence/catalog.json").read_text())
        if x["menu"] == 5
    ]
    messages = [
        x for x in read(Path("negotiate/evidence/messages.csv")) if x["menu"] == "5"
    ]
    assert all(int(x["unsafe"]) == 0 for x in messages)
    plan_rows = []
    menu_rows = []
    text = []
    for i, n in enumerate(t.names):
        m = t.menu(n, 5)
        opts = {}
        b = mask(m)
        for j, q in enumerate(Q):
            p = pub[i * 3 + j]
            assert (p["name"], p["quota"], p["base"]) == (n, q, b)
            option, delay = t.open(n, q, m)
            if not p["pred"]:
                assert not option or not (mask([option]) & ~b)
                continue
            rec = [x for x in messages if int(x["task"]) == i and int(x["q"]) == j]
            assert len(rec) == 3 and len({x["status"] for x in rec}) == 1
            extra = mask([option]) & ~b if option else 0
            assert all((int(x["extra"]) & ~extra) == 0 for x in rec)
            if extra:
                assert all(x["status"] == "new" for x in rec)
            opts[q] = (delay, option)
            plan_rows.append(
                {
                    "task": i,
                    "quota": q,
                    "status": rec[0]["status"],
                    "plan": option["hash"] if option else "",
                    "cost": delay,
                    "extra": extra,
                    "online_union": int(rec[0]["extra"])
                    | int(rec[1]["extra"])
                    | int(rec[2]["extra"]),
                    "available8": int(delay <= 8),
                }
            )
        for mode, cap in [("menu", 0), ("static8", 8), ("offline", float("inf"))]:
            plans = m + [
                x
                for c, x in opts.values()
                if x and c <= cap and x["hash"] not in {z["hash"] for z in m}
            ]
            small = compact(plans)
            for subset in [plans, small]:
                for j, x in enumerate(edges(subset, CATS, (0, 17))):
                    if x:
                        y = t.real[x["hash"]]
                        assert (
                            y["ok"]
                            and y["seconds"] <= CATS[j][1]
                            and y["peak"] <= CATS[j][0] * MB
                        )
            cost = sum(min(c, cap) for c, x in opts.values())
            menu_rows.append(
                {
                    "task": i,
                    "name": n,
                    "mode": mode,
                    "base": mask(plans),
                    "cells": mask(plans).bit_count(),
                    "added": (mask(plans) & ~b).bit_count(),
                    "cost": cost,
                    "size": len(small),
                    "cover": "|".join(x["hash"] for x in small),
                }
            )
            if cap:
                text.extend([mask(plans), cost])
        for trial in range(3):
            mm = b
            cost = 0.0
            for a in messages:
                if int(a["trial"]) != trial or int(a["task"]) != i:
                    continue
                c = sum(float(a[field]) for field in ["cpu", "first", "tail"])
                cost += min(c, 8)
                if c <= 8:
                    mm |= int(a["extra"])
            text.extend([mm, cost])
            menu_rows.append(
                {
                    "task": i,
                    "name": n,
                    "mode": f"warm{trial}",
                    "base": mm,
                    "cells": mm.bit_count(),
                    "added": (mm & ~b).bit_count(),
                    "cost": cost,
                    "size": "",
                    "cover": "",
                }
            )
    (root / "static.txt").write_text(" ".join(map(str, text)) + "\n")
    write(root / "menus.csv", menu_rows)
    write(root / "offers.csv", plan_rows)


if __name__ == "__main__":
    freeze(Path(sys.argv[1]))
