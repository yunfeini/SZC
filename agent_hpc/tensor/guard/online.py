"""Two live agents negotiate a bounded nonpreemptible insertion while A keeps running."""

import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import torch
from agents import backend, choice
from setup_lab import CAP, ROOT, put
from trial import Bench

from kernel import cfg, clock, emit, read
from race import run_scalar

CFG = json.loads((ROOT / "online.json").read_text())
B_PROMPT = (
    "You serve tenant B. Choose the fastest registered path whose estimated time fits the offered slot. "
    "Each path has already passed B's numerical check. Both execution and remaining margin are milliseconds. "
    "A negative remaining margin means the path cannot fit. Decline when neither is feasible. Prefer size for ties."
)
H_PROMPT = (
    "You are HPC admission control. Decide whether to authorize an early B launch at the next A function boundary. "
    "Time margins are signed milliseconds and include B service. Authorize only a proposed path when both margins are "
    "nonnegative. Otherwise keep serial service. The ledger rechecks at commit."
)

MID = json.loads((ROOT / "middle.json").read_text())
assert all(MID[k] == CFG[k] for k in ("A_slack", "B_fraction"))


def deadlines(r, n):
    a = r["ap"]["seconds"] * n
    return a * (1 + CFG["A_slack"]), a * CFG["B_fraction"]


def budget(r, n, i, t):
    da, db = deadlines(r, n)
    return da - t - (n - i) * r["ap"]["seconds"], db - t


def b_request(plans, allow):
    return {
        p["root"]: {
            "service_ms": round(p["seconds"] * 1000, 4),
            "remaining_ms": round((allow - p["seconds"]) * 1000, 4),
        }
        for p in plans
    }


def h_request(offer, margins):
    c = offer["seconds"] if offer else 0
    return {
        "proposed": offer is not None,
        "service_ms": round(1000 * c, 4),
        "A_margin_ms": round((margins[0] - c) * 1000, 4),
        "B_margin_ms": round((margins[1] - c) * 1000, 4),
    }


def negotiate(port, plans, r, n, initial, current, start, single=False):
    def ask(role, obs, field, choices, prompt):
        sent = clock() - start
        answer, rec = choice(port, cfg, role, obs, {field: choices}, prompt)
        return dict(sent=sent, received=clock() - start, obs=obs, answer=answer, **rec)

    first = ask(
        "B",
        b_request(plans, min(initial)),
        "path",
        ["size", "work", "decline"],
        B_PROMPT,
    )
    chosen = (first["answer"] or {}).get("path")
    selected = next((x for x in plans if x["root"] == chosen), None)
    if single:
        valid = (
            selected == plans[0]
            if min(initial) >= plans[0]["seconds"]
            else chosen == "decline"
        )
        return {
            "calls": [first],
            "b_valid": valid,
            "authorize": valid and selected is not None,
            "ready": clock() - start,
        }
    # The last completed function is the only progress visible. No future timestamps.
    completed = current()
    stamp = clock() - start
    margins = budget(r, n, completed, stamp)
    second = ask(
        "HPC", h_request(selected, margins), "action", ["authorize", "serial"], H_PROMPT
    )
    valid = (
        selected == plans[0]
        if min(initial) >= plans[0]["seconds"]
        else chosen == "decline"
    )
    expected = (
        "authorize" if selected and min(margins) >= selected["seconds"] else "serial"
    )
    hpc = (second["answer"] or {}).get("action")
    allowed = valid and selected is not None and hpc == expected == "authorize"
    return {
        "calls": [first, second],
        "completed": completed,
        "stamp": stamp,
        "b_valid": valid,
        "h_valid": hpc == expected,
        "authorize": allowed,
        "ready": clock() - start,
    }


