"""Split CPU-side predictions, trial calibration and service-only records."""

import csv
import hashlib
import json
import random
import statistics
import sys
from pathlib import Path

from spec import MB, D, choose, estimate, widths

TR = Path("stream/evidence")
CATS = [(q, t) for q in D["quotas"] for t in D["windows"]]


def load(p):
    return json.loads(p.read_text())


def lines(p):
    return [json.loads(x) for x in p.read_text().splitlines()]


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def write(p, rows):
    with p.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def mask(mem, sec):
    return sum(1 << j for j, (q, t) in enumerate(CATS) if mem <= q * MB and sec <= t)


def build(root):
    assert load(root / "design.json") == D
    data = lines(root / "measurements.jsonl")
    trials = range(3)
    expected = []
    jobs = [(n, c, w) for n, c in D["grids"] for w in widths(n)]
    rng = random.Random(D["seed"])
    for t in range(-1, 3):
        for role in ["warmup"] if t < 0 else ["calibration", "service"]:
            rng.shuffle(jobs)
            expected.extend((role, t, n, c if t >= 0 else w, w) for n, c, w in jobs)
    assert [
        (x["role"], x["trial"], x["n"], x["count"], x["width"]) for x in data
    ] == expected
    assert all(
        x["peak"] > 0 and x["seconds"] > 0 and 0 <= x["error"] < D["atol"] for x in data
    )
    table = {(x["role"], x["trial"], x["n"], x["width"]): x for x in data}
    plan = {(x["trial"], x["n"], x["quota"]): x for x in lines(root / "planner.jsonl")}
    assert len(plan) == 117 and all(
        a["width"] == choose(n, q) and a["seconds"] > 0 for (t, n, q), a in plan.items()
    )
    rows = []
    messages = []
    static = []
    text = []
    informed = []
    for i, (n, c) in enumerate(D["grids"]):
        ws = widths(n)
        big = max(ws)
        mem = {
            w: max(table["calibration", t, n, w]["peak"] for t in trials) for w in ws
        }
        sec = {
            w: statistics.median(
                table["calibration", t, n, w]["seconds"] for t in trials
            )
            for w in ws
        }
        for w in ws:
            sv = [table["service", t, n, w] for t in trials]
            rows.append(
                {
                    "task": i,
                    "n": n,
                    "count": c,
                    "width": w,
                    "peak_mib": round(mem[w] / MB, 4),
                    "estimated_mib": round(estimate(n, w) / MB, 4),
                    "calibration_s": sec[w],
                    "service_s": statistics.median(x["seconds"] for x in sv),
                    "max_error": max(x["error"] for x in sv),
                    "cells": mask(mem[w], sec[w]).bit_count(),
                }
            )
        for kind, subset in [
            ("menu", [big]),
            ("compact", [1]),
            ("pair", sorted({1, big})),
            ("library", ws),
        ]:
            # Slot-to-plan mapping frozen before reading any service timing.
            choice = [
                min(
                    [w for w in subset if mem[w] <= q * MB and sec[w] <= b],
                    key=lambda w: (sec[w], w),
                    default=0,
                )
                for q, b in CATS
            ]
            visible = sum(1 << j for j, w in enumerate(choice) if w)
            if kind == "menu":
                base = visible
            success = []
            for t in trials:
                bits = 0
                for j, w in enumerate(choice):
                    if w:
                        v = table["service", t, n, w]
                        bits |= mask(v["peak"], v["seconds"]) & (1 << j)
                success.append(bits)
                static.append(
                    {
                        "task": i,
                        "n": n,
                        "menu": kind,
                        "trial": t,
                        "base": visible,
                        "accepted": bits,
                        "widths": "|".join(map(str, subset)),
                        "assignment": "|".join(map(str, choice)),
                        "registration_s": sum(
                            table["calibration", t, n, w]["seconds"] for w in subset
                        ),
                    }
                )
            text.extend([visible, *success])
            informed.extend([visible, *success])
        for qi, q in enumerate(D["quotas"]):
            w = choose(n, q)
            fresh = w > 0 and w != big
            forecast = sec[big] * max(1.0, mem[big] / (MB * q))
            pred = (mask(q * MB, forecast) & ~base) if forecast <= 8 else 0
            cpu_time = sec[big] if fresh else 0.0
            cpu_mask = (mask(estimate(n, w), cpu_time) & ~base) if fresh else 0
            text.extend([pred, forecast])
            informed.extend([cpu_mask, cpu_time])
            for t in trials:
                cost = plan[t, n, q]["seconds"]
                service = actual = 0
                cal = 0.0
                if fresh:
                    response = table["calibration", t, n, w]
                    cal = response["seconds"]
                    actual = (
                        (mask(response["peak"], cal) & ~base)
                        if response["peak"] <= q * MB
                        else 0
                    )
                    test = table["service", t, n, w]
                    service = (
                        mask(test["peak"], test["seconds"])
                        if test["peak"] <= q * MB
                        else 0
                    )
                items = [int(fresh), cost, cpu_mask, cpu_time, cal, actual, service]
                text.extend(items)
                informed.extend(items)
                messages.append(
                    {
                        "task": i,
                        "n": n,
                        "q": qi,
                        "quota": q,
                        "width": w,
                        "trial": t,
                        "pred": pred,
                        "forecast": forecast,
                        "fresh": int(fresh),
                        "cpu": cost,
                        "cpu_mask": cpu_mask,
                        "cpu_est": cpu_time,
                        "tail": cal,
                        "actual": actual,
                        "accepted": service,
                        "status": "absent"
                        if not w
                        else "registered"
                        if not fresh
                        else "over_quota"
                        if response["peak"] > q * MB
                        else "late"
                        if cost + cal > 8
                        else "usable",
                    }
                )
    for name, fields in [("tables.txt", text), ("shape.txt", informed)]:
        (root / name).write_text(" ".join(map(str, fields)) + "\n")
    write(root / "paths.csv", rows)
    write(root / "messages.csv", messages)
    write(root / "static.csv", static)
    deps = [
        TR / k
        for k in (
            "pai.txt",
            "hpc.txt",
            "design.json",
            "summary.csv",
            "controls/effects.csv",
            "runs.csv",
        )
    ] + [
        Path(x)
        for x in (
            "../experiments/platform.xml",
            "stream/sim.cpp",
            "negotiate/replay.cpp",
            "scale/search.cpp",
            "scale/bounded.cpp",
            "scale/evidence/catalog.txt",
            "negotiate/evidence/messages.txt",
        )
    ]
    (root / "inputs.json").write_text(
        json.dumps(
            {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in deps}, indent=2
        )
        + "\n"
    )


if __name__ == "__main__":
    build(Path(sys.argv[1]))
