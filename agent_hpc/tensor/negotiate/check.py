"""Independent charge accounting, mask replay and paired checks on all recorded decisions."""

import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np
from catalog import PREV, cases, load
from report import read, write
from scipy.optimize import linear_sum_assignment


@lru_cache(maxsize=50000)
def decode(txt):
    return tuple(tuple(map(int, z.split("@"))) for z in txt.split("|") if z)


def rank(mat):
    i, j = linear_sum_assignment(mat, maximize=True)
    return int(mat[i, j].sum())


def verify(root):
    public = load(PREV / "catalog.json")
    records = read(root / "messages.csv")
    assert len(records) == 60 and all(int(a["unsafe"]) == 0 for a in records)
    messages = {
        (int(a["trial"]), int(a["menu"]), int(a["task"]), int(a["q"])): a
        for a in records
    }
    total = 0
    checks = 0
    examples = {}
    diagnostics = Counter()
    for mode, n in [*cases(), ("fresh", 128), ("omit4", 128)]:
        src = (root if mode in ("fresh", "omit4") else PREV) / f"{mode}-{n}.txt"
        sequences = src.read_text().splitlines()
        assert len(sequences) == 500
        prev = None
        for row in read(root / "runs" / f"{mode}-{n}.csv"):
            e, m, t = map(int, (row["epoch"], row["menu"], row["trial"]))
            if prev != (e, m):
                prev = e, m
                v = np.fromstring(sequences[e], dtype=int, sep=" ")
                epoch, agents, nr, ns = v[:4]
                assert epoch == e and agents == n
                profiles, owners, slots, win = np.split(v[4:], (n, n + nr, n + nr + ns))
                public_masks = np.array(
                    [a["base"] for a in public if a["menu"] == m][::3]
                )
                windows = (np.arange(ns) >= win[::2, None]) & (
                    np.arange(ns) <= win[1::2, None]
                )
                bits = (1 << slots) * windows
                base = (bits & public_masks[profiles[owners], None]) != 0
                initial = rank(base)
                outcomes = {(): 0}
            assert initial == int(row["base"])
            phase = row["phase"]
            first = decode(row["initial"])
            probes = () if phase == "direct" else first
            finals = decode(row["final"])
            assert len(probes) == int(row["checks"]) and len(finals) == int(row["asks"])
            assert (
                len({p[0] for p in finals}) == len(finals) <= 2
                and len({p[0] for p in first}) == len(first) <= 2
            )
            if phase == "direct":
                assert first == finals
            limit = float(row["horizon"]) - float(row["rtt"])
            head = {}
            info = {}
            for k in set(first + finals):
                info[k] = messages[t, m, profiles[k[0]], k[1]]
            for k in probes:
                x = info[k]
                head[k] = float(x["cpu"]) + (
                    float(x["first"]) if phase == "slice" else 0
                )
            paid = sum(min(limit, v) for v in head.values())
            assert abs(float(row["head_s"]) - paid) < 1e-7
            if head:
                limit = max(0.0, limit - float(row["rtt"]) - max(head.values()))
            assert len(set(probes) & set(finals)) == int(row["continued"])
            late = 0
            ok = []
            for k in finals:
                x = info[k]
                remaining = sum(
                    float(x[j]) for j in ["cpu", "first", "tail"]
                ) - head.get(k, 0)
                paid += min(limit, remaining)
                if remaining > limit:
                    late += 1
                elif int(x["extra"]):
                    ok.append((k[0], int(x["extra"])))
            assert late == int(row["late"]) and abs(paid - float(row["paid_s"])) < 1e-7
            key = tuple(sorted(ok))
            if key not in outcomes:
                mat = base.copy()
                for u, a in key:
                    ids = owners == u
                    mat[ids] |= (bits[ids] & a) != 0
                outcomes[key] = rank(mat) - initial
                checks += 1
            assert outcomes[key] == int(row["gain"])
            total += 1
            if (
                mode == "local"
                and n == 128
                and m == 5
                and row["solver"] == "joint"
                and row["horizon"] == "8"
                and row["rtt"] == "0"
            ):
                if phase == "direct":
                    ref = row
                if phase == "cpu":
                    difference = int(row["gain"]) - int(ref["gain"])
                    mark = any(profiles[u] == 4 and q == 0 for u, q in first)
                    diagnostics["present" if mark else "other", t] += difference
                    if abs(difference) > 0:
                        label = "positive" if difference > 0 else "negative"
                        if label not in examples or abs(difference) > abs(
                            examples[label]["delta"]
                        ):
                            examples[label] = {
                                "kind": label,
                                "delta": difference,
                                "epoch": e,
                                "trial": t,
                                "base": initial,
                                "initial": row["initial"],
                                "final": row["final"],
                                "first_tasks": "|".join(
                                    str(profiles[u]) for u, q in first
                                ),
                                "final_tasks": "|".join(
                                    str(profiles[u]) for u, q in finals
                                ),
                                "direct_gain": ref["gain"],
                                "cpu_gain": row["gain"],
                                "direct_paid": ref["paid_s"],
                                "cpu_paid": row["paid_s"],
                            }
    assert total == 324000
    write(root / "examples.csv", list(examples.values()))
    write(
        root / "attribution.csv",
        [
            {"group": g, "trial": t, "delta": v}
            for (g, t), v in sorted(diagnostics.items())
        ],
    )
    print(
        "Checked",
        total,
        "charges and deliveries; distinct extra assignment solves",
        checks,
        flush=True,
    )


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
