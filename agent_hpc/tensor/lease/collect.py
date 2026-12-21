import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import torch
from agents import backend, choice
from protocol import (
    CAP,
    PROMPT,
    D,
    N,
    authorized,
    contract,
    digest,
    order,
    permits,
    profiles,
)
from setup_lab import put

from kernel import Task, cfg, clock, emit, read
from race import run_scalar


def ask(port, r, zero, ref):
    sent = clock() - zero
    answer, meta = choice(
        port, cfg, "B", r["obs"], {"path": ["size", "work", "decline"]}, PROMPT
    )
    ticket = {"key": r["key"], "path": (answer or {}).get("path"), "source": ref}
    return dict(
        sent=sent,
        answer=answer,
        ticket=ticket,
        valid=authorized(r, ticket),
        ready=clock() - zero,
        **meta,
    )


def run(out):
    out.mkdir()
    put(out / "design.json", D)
    put(
        out / "device.json",
        {
            "gpu": torch.cuda.get_device_name(),
            "uuid": str(torch.cuda.get_device_properties(0).uuid),
            "torch": torch.__version__,
        },
    )
    tasks = {k: Task(k) for k in D["A"] + D["B"]}
    trees = {}
    for name, t in tasks.items():
        for k in ["size"] if name in D["A"] else ["size", "work"]:
            q = t.build(k)
            trees[name, k] = q
            desc = t.describe(k, q)
            for j in range(D["reps"] + 1):
                emit(out / "profile.jsonl", dict(case=name, seq=j, **desc, **t.run(q)))
    p = profiles(read(out / "profile.jsonl"))
    put(out / "profiles.json", p)
    sig = digest(p)
    cache = {}
    with backend(out, cfg) as port, ThreadPoolExecutor(1) as pool:
        pool.submit(lambda: 0).result()
        for rid, (e, i, actor) in enumerate(order()):
            r = contract(p, e, i)
            b = r["b"]
            old = cache.get(b) if actor == "reuse" else None
            hit = authorized(r, old)
            hist = []
            marks = []
            pending = info = service = None
            torch.cuda.synchronize()
            torch.cuda.reset_peak_memory_stats()
            base = torch.cuda.memory_allocated()
            zero = clock()

            def call(name, k, zero=zero):
                start = clock() - zero
                v = run_scalar(tasks[name], trees[name, k])
                return dict(start=start, end=clock() - zero, **v)

            for j in range(1, N + 1):
                hist.append(call(r["a"], "size"))
                if j == N or actor == "serial" or service:
                    continue
                t = clock() - zero
                if j == 1 and actor in ("fresh", "reuse") and not hit:
                    pending = pool.submit(ask, port, r, zero, rid)
                if pending and pending.done():
                    info = pending.result()
                approved = actor == "rule" or hit or bool(info and info["valid"])
                fit = permits(r, j, t)
                marks.append({"j": j, "t": t, "approved": approved, "fit": fit})
                if approved and fit:
                    service = call(b, r["path"])
            inserted = service is not None
            if service is None:
                service = call(b, r["path"])
            peak = torch.cuda.max_memory_allocated() - base
            if pending:
                info = pending.result()
                if actor == "reuse" and info["valid"]:
                    cache[b] = info["ticket"]
            ok = peak <= CAP and all(x["ok"] for x in hist + [service])
            emit(
                out / "runs.jsonl",
                {
                    "id": rid,
                    "e": e,
                    "i": i,
                    "actor": actor,
                    "contract": r,
                    "profiles": sig,
                    "hit": hit,
                    "old": old,
                    "history": hist,
                    "B": service,
                    "marks": marks,
                    "insert": inserted,
                    "peak": peak,
                    "ok": ok,
                    "info": info,
                },
            )
            print(
                rid,
                e,
                i,
                actor,
                hit,
                inserted,
                round(hist[-1]["end"], 3),
                round(service["end"], 3),
                ok,
                flush=True,
            )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
