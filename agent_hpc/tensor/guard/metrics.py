"""Compare paired physical actions. Counterfactual choices are frozen from isolated timings."""

import csv
import json
import sys
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path
from statistics import mean, median

from setup_lab import C, put

from kernel import read


def save(path, rows):
    with path.open("w") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def score(row, da, db, base):
    a, b = row["a_end"], row["b_end"]
    good = row["ok"]
    sa, sb = good and a <= da, good and b <= db
    a0 = base["ok"] and base["a_end"] <= da
    b0 = base["ok"] and base["b_end"] <= db
    return {
        "valid": int(good),
        "A": int(sa),
        "B": int(sb),
        "both": int(sa and sb),
        "new_miss": int(a0 and not sa),
        "recovered": int(not a0 and sa),
        "picked_up": int(sb and not b0),
        "lost": int(b0 and not sb),
        "a_s": a,
        "b_s": b,
        "last": max(a, b),
        "total": a + b,
        "delay_a": a - base["a_end"],
        "saved_b": base["b_end"] - b,
        "relative_delay": a / base["a_end"] - 1,
    }


def agg(rows):
    return {
        **{
            k: sum(r[k] for r in rows)
            for k in [
                "valid",
                "A",
                "B",
                "both",
                "new_miss",
                "recovered",
                "picked_up",
                "lost",
            ]
        },
        **{
            "mean_" + k: mean(r[k] for r in rows)
            for k in ["a_s", "b_s", "last", "total", "delay_a", "saved_b"]
        },
        "A_slower25": sum(r["relative_delay"] > 0.25 for r in rows),
        "max_A_delay": max(r["relative_delay"] for r in rows),
        "median_A_delay": median(r["relative_delay"] for r in rows),
        "n": len(rows),
    }


def simulate(root):
    arms = json.loads((root / "frozen.json").read_text())
    samples = read(root / "trials.jsonl")
    idx = {(x["index"], x["seed"], x["mode"]): x for x in samples}
    assert len(idx) == len(samples) == 108
    allrows = []
    # Equal-weight cohort median, fixed before any mixed action labels are used.
    t_a = median(x["ap"]["seconds"] for x in arms)
    t_b = median(x["direct"]["seconds"] for x in arms)
    for i, seed in product(range(len(arms)), C["seeds"]):
        r = arms[i]
        ta = r["ap"]["seconds"]
        base = idx[i, seed, "serial"]
        for slack, d in product(C["slack"], C["deadline_fraction"]):
            da = C["batch"] * ta * (1 + slack)
            db = C["batch"] * ta * d
            choices = {k: k for k in C["modes"]}
            # A discloses the delay it can absorb. B discloses its fastest exclusive time.
            # Common knowledge: first A duration forecast and B deadline.
            for a, b in product([0, 1], repeat=2):
                duration = r["direct"]["seconds"] if b else t_b
                room = slack * C["batch"] * (ta if a else t_a)
                choices[f"g{a}{b}"] = (
                    "gap" if duration <= min(room, db - ta) else "serial"
                )
            for k in (1.15, 1.3, 1.5):
                choices["reserve_" + str(k)] = (
                    "gap"
                    if k * r["direct"]["seconds"]
                    <= min(slack * C["batch"] * ta, db - ta)
                    else "serial"
                )
            measured = {m: score(idx[i, seed, m], da, db, base) for m in C["modes"]}
            for label, modes in [
                ("oracle2", ["serial", "gap"]),
                ("oracle3", C["modes"]),
            ]:
                choices[label] = max(
                    modes,
                    key=lambda m: (
                        measured[m]["both"],
                        measured[m]["A"],
                        measured[m]["B"],
                        -measured[m]["total"],
                    ),
                )
            for label, m in choices.items():
                allrows.append(
                    dict(
                        index=i,
                        seed=seed,
                        slack=slack,
                        deadline=d,
                        da=da,
                        db=db,
                        controller=label,
                        action=m,
                        **measured[m],
                    )
                )
    save(root / "blocks.csv", allrows)
    groups = defaultdict(list)
    for x in allrows:
        groups[x["slack"], x["deadline"], x["controller"]].append(x)
    grid = []
    for (slack, d, label), rows in groups.items():
        assert len(rows) == 36
        grid.append(
            dict(
                slack=slack,
                deadline=d,
                controller=label,
                insertions=sum(r["action"] == "gap" for r in rows),
                **agg(rows),
            )
        )
    save(root / "grid.csv", grid)
    primary = [r for r in grid if [r["slack"], r["deadline"]] == C["primary"]]
    save(root / "primary.csv", primary)
    print(
        "primary",
        [(r["controller"], r["A"], r["B"], r["both"], r["new_miss"]) for r in primary],
    )
    cross = []
    for s, d in product(C["slack"], C["deadline_fraction"]):
        sub = {
            r["controller"]: r for r in grid if (r["slack"], r["deadline"]) == (s, d)
        }
        x = {"slack": s, "deadline": d}
        for k in ["both", "new_miss"]:
            x["interaction_" + k] = (sub["g11"][k] - sub["g10"][k]) - (
                sub["g01"][k] - sub["g00"][k]
            )
            x["B_information_" + k] = sub["g11"][k] - sub["g10"][k]
            x["A_information_" + k] = sub["g11"][k] - sub["g01"][k]
        x["only_share"] = sub["oracle3"]["both"] - sub["oracle2"]["both"]
        cross.append(x)
    save(root / "information.csv", cross)
    cases = []
    for i, arm in enumerate(arms):
        for mode in C["modes"] + ["g11"]:
            r = [x for x in groups[*C["primary"], mode] if x["index"] == i]
            cases.append(
                dict(index=i, a=arm["a"], b=arm["b"], controller=mode, **agg(r))
            )
    save(root / "cases.csv", cases)
    # Differences due to cluster mix are reported separately for every seed.
    sub = [x for x in allrows if [x["slack"], x["deadline"]] == C["primary"]]
    per_seed = []
    for seed in C["seeds"]:
        for label in choices:
            subset = [z for z in sub if z["controller"] == label and z["seed"] == seed]
            per_seed.append(dict(seed=seed, controller=label, **agg(subset)))
    save(root / "seeds.csv", per_seed)