def jobs(mid=False):
    if mid:
        result = [
            (i, n, m)
            for n in MID["repeats"]
            for i in range(MID["pairs"])
            for m in MID["actors"]
        ]
        random.Random(MID["seed"]).shuffle(result)
        return result
    result = [
        (i, n, m)
        for n in CFG["repeats"]
        for i in (range(12) if n == 6 else CFG["long_indices"])
        for m in CFG["actors"]
    ]
    random.Random(CFG["seed"]).shuffle(result)
    return result


def timed(bench, idx, n, method, paths, worker, port):
    r = bench.profiles[idx]
    history = []
    marks = []
    pending = None
    info = None
    b = None
    why = "serial"
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    base = torch.cuda.memory_allocated()
    zero = clock()

    def call(p):
        with torch.cuda.stream(bench.sa):
            t = clock() - zero
            scalar = run_scalar(bench.tasks[p["case"]], bench.trees[p["hash"]])
            return dict(start=t, end=clock() - zero, **scalar)

    for i in range(1, n + 1):
        history.append(call(r["ap"]))
        if b is not None or i == n or method == "serial":
            continue
        t = clock() - zero
        room = budget(r, n, i, t)
        cost = r["direct"]["seconds"]
        feasible = min(room) >= cost
        if method in ("one", "model") and i == 1:
            pending = worker.submit(
                negotiate,
                port,
                paths,
                r,
                n,
                room,
                lambda: len(history),
                zero,
                method == "one",
            )
        ready = bool(pending and pending.done())
        if ready:
            info = pending.result()
        use = method == "gap" or (
            feasible and (method == "gate" or (ready and info["authorize"]))
        )
        marks.append(
            {
                "i": i,
                "t": t,
                "margin": room,
                "feasible": feasible,
                "ready": ready,
                "used": bool(use),
            }
        )
        if use:
            b = call(r["direct"])
            why = "insert"
    if b is None:
        b = call(r["direct"])
        if method in ("one", "model"):
            why = (
                "expired"
                if info is None
                else ("recheck" if info["authorize"] else "rejected")
            )
        elif method == "gate":
            why = "insufficient"
    peak = torch.cuda.max_memory_allocated() - base
    if pending:
        info = pending.result()
    return {
        "index": idx,
        "n": n,
        "actor": method,
        "history": history,
        "B": b,
        "marks": marks,
        "why": why,
        "info": info,
        "peak": peak,
        "ok": peak <= CAP and all(x["ok"] for x in history + [b]),
        "a_end": history[-1]["end"],
        "b_end": b["end"],
        "inputs": bench.signature,
    }


def run(root, mid=False):
    out = root / ("middle" if mid else "online")
    out.mkdir()
    put(out / "config.json", MID if mid else CFG)
    profiles = read(root / "profile.jsonl")
    bench = Bench(root)
    menus = {}
    for item in bench.profiles:
        name = item["b"]
        if name in menus:
            continue
        group = [
            x
            for x in profiles
            if x["case"] == name and x["slices"] == 1 and x["seq"] > 0
        ]
        from statistics import median

        menus[name] = sorted(
            [
                {
                    "root": k,
                    "seconds": median(x["seconds"] for x in group if x["root"] == k),
                }
                for k in ["size", "work"]
            ],
            key=lambda x: x["seconds"],
        )
        assert menus[name][0]["seconds"] == item["direct"]["seconds"]
    put(out / "menus.json", menus)
    with backend(out, cfg) as port, ThreadPoolExecutor(1) as worker:
        worker.submit(lambda: 0).result()
        for idx, n, method in jobs(mid):
            record = timed(
                bench, idx, n, method, menus[bench.profiles[idx]["b"]], worker, port
            )
            emit(out / "runs.jsonl", record)
            print(
                idx,
                n,
                method,
                record["why"],
                round(record["a_end"], 3),
                round(record["b_end"], 3),
                record["ok"],
                flush=True,
            )
    bench.close()


if __name__ == "__main__":
    run(Path(sys.argv[1]), "--middle" in sys.argv)
