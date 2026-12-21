"""A real nonblocking service trial with two CUDA streams and independent model device."""

import random
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import torch
from agents import backend, choice

from kernel import MiB, Task, cfg, clock, emit, read
from plan import PROMPT, bounds, observe, options, rule


def run_scalar(task, tree):
    total = 0j
    for i in range(tree.nslices):
        total += tree.contract_slice(
            task.arrays, i, backend="torch", implementation="cotengra"
        ).item()
    err = abs(total - task.check) / abs(task.check)
    return {
        "real": total.real,
        "imag": total.imag,
        "relative": err,
        "ok": err <= cfg["rtol"][task.dtype],
    }


def run(root, seed=42):
    dest = root / ("race" if seed == 42 else f"race_{seed}")
    dest.mkdir()
    a = Task(cfg["anchor"])
    b = Task("qc_maxcut_n25_r4_p4")
    A = a.build("size")
    direct = b.build("work")
    small = b.build("size", slices=4)
    reserve = bounds(read(root / "fixed.jsonl"))["size1"]
    for task, q in [(a, A), (b, direct), (b, small)]:
        result = task.run(q)
        emit(dest / "warmup.jsonl", dict(case=task.name, **result))
        assert result["ok"]
    sa, sb = torch.cuda.Stream(), torch.cuda.Stream()
    jobs = [(k, m) for k in (1, 16) for m in ("serial", "published", "rule", "model")]
    random.Random(seed).shuffle(jobs)
    with backend(dest, cfg) as port, ThreadPoolExecutor(1) as pool:
        for count, policy in jobs:
            torch.cuda.synchronize()
            torch.cuda.reset_peak_memory_stats()
            base = torch.cuda.memory_allocated()
            start = threading.Event()
            state = {}

            def service(reps, signal, trace):
                with torch.cuda.stream(sa):
                    trace["zero"] = clock()
                    signal.set()
                    rows = []
                    for _ in range(reps):
                        r = run_scalar(a, A)
                        rows.append(dict(end=clock() - trace["zero"], **r))
                    return rows

            future = pool.submit(service, count, start, state)
            start.wait()
            now = state["zero"]
            picked = None
            cand = {}
            plan = None
            if policy in ("model", "rule"):
                cand = options(b, reserve)
                obs = observe(cand, b, reserve)
                if policy == "model":
                    ans, rec = choice(
                        port, cfg, "B", obs, {"recipe": list(cand)}, PROMPT
                    )
                    emit(dest / "calls.jsonl", dict(count=count, answer=ans, **rec))
                    picked = (ans or {}).get("recipe")
                else:
                    picked = rule(cand)
                if picked in cand:
                    plan = cand[picked]
                    q = b.build(plan["root"])
                    for ix in plan["cut"]:
                        q.remove_ind_(ix)
                    assert b.describe(plan["root"], q) == plan
            elif policy == "published":
                q = small
                plan = b.describe("size", q)
            ready = clock() - now
            if policy == "serial" or plan is None or future.done():
                history = future.result()
                q = direct
                used = b.describe("work", q)
                reason = "serial" if policy == "serial" else "late_or_rejected"
            else:
                used = plan
                reason = "concurrent"
            began = clock() - now
            with torch.cuda.stream(sb):
                answer = run_scalar(b, q)
            finish = clock() - now
            history = future.result()
            torch.cuda.synchronize()
            peak = torch.cuda.max_memory_allocated() - base
            valid = (
                all(x["ok"] for x in history) and answer["ok"] and peak <= 4096 * MiB
            )
            record = {
                "count": count,
                "policy": policy,
                "options": cand,
                "picked": picked,
                "ready": ready,
                "start_b": began,
                "end_b": finish,
                "end_a": history[-1]["end"],
                "peak": peak,
                "valid": valid,
                "method": reason,
                "plan": used,
                "history": history,
                "answer": answer,
                "makespan": max(history[-1]["end"], finish),
            }
            emit(dest / "race.jsonl", record)
            print(
                count,
                policy,
                reason,
                round(ready, 3),
                round(history[-1]["end"], 3),
                round(record["makespan"], 3),
                peak / MiB,
                valid,
                flush=True,
            )


if __name__ == "__main__":
    run(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 42)
