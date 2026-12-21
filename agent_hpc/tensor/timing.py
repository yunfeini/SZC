"""Crossover estimates and independent checks of real two-stream launches."""

import csv
import hashlib
import json
import sys
from pathlib import Path
from statistics import median

from assess import put
from data import load
from kernel import MiB, Task, cfg, read
from plan import PROMPT, bounds, observe, options, rule


def verify_scalar(x, case):
    ref = complex(load(case)[-1])
    delta = abs(complex(x["real"], x["imag"]) - ref) / abs(ref)
    assert x["relative"] == delta and x["ok"] == (delta <= cfg["rtol"]["complex128"])


def validate(root, folder="race"):
    src = root / folder
    raw = read(src / "race.jsonl")
    assert len(raw) == 8 and {(r["count"], r["policy"]) for r in raw} == {
        (n, k) for n in (1, 16) for k in ["model", "rule", "serial", "published"]
    }
    calls = read(src / "calls.jsonl")
    assert len(calls) == 2 and {c["count"] for c in calls} == {1, 16}
    assert (
        sum(
            "POST" in s and '"/api/chat"' in s
            for s in (src / "ollama.log").read_text().splitlines()
        )
        == 3
    )
    target = "qc_maxcut_n25_r4_p4"
    task = Task(target, False)
    capacity = bounds(read(root / "fixed.jsonl"))["size1"]
    table = []
    for x in raw:
        n = x["count"]
        assert len(x["history"]) == n and x["end_a"] == x["history"][-1]["end"]
        for r in x["history"]:
            verify_scalar(r, cfg["anchor"])
        verify_scalar(x["answer"], target)
        assert 0 <= x["ready"] <= x["start_b"] < x["end_b"] and x["makespan"] == max(
            x["end_b"], x["end_a"]
        )
        assert x["valid"] == (
            x["peak"] <= cfg["pool_mib"] * MiB
            and x["answer"]["ok"]
            and all(h["ok"] for h in x["history"])
        )
        if x["policy"] in ("rule", "model"):
            assert x["options"] == options(task, capacity)
            if x["policy"] == "rule":
                assert x["picked"] == rule(x["options"])
            else:
                c = next(c for c in calls if c["count"] == n)
                assert (
                    hashlib.sha256(
                        json.dumps(c["request"], sort_keys=True).encode()
                    ).hexdigest()
                    == c["hash"]
                )
                assert c["request"]["messages"][0][
                    "content"
                ] == PROMPT + "\n" + json.dumps(
                    observe(x["options"], task, capacity), sort_keys=True
                )
                assert c["elapsed_s"] <= x["ready"] and c["elapsed_s"] > 0
                if c["answer"] is not None:
                    assert (
                        json.loads(c["raw"]) == c["answer"]
                        and c["answer"]["recipe"] == x["picked"]
                    )
        concurrent = x["start_b"] < x["end_a"]
        if x["method"] == "concurrent":
            expected = (
                task.describe("size", task.build("size", slices=4))
                if x["policy"] == "published"
                else x["options"][x["picked"]]
            )
            assert x["plan"] == expected
        else:
            assert not concurrent and x["plan"] == task.describe(
                "work", task.build("work")
            )
        table.append(
            {
                "count": n,
                "policy": x["policy"],
                "ready": x["ready"],
                "start_b": x["start_b"],
                "overlap": int(concurrent),
                "slices": x["plan"]["slices"],
                "end_a": x["end_a"],
                "end_b": x["end_b"],
                "makespan": x["makespan"],
                "mib": x["peak"] / MiB,
                "valid": int(x["valid"]),
            }
        )
    put(src / "timing.csv", sorted(table, key=lambda x: (x["count"], x["policy"])))

    return table


def combined(root):
    by_seed = {
        seed: validate(root, "race" if seed == 42 else f"race_{seed}")
        for seed in (42, 43, 44)
    }
    output = []
    for reps in (1, 16):
        for policy in ("serial", "published", "rule", "model"):
            group = [
                next(x for x in rows if x["count"] == reps and x["policy"] == policy)
                for rows in by_seed.values()
            ]
            direct = [
                next(x for x in rows if x["count"] == reps and x["policy"] == "serial")
                for rows in by_seed.values()
            ]
            s = {
                "count": reps,
                "policy": policy,
                "fit": sum(r["valid"] for r in group),
                "overlap": sum(r["overlap"] for r in group),
            }
            for key in ["ready", "end_a", "end_b", "makespan", "mib"]:
                s[key] = median(x[key] for x in group)
            s["median_sum"] = median(x["end_a"] + x["end_b"] for x in group)
            s["pair_faster"] = sum(
                x["makespan"] < y["makespan"]
                for x, y in zip(group, direct, strict=True)
            )
            s["a_slower"] = sum(
                x["end_a"] > y["end_a"] for x, y in zip(group, direct, strict=True)
            )
            s["b_faster"] = sum(
                x["end_b"] < y["end_b"] for x, y in zip(group, direct, strict=True)
            )
            s["sum_lower"] = sum(
                x["end_a"] + x["end_b"] < y["end_a"] + y["end_b"]
                for x, y in zip(group, direct, strict=True)
            )
            output.append(s)
    put(root / "concurrent.csv", output)


def crossover(root):
    fixed = read(root / "fixed.jsonl")
    data = list(csv.DictReader((root / "delivery.csv").open()))
    times = {x["mode"]: x["seconds"] for x in fixed if x["case"] == cfg["anchor"]}
    result = []
    for v in data:
        if v["method"] not in [
            "rule_live",
            "model_live",
            "model_masked",
            "model_guard",
        ]:
            continue
        residual = int(v["fit"])
        finish = times[v["A"]]
        paid = float(v["plan_s"])
        t = float(v["total_s"])
        direct = min(
            (
                x["seconds"]
                for x in fixed
                if x["case"] == v["case"]
                and x["ok"]
                and x["peak"] <= cfg["pool_mib"] * MiB
            ),
            default=None,
        )
        exists = int(bool(v["hash"]))
        threshold = max(paid, t - direct) if residual and direct is not None else None
        result.append(
            {
                "case": v["case"],
                "A": v["A"],
                "method": v["method"],
                "returned": exists,
                "fit": residual,
                "finish_a": finish,
                "paid": paid,
                "ready_before_release": int(exists and paid < finish),
                "eligible_before_release": int(residual and paid < finish),
                "best_serial_b": direct,
                "overlap_break_even": threshold,
                "can_beat_serial": int(threshold is not None and threshold < finish),
            }
        )
    put(root / "crossover.csv", result)
    for m in ["model_live", "rule_live"]:
        sub = [x for x in result if x["method"] == m]
        print(
            m,
            {
                k: sum(x[k] for x in sub)
                for k in [
                    "returned",
                    "fit",
                    "ready_before_release",
                    "eligible_before_release",
                    "can_beat_serial",
                ]
            },
            "median crossover",
            median(
                x["overlap_break_even"]
                for x in sub
                if x["overlap_break_even"] is not None
            ),
        )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    combined(root)
    if "--only-race" not in sys.argv:
        crossover(root)
