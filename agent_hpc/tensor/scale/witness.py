"""Recover a shortest alternating path starting from the public optimum."""

import json
import sys
from collections import deque
from pathlib import Path

import numpy as np
from check import Independent, decode
from inputs import BASE, Q, Test
from report import read
from scipy.optimize import linear_sum_assignment


def show(root):
    r = next(
        x
        for x in read(root / "local-128.csv")
        if x["menu"] == "5" and x["best1"] == "0" and int(x["joint_gain"]) > 0
    )
    e = int(r["epoch"])
    case = Independent(Test(BASE), 128, e, "local", 5)
    keys = decode(r["joint_keys"])
    assert (
        len(keys) == 2
        and max(case.gain([k]) for k in case.offers) == 0
        and case.gain(keys) == 1
    )
    M = case.old.copy()
    asked = []
    for k in keys:
        u, q = k
        for i, row in case.additional[k].items():
            M[i] = row
        asked.append(
            {
                "agent": u,
                "quota": Q[q],
                "name": case.names[u],
                "delay": case.offers[k][1],
                "single": case.base + case.gain([k]),
            }
        )
    a, b = linear_sum_assignment(case.old, maximize=True)
    old = {int(j): int(i) for i, j in zip(a, b, strict=True) if case.old[i, j]}
    todo = deque((i, []) for i in range(len(M)) if i not in old.values())
    seen = set()
    while todo:
        i, path = todo.popleft()
        if i in seen:
            continue
        seen.add(i)
        for j in map(int, np.flatnonzero(M[i])):
            x = path + [
                {
                    "request": i,
                    "agent": int(case.owner[i]),
                    "slot": j,
                    "shape": case.slots[j],
                    "displaced": old.get(j),
                    "new": not bool(case.old[i, j]),
                }
            ]
            if j in old:
                todo.append((old[j], x))
                continue
            assert {s["agent"] for s in x if s["new"]} == {k[0] for k in keys}
            out = {
                "mode": "local",
                "agents": 128,
                "menu": 5,
                "epoch": e,
                "base": case.base,
                "asked": asked,
                "singles_checked": len(case.offers),
                "joint": case.base + 1,
                "path": x,
            }
            (root / "witness.json").write_text(json.dumps(out, indent=2) + "\n")
            return
    raise AssertionError("missing path")


if __name__ == "__main__":
    show(Path(sys.argv[1]))