def report(root, mid=False):
    out = root / ("middle" if mid else "online")
    config = json.loads((out / "config.json").read_text())
    profiles = json.loads((root / "frozen.json").read_text())
    raw = read(out / "runs.jsonl")
    serial = {(x["index"], x["n"]): x for x in raw if x["actor"] == "serial"}
    data = []
    for x in raw:
        i = x["index"]
        n = x["n"]
        reference = profiles[i]["ap"]["seconds"] * n
        cost = x["info"]["ready"] if x["info"] else 0
        s = score(
            x,
            reference * (1 + config["A_slack"]),
            reference * config["B_fraction"],
            serial[i, n],
        )
        data.append(
            dict(
                index=i,
                n=n,
                actor=x["actor"],
                why=x["why"],
                insert=int(x["why"] == "insert"),
                ready_s=cost,
                **s,
            )
        )
    save(out / "outcomes.csv", data)
    totals = []
    for n in config["repeats"]:
        for actor in config["actors"]:
            rows = [x for x in data if x["n"] == n and x["actor"] == actor]
            totals.append(
                dict(
                    batch=n,
                    actor=actor,
                    insert=sum(r["insert"] for r in rows),
                    **agg(rows),
                )
            )
    save(out / "summary.csv", totals)
    windows = []
    for x in raw:
        if not x["info"]:
            continue
        info = x["info"]
        b = info["calls"][0]
        marks = x["marks"]
        first = marks[0]["t"]
        feasible = [z["t"] for z in marks if z["feasible"]]
        chosen = (b["answer"] or {}).get("path", "error")
        early = bool(
            feasible
            and feasible[-1] >= b["received"]
            and chosen in ("size", "work")
            and info["b_valid"]
        )
        windows.append(
            {
                "index": x["index"],
                "n": x["n"],
                "actor": x["actor"],
                "first_s": first,
                "b_path": chosen,
                "b_valid": int(info["b_valid"]),
                "b_done_s": b["received"],
                "b_duration_s": b["elapsed_s"],
                "hpc": (info["calls"][1]["answer"] or {}).get("action", "error")
                if len(info["calls"]) == 2
                else "",
                "hpc_valid": int(info["h_valid"]) if "h_valid" in info else "",
                "permit": int(info["authorize"]),
                "ready_s": info["ready"],
                "latency_s": info["ready"] - first,
                "feasible_count": len(feasible),
                "latest_observed_s": feasible[-1] if feasible else "",
                "after_B_possible": int(early),
                "insert": int(x["why"] == "insert"),
                "why": x["why"],
                "last_check_s": marks[-1]["t"],
                "b_start_s": x["B"]["start"],
                "b_end_s": x["b_end"],
                "a_end_s": x["a_end"],
            }
        )
    save(out / "windows.csv", windows)
    stats = {}
    for n in config["repeats"]:
        rows = [r for r in raw if r["actor"] == "model" and r["n"] == n]
        results = [r["info"] for r in rows]
        stats[n] = {
            "reasons": Counter(r["why"] for r in rows),
            "B_ok": sum(r["b_valid"] for r in results),
            "HPC_ok": sum(r["h_valid"] for r in results),
            "median_ready_s": median(r["ready"] for r in results),
            "B_answers": Counter(
                (r["calls"][0]["answer"] or {}).get("path", "error") for r in results
            ),
            "HPC_answers": Counter(
                (r["calls"][1]["answer"] or {}).get("action", "error") for r in results
            ),
        }
    put(out / "audit.json", stats)
    print(stats)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    simulate(root)
    if "--first" not in sys.argv:
        report(root)
        if "--initial" not in sys.argv:
            report(root, True)
