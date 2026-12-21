"""Exact toy example for the v0.2 note. No sampled data or model calls."""
from fractions import Fraction as F
from itertools import product
from collections import defaultdict
import csv
import sys

DEVICES = ("cpu", "gpu")
DURATION_B = 2


def fits(a, b):
    # Both 12-slot calls must be replaced to fit C in the first window.
    # Later, each resource pool can admit one follow-up.
    return (12 if a is None else 8) + (12 if b is None else 8) + 16 <= 32 and a != b


def solve(worlds, deadline, mode):
    """Pick B's target by information available before B must start.

    A pilot result is (finish time, required follow-up pool). A can miss
    the deadline. All choices use the same two pilot budget except menu3.
    Enumerate the best B action in each observable information set.
    """
    assert sum(worlds.values()) == 1
    latest = deadline - DURATION_B
    groups = defaultdict(list)
    for (time, pool), weight in worlds.items():
        observed = (time, pool) if time <= latest else None
        if mode in ("parallel", "menu3"):
            observed = None
        groups[observed].append((time, pool, weight))
    candidates = [DEVICES] if mode == "menu3" else [(k,) for k in DEVICES]
    total = F(0)
    for info, states in groups.items():
        if mode == "wait_only" and info is None:
            continue
        gains = []
        for choices in candidates:
            gains.append(sum((weight for time, pool, weight in states
                              if time <= deadline and latest >= 0
                              and any(fits(pool, b) for b in choices)), F(0)))
        total += max(gains)
    return total


def rows():
    assert not any(fits(None, b) or fits(b, None) for b in DEVICES)
    scenarios = {
        "uniform": {(t, k): F(1, 8) for t, k in product(range(1, 5), DEVICES)},
        "predictable": {(t, "cpu"): F(1, 4) for t in range(1, 5)},
        "correlated": {(1, "cpu"): F(1, 2), (4, "gpu"): F(1, 2)},
    }
    for name, worlds in scenarios.items():
        for d in range(1, 7):
            p, w, adaptive, menu = (solve(worlds, d, mode) for mode in
                                    ("parallel", "wait_only", "adaptive", "menu3"))
            assert 0 <= max(p, w) <= adaptive <= menu <= 1
            if name == "uniform":
                ready = min(4, max(0, d - DURATION_B))
                assert adaptive == (p + F(ready, 8))
            if name == "predictable":
                assert p == adaptive
            if name == "correlated" and d == 4:
                assert (p, w, adaptive) == (F(1, 2), F(1, 2), F(1))
            yield (name, d, float(p), float(w), float(adaptive), float(menu))


if __name__ == "__main__":
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["scenario", "deadline", "parallel", "wait_only", "adaptive", "menu3"])
    writer.writerows(rows())
