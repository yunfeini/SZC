"""Online calls for actual PAI epochs. FIFO continues while the model is running."""

import csv
import json
import math
import sys
from pathlib import Path
from time import perf_counter

from agents import backend, choice
from traces import proposals, remaining, solve

from event_queue import BASE, csvrows, match, run

# isort: split
# traces loads the PAI code path.
from negotiate import fits, use


def emit(path, row):
    with path.open("a") as f:
        print(json.dumps(row, separators=(",", ":")), file=f)


def main(out, feedback=False, contrast=False):
    # Capital M denotes a fresh LLM call. R uses the same comparator directly.
    modes = (
        ("rr", "mr", "rm", "strict")
        if contrast
        else (("conditional",) if feedback else ("paid", "instant"))
    )
    match(BASE)
    cfg = json.loads(Path("design.json").read_text())
    out.mkdir()
    with backend(out, cfg) as port:
        for mode in modes:
            (out / "calls.jsonl").touch()
            (out / (mode + ".jsonl")).touch()
            (out / (mode + ".rules.jsonl")).touch()

            def decide(t, queue, cap, mode=mode):
                started = perf_counter()
                pair = next(proposals(queue, cap, "pressure"), None)
                if pair is None:
                    return None
                a, b = pair
                byid = {r[0]: r for r in queue}

                def call(role, obs, field, choices, prompt):
                    expected = None
                    if feedback:
                        if role == "HPC":
                            gaps = [
                                x - y
                                for x, y in zip(
                                    obs["after_A_gpu_cpu"], obs["published_B_gpu_cpu"]
                                )
                            ]
                            obs["remaining_if_reuse"] = {"gpu": gaps[0], "cpu": gaps[1]}
                            expected = "reuse" if min(gaps) >= 0 else "replan"
                            prompt = "Tool result: signed resources remaining_if_reuse. If a value is negative the published plan does not fit; choose replan. If both nonnegative choose reuse."
                        else:
                            cap0 = obs["free_gpu_cpu"]
                            excess = [
                                (d - v) / max(1, v)
                                for d, v in zip(obs["total_gpu_cpu"], cap0)
                            ]
                            obs["excess_percent"] = {
                                "gpu": round(excess[0] * 100, 3),
                                "cpu": round(excess[1] * 100, 3),
                            }
                            expected = (
                                "fifo"
                                if max(excess) <= 0
                                else (
                                    "save_gpu" if excess[0] >= excess[1] else "save_cpu"
                                )
                            )
                            prompt = "Use excess_percent tool to choose your tie-breaker. When both nonpositive use fifo. If GPU has largest positive excess choose save_gpu. If CPU has largest positive excess choose save_cpu."
                    if (
                        mode in ("rr", "mr", "rm")
                        and mode[0 if role == "HPC" else 1] == "r"
                    ):
                        assert expected is not None
                        emit(
                            out / (mode + ".rules.jsonl"),
                            {
                                "role": role,
                                "t": t,
                                "observation": obs,
                                "expected": expected,
                            },
                        )
                        return expected
                    for attempt in range(2 if feedback else 1):
                        ans, rec = choice(
                            port, cfg, role, obs, {field: choices}, prompt
                        )
                        valid = ans is not None and (
                            expected is None or ans[field] == expected
                        )
                        emit(
                            out / "calls.jsonl",
                            {
                                "t": t,
                                "mode": mode,
                                "observation": obs,
                                "answer": ans,
                                "expected": expected,
                                "valid": valid,
                                "attempt": attempt,
                                **rec,
                            },
                        )
                        if valid:
                            return ans[field]
                        prompt += (
                            " Prior proposal "
                            + str(ans)
                            + " failed the deterministic resource check. Re-evaluate the signs and compare magnitudes."
                        )
                    return None

                def offer(role, user, bound, private):
                    # Model chooses which optimization to run. Only the user's own pending jobs enter it.
                    anchor = user[1]
                    eligible = [r for r in private if fits(r[2:4], bound)]
                    assert anchor in eligible and all(r[1] == user[0] for r in eligible)
                    method = call(
                        role,
                        {
                            "eligible_jobs": len(eligible),
                            "free_gpu_cpu": bound,
                            "total_gpu_cpu": use(eligible),
                            "oldest_wait": t - anchor[4],
                        },
                        "method",
                        ["fifo", "save_gpu", "save_cpu"],
                        "Plan the user's batch. Include its oldest eligible job. Maximize count first. Break ties by FIFO if all fit, otherwise conserve the more constrained resource using its total demand relative to free supply. Resource order is GPU, CPU.",
                    )
                    if method is None:
                        return [], None
                    # Keep real demands for validation, choose a deterministic priority before CP-SAT.
                    if method != "fifo":
                        eligible.sort(key=lambda r: r[2 if method == "save_gpu" else 3])
                    ids = solve(
                        {"cap": bound, "private": eligible, "must": [anchor[0]]}
                    )["reply"]
                    assert anchor[0] in ids and fits(use([byid[j] for j in ids]), bound)
                    return ids, method

                ra, ma = offer(
                    "A", a, remaining(cap, [b[1]]), [j for j in queue if j[1] == a[0]]
                )
                if not ra:
                    return None
                residual = remaining(cap, [byid[j] for j in ra])
                prior = remaining(cap, [a[1]])
                bq = [r for r in queue if r[1] == b[0]]
                menu = solve({"cap": prior, "private": bq, "must": [b[1][0]]})["reply"]
                known = [byid[i] for i in menu]
                route = call(
                    "HPC",
                    {
                        "original_gpu_cpu": prior,
                        "after_A_gpu_cpu": residual,
                        "published_B_gpu_cpu": use(known),
                        "published_count": len(menu),
                    },
                    "tool",
                    ["reuse", "replan"],
                    "Compare the published batch against resources remaining after A. Choose reuse when both GPU and CPU requirements fit. Otherwise ask B to replan under the new bound.",
                )
                if route is None:
                    return None
                rb, mb = offer("B", b, residual, bq if route == "replan" else known)
                if not rb:
                    return None
                union = set(rb + menu)
                keep = solve(
                    {
                        "cap": residual,
                        "private": [j for j in bq if j[0] in union],
                        "must": [b[1][0]],
                    }
                )["reply"]
                selected = ra + keep
                assert a[0] != b[0] and len(selected) == len(set(selected))
                assert fits(use([byid[j] for j in selected]), cap)
                seconds = perf_counter() - started
                print(
                    mode, t, ma, route, mb, len(selected), round(seconds, 2), flush=True
                )
                return {
                    "start": t,
                    "selected": selected,
                    "a": a[0],
                    "b": b[0],
                    "a_jobs": ra,
                    "b_jobs": rb,
                    "published": menu,
                    "capacity": cap,
                    "residual": residual,
                    "expected": "reuse" if fits(use(known), residual) else "replan",
                    "decision": route,
                    "tool_a": ma,
                    "tool_b": mb,
                    "elapsed": seconds,
                    "latency_ticks": math.ceil(seconds),
                }

            starts, events = run(
                decide, mode == "instant", conditional=feedback and mode != "strict"
            )
            for ev in events:
                emit(out / (mode + ".jsonl"), ev)
            jobs = csvrows(BASE / "jobs.csv")
            with (out / (mode + ".csv")).open("w") as f:
                w = csv.DictWriter(f, list(jobs[0]), lineterminator="\n")
                w.writeheader()
                for j in jobs:
                    j["jct"] = (
                        starts[int(j["job_id"])]
                        - int(j["submit_time"])
                        + int(j["duration"])
                    )
                    w.writerow(j)


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        "--feedback" in sys.argv or "--contrast" in sys.argv,
        "--contrast" in sys.argv,
    )
