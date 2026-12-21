"""Report the factorial contrast within each card, rotation, scenario and allowance."""

import csv
import gzip
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median

from catalog import TR, D, read, write


def avg(seq):
    return round(mean(seq), 6)


def timing(root):
    data = read(root / "samples.csv")
    table = {
        (int(x["gpu"]), int(x["task"]), x["condition"], x["phase"], x["role"]): float(
            x["seconds"]
        )
        for x in data
    }
    out = []
    for i in D["tasks"]:
        for gpu in D["cards"]:
            r = {"gpu": gpu, "task": i}
            for c in D["profiles"]:
                for p in D["phases"]:
                    r[c + "_" + p] = table[gpu, i, c, p, "service"]
            r["middle_pct"] = 100 * (r["dynamic_middle"] / r["fixed_middle"] - 1)
            r["net_delta_s"] = (
                r["dynamic_middle"]
                - (r["dynamic_before"] + r["dynamic_after"]) / 2
                - (r["fixed_middle"] - (r["fixed_before"] + r["fixed_after"]) / 2)
            )
            out.append(r)
    write(root / "latency.csv", out)


def analyze(root):
    timing(root)
    primary = read(root / "runs.csv")
    sweep = read(root / "sensitivity.csv")
    assert (len(primary), len(sweep)) == (3328, 2496)
    arms = list(dict.fromkeys(x["policy"] for x in primary))

    def key(x):
        return (
            x["source"],
            int(x["period"]),
            int(x.get("reserve", 0)),
            x["condition"],
            x["policy"],
            int(x["gpu"]),
            int(x["rotation"]),
        )

    tab = {key(x): x for x in primary + sweep}
    assert len(tab) == 5824
    users = defaultdict(dict)
    totals = {
        s: Counter(
            int(line.split()[1])
            for line in (TR / (s + ".txt")).read_text().splitlines()
        )
        for s in ["pai", "hpc"]
    }
    with gzip.open(root / "users.csv.gz", "rt") as f:
        for x in csv.DictReader(f):
            k = key(x)
            u = int(x["uid"])
            v = int(x["done"])
            assert u not in users[k] and v + int(x["expired"]) == totals[k[0]][u]
            users[k][u] = v
    for k, x in tab.items():
        assert (
            sum(int(x[p + "_miss"]) for p in DPH)
            == sum(int(x["miss" + str(i)]) for i in D["tasks"])
            == int(x["failed"])
        )
        assert sum(int(x["test" + str(i)]) for i in D["tasks"]) == int(x["tests"])
        assert int(x["exposed"]) == sum(int(x[p + "_done"]) for p in DPH) + int(
            x["failed"]
        )
        if not k[2]:
            assert sum(users[k].values()) == int(x["served"]) and len(users[k]) == len(
                totals[k[0]]
            )
    summary = []
    contrast = []
    did = []
    cards = []
    for s, p, d in dict.fromkeys(k[:3] for k in tab):
        meta = {"source": s, "period": p, "reserve": d}
        effects = {}
        for cond in D["profiles"]:
            prefix = (s, p, d, cond)
            keys = {
                arm: [(*prefix, arm, g, r) for g in D["cards"] for r in range(13)]
                for arm in arms
            }
            for arm, ks in keys.items():
                cases = [tab[k] for k in ks]
                rec = {**meta, "condition": cond, "policy": arm}
                for field in list(primary[0])[9:]:
                    rec[field] = avg(float(x[field]) for x in cases)
                summary.append(rec)
                for g in D["cards"]:
                    subset = [x for x in cases if int(x["gpu"]) == g]
                    cards.append(
                        {
                            **meta,
                            "condition": cond,
                            "gpu": g,
                            "policy": arm,
                            **{
                                k: avg(float(x[k]) for x in subset)
                                for k in (
                                    "served",
                                    "paid",
                                    "tests",
                                    "failed",
                                    "reopened",
                                )
                            },
                        }
                    )
            for a, b in [
                ("active", "passive"),
                ("active", "step"),
                ("active", "observe"),
                ("active", "timer"),
                ("active", "demand"),
                ("active", "frozen"),
                ("hybrid", "observe"),
                ("passive", "frozen"),
            ]:
                pairs = list(zip(keys[a], keys[b], strict=True))
                label = a + "-" + b
                out = {**meta, "condition": cond, "contrast": label}
                for field in ["served", "failed", "paid", "p95"]:
                    v = [float(tab[l][field]) - float(tab[r][field]) for l, r in pairs]
                    out[field] = avg(v)
                    if field == "served":
                        effects[cond, label] = v
                        out.update(
                            wins=sum(i > 0 for i in v),
                            losses=sum(i < 0 for i in v),
                            low=int(min(v)),
                            high=int(max(v)),
                            median=median(v),
                        )
                for z in ["better", "worse"]:
                    out[z] = (
                        avg(
                            sum(
                                (
                                    users[l][i] > users[r][i]
                                    if z == "better"
                                    else users[l][i] < users[r][i]
                                )
                                for i in users[l]
                            )
                            for l, r in pairs
                        )
                        if not d
                        else ""
                    )
                contrast.append(out)
        for label in dict.fromkeys(k[1] for k in effects):
            fixed = effects["fixed", label]
            dynamic = effects["dynamic", label]
            interaction = [a - b for a, b in zip(dynamic, fixed, strict=True)]
            did.append(
                {
                    **meta,
                    "contrast": label,
                    "fixed": avg(fixed),
                    "dynamic": avg(dynamic),
                    "interaction": avg(interaction),
                    "median": median(interaction),
                    "wins": sum(i > 0 for i in interaction),
                    "losses": sum(i < 0 for i in interaction),
                    **{
                        f"gpu{g}": avg(interaction[13 * g : 13 * g + 13])
                        for g in D["cards"]
                    },
                }
            )
    for f, rows in [
        ("summary", summary),
        ("effects", contrast),
        ("factorial", did),
        ("cards", cards),
    ]:
        write(root / (f + ".csv"), rows)
    print(len(tab), "worlds,", sum(map(len, users.values())), "tenant records checked.")


DPH = ["pre", "mid", "post"]
if __name__ == "__main__":
    analyze(Path(sys.argv[1]))
