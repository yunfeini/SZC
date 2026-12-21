"""New requests from private path generation. Only the two A profiles enter the scheduler."""

import random
import sys
from pathlib import Path

from agents import backend, choice

from kernel import MiB, Task, cfg, clock, cohort, emit, read


def bounds(fixed):
    anchor = {r["mode"]: r for r in fixed if r["case"] == cfg["anchor"]}
    assert all(anchor[k]["ok"] for k in cfg["a_modes"])
    return {k: cfg["pool_mib"] * MiB - anchor[k]["peak"] for k in cfg["a_modes"]}


def options(task, capacity):
    plans = {}
    unique = set()
    for root in ["size", "work"]:
        for style, mult in [("normal", 3), ("safe", 5)]:
            tree = task.build(root, target=capacity // (task.unit * mult))
            desc = task.describe(root, tree)
            if (
                desc["hash"] in unique
                or desc["slices"] > 16
                or desc["largest"] * mult > capacity
            ):
                continue
            unique.add(desc["hash"])
            plans[root + "_" + style] = desc
    return plans


def rule(plans):
    return min(
        plans,
        key=lambda i: (plans[i]["ops"], plans[i]["slices"], plans[i]["largest"], i),
        default="decline",
    )


def observe(plans, task, capacity):
    return {
        "capacity_KiB": capacity // 1024,
        "operand_count": len(task.inputs),
        "dtype": task.dtype,
        "proposals": {
            k: {
                "slices": p["slices"],
                "largest_KiB": p["largest"] // 1024,
                "total_M_op": round(p["ops"] / 1e6, 2),
                "margin_KiB": (capacity - 3 * p["largest"]) // 1024,
            }
            for k, p in plans.items()
        },
    }


PROMPT = (
    "Select one locally generated quantum tensor contraction for the offered GPU memory quota. "
    "All listed slice sets preserve the scalar result mathematically. The listed largest tensor is only an estimate. "
    "margin is quota minus three times that estimate, and actual peak can differ. "
    "Prefer low total operations and fewer sequential slices, while avoiding excessive risk of quota overflow. "
    "If there is no proposal, decline. Return a single recipe name."
)


def main(root, conservative=False):
    cap = bounds(read(root / "fixed.jsonl"))
    names = [
        r["name"] for r in cohort() if r["eligible"] and r["name"] != cfg["anchor"]
    ]
    rng = random.Random(42)
    jobs = [
        (n, k, arm)
        for n in names
        for k in cap
        for arm in (["guard"] if conservative else ["live", "masked"])
    ]
    rng.shuffle(jobs)
    out = root / ("conservative" if conservative else "planning")
    out.mkdir()
    (out / "calls.jsonl").touch()
    with backend(out, cfg) as port:
        for seq, (name, scenario, arm) in enumerate(jobs):
            offered = cap[
                scenario if arm == "live" else ("size1" if conservative else "size4")
            ]
            task = Task(name, reside=False)
            start = clock()
            plans = options(task, offered)
            obs = observe(plans, task, offered)
            pick = rule(plans)
            cost = clock() - start
            answer = None
            extra = 0.0
            if plans:
                answer, rec = choice(
                    port, cfg, "B", obs, {"recipe": list(plans)}, PROMPT
                )
                emit(out / "calls.jsonl", dict(seq=seq, answer=answer, **rec))
                extra = rec["elapsed_s"]
            model = (answer or {}).get("recipe", "decline")
            emit(
                out / "offers.jsonl",
                {
                    "seq": seq,
                    "case": name,
                    "scenario": scenario,
                    "arm": arm,
                    "capacity": cap[scenario],
                    "offered": offered,
                    "plans": plans,
                    "obs": obs,
                    "rule": pick,
                    "model": model,
                    "plan_s": cost,
                    "model_s": extra,
                },
            )
            print(
                seq,
                name,
                scenario,
                arm,
                len(plans),
                model,
                pick,
                round(cost + extra, 3),
                flush=True,
            )


if __name__ == "__main__":
    main(Path(sys.argv[1]), "--conservative" in sys.argv)
