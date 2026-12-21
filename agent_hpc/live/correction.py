"""Live tool feedback for protocol violations; an unsuccessful retry cannot authorize a plan."""

import json
import sys
from pathlib import Path

from agents import backend, choice
from measure import execute, inputs

from collect import write
from execute import read
from pilot import PLANS


def best(call):
    obs = call["context"]
    if call["role"] == "HPC":
        times = obs["estimated_pair_finish_us"]
        return "ask" if times["ask"] < times["keep"] else "keep"
    valid = [r for r in PLANS if obs[r]["all_passed"]]
    return (
        min(valid, key=lambda r: (obs[r]["error_units"], obs[r]["median_us"]))
        if valid
        else "decline"
    )


def main(root):
    src = root / "refined"
    out = root / "feedback_numeric"
    out.mkdir()
    for filename in ("calls.jsonl", "actual.jsonl"):
        (out / filename).touch()
    cfg = json.loads((src / "config.json").read_text())
    original = read(src / "calls.jsonl")
    tasks = {x["b_seq"]: x for x in read(src / "actions.jsonl") if x["offered"]}
    with backend(out, cfg) as port:
        for x in original:
            if x["role"] == "A":
                continue
            key = "decision" if x["role"] == "HPC" else "recipe"
            if (x["answer"] or {}).get(key) == best(x):
                continue
            obs = x["context"].copy()
            if key == "recipe":
                delta = (
                    obs["native"]["error_units"] - obs["equilibrated"]["error_units"]
                )
                obs["native_minus_equilibrated_error"] = delta
                prompt = "The previous choice failed the pilot comparison. Both recipes passed. Lower error is better. Recheck the signed difference native minus equilibrated. Positive means native error is higher. Negative means native error is lower. Choose the better recipe."
                fields = {key: [*PLANS, "decline"]}
            else:
                d = obs["estimated_pair_finish_us"]
                obs["keep_minus_ask_us"] = d["keep"] - d["ask"]
                prompt = "The previous answer failed the schedule check. Recompare projected finish times in microseconds. A negative keep_minus_ask_us means keep finishes earlier. Choose the faster plan. Ties keep."
                fields = {key: ["keep", "ask"]}
            obs["previous"] = x["answer"]
            ans, c = choice(port, cfg, x["role"], obs, fields, prompt)
            accepted = (ans or {}).get(key) == best(x)
            write(
                out / "calls.jsonl",
                {
                    "original_seq": x["seq"],
                    "answer": ans,
                    "valid": accepted,
                    "target": best(x),
                    **c,
                },
            )
            print(x["seq"], x["role"], ans, accepted, flush=True)
    # All successful changes of a recipe must be executed independently on original A,b.
    for r in read(out / "calls.jsonl"):
        if r["role"] == "B" and r["valid"]:
            x = tasks[r["original_seq"]]
            a, b, _ = inputs(x["b"])
            plan = PLANS[r["answer"]["recipe"]]
            result = execute(a, b, plan, "gpu", cfg)
            write(
                out / "actual.jsonl",
                {"seq": x["b_seq"], "case": x["b"], "plan": plan, **result},
            )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
