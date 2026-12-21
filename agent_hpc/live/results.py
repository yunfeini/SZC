"""Pair every live action with the actual service measurement. Retain all deadlines."""

import csv
import json
import sys
from collections import Counter, defaultdict
from itertools import pairwise, product
from pathlib import Path
from statistics import mean, median

from replay import run_simgrid

from execute import read
from tools_v2 import schedules


def save(path, rows):
    with path.open("w") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def index(data, fields):
    items = {tuple(r[k] for k in fields): r for r in data}
    assert len(data) == len(items)
    return items


def validate(path, cfg, prior, actions, a_rows, solves):
    calls = read(path / "calls.jsonl")
    assert [c["seq"] for c in calls] == list(range(1, len(calls) + 1))
    assert all(x["received"] <= y["sent"] for x, y in pairwise(calls))
    served = set()

    def lookup(k, role, ref):
        rec = calls[k - 1]
        assert k not in served and rec["role"] == role and rec["ref"] == ref
        served.add(k)
        assert rec["elapsed_s"] > 0 and rec["request"]["model"] == cfg["model"]
        if rec["answer"] is not None:
            assert json.loads(rec["raw"]) == rec["answer"] and rec["done"] == "stop"
        return rec

    def ok(test):
        return (
            test["info"] == 0
            and test["residual"] is not None
            and 0 <= test["residual"] <= 1e-7
        )

    assert len(a_rows) == 12 and len(actions) == 120
    assert {(r["case"], r["prec"]) for r in a_rows} == set(
        product(cfg["cases"], cfg["preconditioners"])
    )
    for r in a_rows:
        c = lookup(r["seq"], "A", r["id"])
        assert r["test"]["residual"] == c["context"]["relative_residual"]
        assert r["action"] == (c["answer"] or {}).get("action", "error")
        assert r["test"]["ok"] == ok(r["test"])
        assert r["released"] == (r["valid"] and ok(r["extension"] or r["test"]))
    for x in actions:
        a = a_rows[x["session"]]
        assert x["a"] == a["case"] and x["b"] != a["case"]
        ref = x["pair"] + "/" + x["arm"]
        c = lookup(x["hpc_seq"], "HPC", ref)
        forecast = 0 if x["arm"] == "live" and a["released"] else prior[x["a"]]["cpu"]
        assert (
            forecast == x["forecast"]
            and round(forecast, 7) == c["context"]["cpu_work_before_B_s"]
        )
        assert x["decision"] == (c["answer"] or {}).get("decision", "error")
        assert x["requested"] == (x["decision"] == "ask")
        if cfg.get("tools"):
            assert (
                c["context"]["estimated_pair_finish_us"]
                == schedules(forecast, prior[x["b"]])["estimated_pair_finish_us"]
            )
        if x["requested"]:
            cb = lookup(x["b_seq"], "B", ref)
            if cfg.get("pilot_mode"):
                from pilot import PLANS

                assert len(x["gpu_pilots"]) == 4
                if x["offered"]:
                    assert PLANS[cb["answer"]["recipe"]] == x["plan"]
                    assert all(
                        k["pass"] for k in x["gpu_pilots"] if k["recipe"] == x["recipe"]
                    )
            elif x["offered"]:
                assert x["plan"] == cb["answer"]
        if x["offered"]:
            y = solves[path.name, x["b"], x["b_seq"], "gpu"]
            assert y["plan"] == x["plan"]
    assert len(served) == len(calls)
    for row in solves.values():
        assert row["pass"] == bool(
            ok(row)
            or (
                row["info"] is None
                and row["residual"] is not None
                and 0 <= row["residual"] <= 1e-7
                and not row["failure"]
            )
        )
    return calls


