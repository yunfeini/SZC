"""Paired comparisons: same exposure and uniform thinning to a common active-time budget."""

import sys
from collections import defaultdict
from pathlib import Path

from catalog import PREV, cases
from report import read, write

BY = ("menu", "horizon", "rtt", "trial")


def data(root, mode, n):
    buckets = defaultdict(lambda: defaultdict(list))
    for x in read(root / "runs" / f"{mode}-{n}.csv"):
        buckets[tuple(x[k] for k in BY)][x["solver"], x["phase"]].append(x)
    return buckets


def summary(root):
    detail = []
    overall = []
    seeds = []
    for mode, n in cases():
        buckets = data(root, mode, n)
        prior = read(PREV / f"{mode}-{n}.csv")
        assert len(buckets) == (18 if mode == "local" and n == 128 else 6)
        for key, arms in buckets.items():
            assert len(arms) == 10
            profile = dict(mode=mode, n=n, **dict(zip(BY, key, strict=True)))

            def total(items, k):
                return sum(int(x[k]) for x in items)

            def cost(rows):
                return sum(float(x["paid_s"]) for x in rows)

            def gain(rows):
                return total(rows, "gain")

            def compare(rows, base):
                differences = [
                    int(x["gain"]) - int(y["gain"])
                    for x, y in zip(rows, base, strict=True)
                ]
                c1, c0 = cost(rows), cost(base)
                limit = min(c1, c0)
                net = (
                    gain(rows) * limit / c1 - gain(base) * limit / c0 if limit else 0.0
                )
                return {
                    "wins": sum(d > 0 for d in differences),
                    "losses": sum(d < 0 for d in differences),
                    "delta": sum(differences),
                    "budget_delta": round(net, 4),
                }

            for (solver, phase), rows in arms.items():
                assert len(rows) == 500
                ref = arms[solver, "direct"]
                for i, x in enumerate(rows):
                    assert int(x["epoch"]) == i and x["initial"] == ref[i]["initial"]
                    assert all(x[k] == ref[i][k] for k in ["base", "best1", "best2"])
                    assert (
                        0
                        <= float(x["head_s"])
                        <= float(x["paid_s"]) + 1e-8
                        <= float(x["horizon"]) * 2 + 1e-7
                    )
                    assert (
                        0 <= int(x["gain"]) <= int(x["best2"])
                        and int(x["asks"]) <= 2
                        and int(x["checks"]) <= 2
                    )
                    if x["horizon"] == "8" and x["rtt"] == "0":
                        old = prior[2 * i + int(x["menu"] == "5")]
                        assert (
                            x["initial"] == old[solver + "_keys"]
                            and x["base"] == old["base"]
                        )
                strict = [x for x in rows if int(x["best1"]) == 0 < int(x["best2"])]
                result = dict(
                    **profile,
                    solver=solver,
                    phase=phase,
                    base=total(rows, "base"),
                    upper=total(rows, "best2"),
                    strict=len(strict),
                    hit=sum(int(x["gain"]) > 0 for x in strict),
                    gain=gain(rows),
                    cost=round(cost(rows), 5),
                    per100=round(gain(rows) * 100 / cost(rows), 5) if cost(rows) else 0,
                    preflight=round(sum(float(x["head_s"]) for x in rows), 5),
                    changed=sum(x["initial"] != x["final"] for x in rows),
                    **{
                        k: total(rows, k)
                        for k in [
                            "checks",
                            "asks",
                            "refused",
                            "continued",
                            "discard",
                            "late",
                        ]
                    },
                    **compare(rows, ref),
                )
                for tag, baseline in [
                    ("greedy", arms["greedy", "direct"]),
                    ("joint", arms["joint", "direct"]),
                    ("reserve", arms[solver, "reserve"]),
                    ("same_greedy", arms["greedy", phase]),
                ]:
                    for field, v in compare(rows, baseline).items():
                        result[tag + "_" + field] = v
                detail.append(result)
                if n == 128 and mode == "local" and key[1:3] == ("8", "0"):
                    for i in range(5):
                        block = slice(i * 100, (i + 1) * 100)
                        seeds.append(
                            dict(
                                **profile,
                                solver=solver,
                                phase=phase,
                                seed=79301 + i,
                                gain=gain(rows[block]),
                                cost=round(cost(rows[block]), 4),
                                **compare(rows[block], ref[block]),
                            )
                        )
    index = defaultdict(list)
    for row in detail:
        key = tuple(
            row[k] for k in ["mode", "n", "menu", "horizon", "rtt", "solver", "phase"]
        )
        index[key].append(row)
    for rows in index.values():
        assert [r["trial"] for r in rows] == ["0", "1", "2"]
        a = rows[0]
        overall.append(
            {
                k: (
                    v
                    if k in ["mode", "n", "menu", "horizon", "rtt", "solver", "phase"]
                    else round(sum(r[k] for r in rows) / 3, 4)
                )
                for k, v in a.items()
                if k != "trial"
            }
        )
    write(root / "summary.csv", overall)
    write(root / "rounds.csv", detail)
    write(root / "seeds.csv", seeds)


if __name__ == "__main__":
    summary(Path(sys.argv[1]))
