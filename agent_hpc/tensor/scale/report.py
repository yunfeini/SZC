"""Keep per-queue comparators; reported fractions use queues or distinct tenant pairs."""

import csv
import math
import statistics as st
import sys
from pathlib import Path

from inputs import D

ACTORS = ["first", "local", "separate", "greedy", "gate", "joint"]


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def write(p, rows):
    with p.open("w") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def groups():
    for mode in D["modes"]:
        for n in D["agents" if mode != "split" else "split_agents"]:
            yield mode, n


def summarize(rows):
    n = int(rows[0]["n"])
    num = len(rows)

    def sm(k):
        return sum(int(r[k]) for r in rows)

    def ct(cond):
        return sum(int(cond(x)) for x in rows)

    paircap = math.comb(n, 2)
    common = {
        "queues": num,
        "tenant_pairs": paircap,
        "raw_quota_pairs": 9 * paircap,
        "base": sm("base"),
        "any_pair": ct(lambda x: int(x["comps"]) > 0),
        "robust_pair": ct(lambda x: int(x["strong"]) > 0),
        "strict": ct(lambda x: int(x["best1"]) == 0 < int(x["best2"])),
        "single": ct(lambda x: int(x["best1"]) > 0),
        "second_helps": ct(lambda x: int(x["best2"]) > int(x["best1"])),
        "complement_pairs": sm("comps"),
        "density": sm("comps") / (paircap * num),
        "avg_candidates": sm("pairs") / num,
        "avg_examined": sm("examined") / num,
        "best1": sm("best1"),
        "best2": sm("best2"),
    }
    for k in ACTORS:
        for v in ("gain", "comp", "asks"):
            common[k + "_" + v] = sm(k + "_" + v)
        common[k + "_paid"] = round(sum(float(x[k + "_paid"]) for x in rows), 5)
        common[k + "_wins"] = ct(
            lambda x, k=k: int(x["joint_gain"]) > int(x[k + "_gain"])
        )
        common[k + "_losses"] = ct(
            lambda x, k=k: int(x["joint_gain"]) < int(x[k + "_gain"])
        )
    for k in ["joint", "greedy", "gate", "local"]:
        vals = sorted(
            float(
                x[
                    ("joint" if x["greedy_asks"] == "0" else "greedy") + "_us"
                    if k == "gate"
                    else k + "_us"
                ]
            )
            / 1000
            for x in rows
        )
        common[k + "_median_ms"] = round(st.median(vals), 6)
        common[k + "_p95_ms"] = round(vals[math.ceil(0.95 * num) - 1], 6)
    for k in ("joint", "greedy", "gate"):
        common[k + "_strict_hit"] = ct(
            lambda x, k=k: int(x["best1"]) == 0 < int(x[k + "_gain"])
        )
    if "decision_us" in rows[0]:
        for label, key in [
            ("bounded", "decision_us"),
            ("fast_greedy", "fast_greedy_us"),
        ]:
            vals = sorted(float(x[key]) / 1000 for x in rows)
            common[label + "_median_ms"] = round(st.median(vals), 6)
            common[label + "_p95_ms"] = round(vals[math.ceil(0.95 * num) - 1], 6)
            common[label + "_max_ms"] = max(vals)
        common["avg_bounded_tests"] = sm("tests") / num
        common["avg_greedy_tests"] = sm("fast_greedy_tests") / num
        common["predicted_wins"] = ct(
            lambda x: int(x["joint_pred"]) > int(x["greedy_pred"])
        )
        common["predicted_strict"] = ct(
            lambda x: int(x["joint_pred"]) > 0 == int(x["greedy_pred"])
        )
        common["strict_in_forecast"] = ct(
            lambda x: (
                int(x["best1"]) == 0 < int(x["best2"])
                and int(x["joint_pred"]) > 0 == int(x["greedy_pred"])
            )
        )
        common["saturated"] = ct(
            lambda x: (
                int(x["base"])
                == (
                    112
                    if x["mode"] == "split"
                    else 7
                    if x["mode"] == "fixed"
                    else n * 7 // 4
                )
            )
        )
    return common


def run(root):
    outputs = []
    splits = []
    detail = []
    for mode, n in groups():
        data = read(root / f"{mode}-{n}.csv")
        for x, b in zip(data, read(root / "bounds" / f"{mode}-{n}.csv"), strict=True):
            assert all(x[k] == b[k] for k in ["epoch", "n", "menu"])
            assert x["joint_keys"] == b["keys"] and x["joint_pred"] == b["pred"], (
                mode,
                n,
                x["epoch"],
                b,
            )
            assert (
                x["greedy_keys"] == b["fast_greedy_keys"]
                and x["greedy_pred"] == b["fast_greedy_pred"]
            ), (mode, n, x["epoch"], b)
            assert int(b["tests"]) <= int(x["examined"])
            x.update(b, mode=mode)
        assert len(data) == len(D["seeds"]) * D["per_seed"] * 2
        for m in D["menus"]:
            records = [x for x in data if int(x["menu"]) == m]
            assert [int(x["epoch"]) for x in records] == list(range(500))
            meta = {"mode": mode, "n": n, "menu": m}
            agg = summarize(records)
            outputs.append(dict(**meta, **agg))
            for s, seed in enumerate(D["seeds"]):
                sample = records[s * 100 : (s + 1) * 100]
                splits.append(dict(**meta, seed=seed, **summarize(sample)))
            for k in ACTORS:
                detail.append(
                    dict(
                        **meta,
                        policy=k,
                        requests=agg[k + "_asks"],
                        cost_s=agg[k + "_paid"],
                        added=agg[k + "_gain"],
                        delivered=agg["base"] + agg[k + "_gain"],
                        optimal_added=agg["best2"],
                        chosen_complement=agg[k + "_comp"],
                        joint_wins=agg[k + "_wins"],
                        joint_losses=agg[k + "_losses"],
                    )
                )
    write(root / "summary.csv", outputs)
    write(root / "seeds.csv", splits)
    write(root / "policies.csv", detail)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
