"""Independent SciPy replay, including the single-query policy and the 8 s clock."""

import json
import sys
from pathlib import Path

import numpy as np
from check import decode, rank
from inputs import D
from report import groups, read, write


def run(root):
    tab = json.loads((root / "catalog.json").read_text())
    base, extra, delay = [
        np.array([x[k] for x in tab]).reshape(2, 13, 3)
        for k in ("base", "extra", "delay")
    ]
    stats = []
    for mode, n in groups():
        file = root / f"{mode}-{n}.csv"
        schedules = file.with_suffix(".txt").read_text().splitlines()
        raw = read(file)
        bounds = read(root / "bounds" / file.name)
        for menu, m in enumerate(D["menus"]):
            counts = {
                "single": 0,
                "single_asks": 0,
                "greedy": 0,
                "joint": 0,
                "fast_greedy": 0,
                "bounded": 0,
                "old_greedy": 0,
                "old_joint": 0,
            }
            for line, x, b in zip(
                schedules, raw[menu::2], bounds[menu::2], strict=True
            ):
                data = np.fromstring(line, sep=" ", dtype=int)
                epoch, agents, nr, ns = data[:4]
                assert (
                    epoch == int(x["epoch"]) == int(b["epoch"])
                    and agents == n
                    and int(x["menu"]) == m
                )
                t, u, slots, w = np.split(data[4:], (n, n + nr, n + nr + ns))
                j = np.arange(ns)
                windows = (w[::2, None] <= j) & (j <= w[1::2, None])
                masks = windows * (1 << slots)
                public = base[menu, t[u], 0, None]
                mat = (public & masks) != 0
                v = rank(mat)
                assert v == int(x["base"])
                cache = {(): 0}

                def replay(
                    keys,
                    s=0,
                    menu=menu,
                    t=t,
                    cache=cache,
                    mat=mat,
                    masks=masks,
                    u=u,
                    v=v,
                ):
                    ok = tuple(
                        (i, q)
                        for i, q in keys
                        if extra[menu, t[i], q]
                        and delay[menu, t[i], q] + s <= D["deadline"]
                    )
                    if ok not in cache:
                        edges = mat.copy()
                        for i, q in ok:
                            rows = u == i
                            edges[rows] |= (masks[rows] & extra[menu, t[i], q]) != 0
                        cache[ok] = rank(edges) - v
                    return cache[ok]

                for policy, timekey, label in [
                    ("joint", "decision_us", "bounded"),
                    ("greedy", "fast_greedy_us", "fast_greedy"),
                ]:
                    keys = decode(x[policy + "_keys"])
                    g = replay(keys)
                    assert g == int(x[policy + "_gain"])
                    counts[policy] += g
                    counts["old_" + policy] += replay(
                        keys, float(x[policy + "_us"]) / 1e6
                    )
                    counts[label] += replay(keys, float(b[timekey]) / 1e6)
                    if policy == "greedy":
                        counts["single"] += replay(keys[:1])
                        counts["single_asks"] += bool(keys)
            stats.append(dict(mode=mode, n=n, menu=m, **counts))
    write(root / "clock.csv", stats)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
