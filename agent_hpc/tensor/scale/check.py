"""Independent SciPy assignment checks, historical differential test and live model audit."""

import sys
from itertools import combinations
from pathlib import Path

import numpy as np
from inputs import BASE, CATS, D, Q, Test, draw, edges
from report import ACTORS, groups, read
from scipy.optimize import linear_sum_assignment


def old(root):
    prior = read(BASE / "limits.csv")
    other = {(x["epoch"], x["menu"], x["actor"]): x for x in read(BASE / "grouped.csv")}
    rows = read(root / "check-4.csv")
    assert len(rows) == len(prior) == 1000
    for x, z in zip(rows, prior, strict=True):
        assert (
            x["epoch"] == z["epoch"]
            and x["menu"] == z["menu"]
            and x["base"] == z["static"]
        )
        for k in ["best1", "best2"]:
            assert int(x["base"]) + int(x[k]) == int(z[k])
        for k, v in [
            ("joint", "joint"),
            ("greedy", "greedy"),
            ("separate", "separate"),
            ("local", "edges"),
        ]:
            t = other[x["epoch"], x["menu"], v]
            assert (
                int(x["base"]) + int(x[k + "_gain"]) == int(t["done"])
                and x[k + "_asks"] == t["asks"]
            )
            assert abs(float(x[k + "_paid"]) - float(t["seconds"])) < 1e-7
    print("Historical parity across both menus, 500 queues and four strategies.")


def decode(s):
    return tuple(tuple(int(j) for j in x.split("@")) for x in s.split("|") if x)


def rank(M):
    u, v = linear_sum_assignment(M, maximize=True)
    return int(M[u, v].sum())


class Independent:
    def __init__(self, test, n, t, mode, m):
        templates, owner, slots, w = draw(D["seeds"][t // 100], t % 100, n, mode)
        self.names = [test.names[i] for i in templates]
        self.owner = np.array(owner)
        self.slots = [CATS[i] for i in slots]
        self.w = w
        self.test = test
        self.menu = m
        self.old = np.array([self.row(i, None) for i in range(len(w))], dtype=np.int8)
        self.base = rank(self.old)
        self.offers = {
            (u, q): test.open(name, Q[q], test.menu(name, m))
            for u, name in enumerate(self.names)
            for q in range(3)
        }
        self.additional = {}
        for k, (a, c) in self.offers.items():
            if not a or c > 8:
                continue
            rows = {int(i): self.row(i, a) for i in np.nonzero(self.owner == k[0])[0]}
            if any(np.any(z != self.old[i]) for i, z in rows.items()):
                self.additional[k] = rows

    def row(self, i, a):
        n = self.names[self.owner[i]]
        p = self.test.menu(n, self.menu) + ([a] if a else [])
        return np.array(
            [int(z is not None) for z in edges(p, self.slots, self.w[i])], dtype=np.int8
        )

    def gain(self, keys, lag=0):
        x = self.old.copy()
        for k in keys:
            if k in self.additional and self.offers[k][1] + lag <= 8:
                for i, r in self.additional[k].items():
                    x[i] = r
        return rank(x) - self.base

    def check(self, z, full):
        assert self.base == int(z["base"])
        for k in ACTORS:
            keys = decode(z[k + "_keys"])
            assert len(keys) == int(z[k + "_asks"]) == len({i for i, q in keys})
            assert self.gain(keys) == int(z[k + "_gain"])
            assert (
                self.gain(keys) > 0 and not any(self.gain([x]) for x in keys)
            ) == bool(int(z[k + "_comp"]))
            assert (
                abs(
                    sum(min(8, self.offers[x][1]) for x in keys) - float(z[k + "_paid"])
                )
                < 1e-7
            )
        if not full:
            return
        gains = {k: self.gain([k]) for k in self.additional}
        best1 = max([0, *gains.values()])
        best2 = best1
        comps = set()
        for a, b in combinations(self.additional, 2):
            if a[0] == b[0]:
                continue
            g = self.gain([a, b])
            best2 = max(g, best2)
            if g and not gains[a] and not gains[b]:
                comps.add((a[0], b[0]))
        assert (
            int(z["best1"]) == best1
            and int(z["best2"]) == best2
            and int(z["comps"]) == len(comps)
        )


def check(root):
    old(root)
    t = Test(BASE)
    checks = 0
    for mode, n in groups():
        records = read(root / f"{mode}-{n}.csv")
        assert len(records) == 1000
        for z in records:
            assert (
                0
                <= int(z["strong"])
                <= int(z["comps"])
                <= int(z["n"]) * (int(z["n"]) - 1) // 2
            )
            assert 0 <= int(z["best1"]) <= int(z["best2"]) and int(z["best2"]) + int(
                z["base"]
            ) <= min(
                n * 2 if mode != "split" else 128,
                7 if mode == "fixed" else 112 if mode == "split" else n * 7 // 4,
            )
            assert all(0 <= int(z[k + "_gain"]) <= int(z["best2"]) for k in ACTORS)
            assert int(z["joint_pred"]) >= int(z["greedy_pred"])
        for i in [0, 1, 168, 169, 536, 537, 998, 999]:
            x = records[i]
            y = Independent(t, n, int(x["epoch"]), mode, int(x["menu"]))
            y.check(x, full=(n <= 16 or (i < 2 and n <= 64)))
            checks += 1
    print("Independent assignment checks", checks)


if __name__ == "__main__":
    check(Path(sys.argv[1]))