def process(folder, src, exe):
    sub = folder / src
    cfg = json.loads((sub / "config.json").read_text())
    prior = json.loads((sub / "prior.json").read_text())
    a_rows = read(sub / "a.jsonl")
    raw = read(sub / "actions.jsonl")
    actions = index(raw, ("session", "b", "arm"))
    actual = read((sub if src == "refined" else folder) / "actual.jsonl")
    solves = index(actual, ("src", "case", "seq", "lane"))
    calls = validate(sub, cfg, prior, raw, a_rows, solves)

    def helpful(a, b, remaining):
        return max(remaining, prior[b]["gpu"]) < remaining + prior[b]["cpu"]

    pairs = []
    sims = []
    for a in a_rows:
        ai = a["id"]
        case = a["case"]
        prior_a = prior[case]["cpu"]
        # A grouped, leave-one-matrix-out completion prior. No response from this matrix.
        train = [
            r["released"]
            for r in a_rows
            if r["case"] != case and r["prec"] == a["prec"]
        ]
        for b in cfg["cases"]:
            if b == case:
                continue
            u, v = actions[ai, b, "live"], actions[ai, b, "masked"]
            target = helpful(case, b, 0 if a["released"] else prior_a)
            mask_target = helpful(case, b, prior_a)
            if not a["released"]:
                assert u["forecast"] == v["forecast"]
            pair = {
                "session": ai,
                "a": case,
                "prec": a["prec"],
                "b": b,
                "release": int(a["released"]),
                "live": u["decision"],
                "masked": v["decision"],
                "live_target": int(target),
                "mask_target": int(mask_target),
                "flipped": int(u["decision"] != v["decision"]),
                "saved": int(v["requested"]) - int(u["requested"]),
                "both_correct": int(
                    u["requested"] == target and v["requested"] == mask_target
                ),
                "live_s": u["decision_s"],
                "masked_s": v["decision_s"],
                "a_s": a["elapsed_s"],
            }
            pairs.append(pair)

            def default(c, lane, a=a):
                return solves[
                    "default", c, cfg["preconditioners"].index(a["prec"]), lane
                ]

            for opening, arm in product(cfg["opening_s"], cfg["comparators"]):
                # The opening is the dispatch cutoff, not a fabricated production deadline.
                # An A result is never used at dispatch if the original has already started.
                early = arm in ("direct", "all_known")
                done = (
                    not early
                    and a["released"]
                    and a["elapsed_s"] + cfg["confirmation_s"] <= opening
                )
                expected_a = 0 if done else prior_a
                offered = False
                asked = 0
                charged = 0.0 if early else a["model_s"]
                late = 0
                b_gpu = default(b, "gpu")
                if arm in ("live", "masked", "guarded"):
                    x = v if arm == "masked" else u
                    if a["elapsed_s"] < opening:
                        hcost = calls[x["hpc_seq"] - 1]["elapsed_s"]
                        gate = arm == "guarded" and (
                            not target or opening - a["elapsed_s"] < 1.1
                        )
                        if not gate:
                            charged += hcost
                            if x["requested"] and a["elapsed_s"] + hcost < opening:
                                asked = 1
                                charged += x["model_s"] - hcost
                                late = int(
                                    a["elapsed_s"]
                                    + x["decision_s"]
                                    + cfg["confirmation_s"]
                                    > opening
                                )
                                if x["offered"] and not late:
                                    offered = True
                                    b_gpu = solves[src, b, x["b_seq"], "gpu"]
                elif arm == "callback":
                    offered = helpful(case, b, expected_a) and a["elapsed_s"] <= opening
                elif arm == "loo":
                    offered = helpful(case, b, prior_a * (1 - mean(train)))
                elif arm in ("all_known", "gpu_ahead"):
                    offered = True
                else:
                    assert arm in ("direct", "cpu_only")
                # Authoritative final admission uses the same known facts in every arm.
                gpu = offered and helpful(case, b, expected_a)
                first = default(case, "cpu")
                second = b_gpu if gpu else default(b, "cpu")
                desc = (
                    None
                    if done
                    else (opening, 0, first["seconds"], int(gpu), second["seconds"], 0)
                )
                row = {
                    "session": ai,
                    "a": case,
                    "prec": a["prec"],
                    "b": b,
                    "opening": opening,
                    "arm": arm,
                    "already_done": int(done),
                    "asked_b": asked,
                    "late_b": late,
                    "used_gpu": int(gpu),
                    "model_s": charged,
                    "solve_gpu_s": second["seconds"] * int(gpu),
                    "pilot_gpu_s": sum(p["seconds"] for p in x.get("gpu_pilots", []))
                    if asked
                    else 0,
                    "a_pass": int(done or first["pass"]),
                    "b_pass": int(second["pass"]),
                }
                sims.append((desc, row, second["seconds"]))
    grid = run_simgrid(exe, [d for d, _, _ in sims if d])
    results = []
    for desc, row, seconds in sims:
        o = row["opening"]
        if desc:
            _, fa, _, fb = grid[desc]
        else:
            fa = o
            fb = o + seconds
        for window in cfg["service_s"]:
            hit_a = int(row["a_pass"] and fa <= o + window + 1e-9)
            hit_b = int(row["b_pass"] and fb <= o + window + 1e-9)
            results.append(
                {
                    **row,
                    "window": window,
                    "a_finish": fa - o,
                    "b_finish": fb - o,
                    "makespan_s": max(fa, fb) - o,
                    "delivered": hit_a + hit_b,
                }
            )
    save(sub / "pairs.csv", pairs)
    save(sub / "replay.csv", results)
    stats = []
    groups = defaultdict(list)
    for row in results:
        groups[row["arm"], row["opening"], row["window"]].append(row)
    for (arm, o, w), items in sorted(groups.items()):
        assert len(items) == 60
        stats.append(
            {
                "arm": arm,
                "opening": o,
                "window": w,
                "pairs": len(items),
                **{
                    k: sum(x[k] for x in items)
                    for k in ("asked_b", "late_b", "used_gpu", "delivered")
                },
                **{
                    "mean_" + k: mean(x[k] for x in items)
                    for k in ("model_s", "pilot_gpu_s", "solve_gpu_s", "makespan_s")
                },
            }
        )
    save(sub / "strata.csv", stats)
    diff = Counter()
    for k in ("live", "masked"):
        for x in pairs:
            diff[k + "_ask"] += int(x[k] == "ask")
            correct = int(
                (x[k] == "ask") == x["live_target" if k == "live" else "mask_target"]
            )
            diff[k + "_correct"] += correct
    for m in ("live", "masked"):
        sel = [r for r in raw if r["arm"] == m]
        diff[m + "_model_s"] = sum(r["model_s"] for r in sel)
    diff.update(
        {
            "flips": sum(r["flipped"] for r in pairs),
            "flips_with_correct_tools": sum(
                r["flipped"] * r["both_correct"] for r in pairs
            ),
            "net_asks_avoided": sum(r["saved"] for r in pairs),
            "rule_savings": sum(r["mask_target"] - r["live_target"] for r in pairs),
        }
    )
    for key in (
        "live",
        "masked",
        "callback",
        "cpu_only",
        "all_known",
        "direct",
        "guarded",
        "gpu_ahead",
        "loo",
    ):
        diff[key + "_delivered"] = sum(
            x["delivered"] for x in results if x["arm"] == key
        )
    valid = [x for x in actual if x["src"] == src]
    summary = {
        "calls": Counter(x["role"] for x in calls),
        "http_ok": sum("error" not in x for x in calls),
        "a_decisions": Counter(x["action"] for x in a_rows),
        "a_released": sum(x["released"] for x in a_rows),
        "a_correct": sum(x["valid"] for x in a_rows),
        "a_first_ok": sum(x["test"]["ok"] for x in a_rows),
        "b_methods": Counter(
            str((x["plan"]["permutation"], x["plan"]["scaling"]))
            for x in raw
            if x["offered"]
        ),
        "b_passed": sum(x["pass"] for x in valid),
        "b_attempts": len(valid),
        "p50_model_s": {
            role: median([x["elapsed_s"] for x in calls if x["role"] == role])
            for role in sorted({x["role"] for x in calls})
        },
        "elapsed": calls[-1]["received"] - calls[0]["sent"],
        "result": diff,
        "blocks": len(pairs),
        "rows": len(results),
    }
    (sub / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(src, summary, flush=True)


if __name__ == "__main__":
    folder = Path(sys.argv[1]).resolve()
    for name in sys.argv[2:]:
        process(folder, name, folder / "simgrid")
