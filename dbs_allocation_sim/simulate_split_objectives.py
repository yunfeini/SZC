#!/usr/bin/env python3
"""Split-objective retest: FDS alone (utilization-first) and PED alone (SLO-first).

FDS is the long-job class, so it is evaluated without any deadline notion:
the question is which of the 9 measured 2-D modes keeps the N-core node
busiest.  A fixed mode with c cores can co-run at most floor(N/c) copies,
so its utilization ceiling is floor(N/c)*c/N (at 64 cores (1,8)=10c ->
93.8%; at 128 cores (1,16)=18c -> 98.4%).  The experiment sweeps all 9
modes over the requested loads and records utilization, job throughput,
mean e2e and queue wait.

PED is the short-job class, so it is evaluated purely on deadline
attainment: fixed widths 1/8/16/24/32/48 and the least-core-second width
rule under FDS-free capacity, at SLO 600 s and 900 s.  Ordering is a
no-op inside a single class (FCFS == EDF), which the two width-rule
policies confirm.
"""

from __future__ import annotations

import argparse
import csv
import time
from pathlib import Path

import numpy as np

import simulate_gang_dpp as sim

OUT_DIR = Path(__file__).resolve().parent
FDS_LOADS_BASE = (0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0)
PED_LOADS_BASE = (0.5, 1.0, 2.0, 4.0, 8.0, 12.0, 16.0, 24.0)
# The wide ladders are tuned for 128 cores; other scales rescale them by
# cores/128 so the top of the ladder keeps the same relative offered load
# (256 -> x2, 1024 -> x8).
FDS_LOADS_WIDE = (0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0)
PED_LOADS_WIDE = (0.5, 1.0, 2.0, 4.0, 8.0, 12.0, 16.0, 24.0, 32.0, 48.0)
PED_SLOS = (600.0, 900.0)
PED_FIXED_WIDTHS = (1, 8, 16, 24, 32, 48)


def wide_ladders(cores: int):
    scale = cores / 128.0
    return (tuple(round(v * scale, 4) for v in FDS_LOADS_WIDE),
            tuple(round(v * scale, 4) for v in PED_LOADS_WIDE))


def run_fds_only(loads) -> list[dict]:
    sim.BASE_LAMBDA["fds"] = 1 / (40 * 3600.0)
    sim.BASE_LAMBDA["ped"] = 1e-15
    rows: list[dict] = []
    total = sim.TOTAL_CORES
    for mode in sorted(sim.FDS_MODES):
        of, fds = mode
        cores = sim.FDS_MODES[mode]["cores"]
        ceiling = (total // cores) * cores / total
        name = f"of{of}_fds{fds}"
        sim.POLICIES[name] = dict(order="fcfs", fixed={"fds": mode, "ped": 1})
        for loadx in loads:
            for seed in sim.SEEDS:
                report = sim.simulate_queue_policy(name, loadx, seed)
                row = next(r for r in report if r["cls"] == "fds")
                rows.append({
                    "policy": name,
                    "of": of,
                    "fds": fds,
                    "cores": cores,
                    "total_cores": total,
                    "wall_h": sim.FDS_MODES[mode]["wall"] / 3600.0,
                    "passed": sim.FDS_MODES[mode]["passed"],
                    "ceiling": ceiling,
                    "loadx": loadx,
                    "seed": seed,
                    "arrived": row["arrived"],
                    "completed": row["completed"],
                    "util": row["util_cluster"],
                    "throughput_per_h": row["throughput_per_h"],
                    "e2e_mean_h": row["e2e_mean_s"] / 3600.0,
                    "e2e_p95_h": row["e2e_p95_s"] / 3600.0,
                    "wait_mean_h": row["wait_mean_s"] / 3600.0,
                    "elapsed_h": row["elapsed_s"] / 3600.0,
                })
        print(f"  FDS mode {mode} done ({len(rows)} rows)", flush=True)
    return rows


def run_ped_only(loads) -> list[dict]:
    sim.BASE_LAMBDA["fds"] = 1e-15
    sim.BASE_LAMBDA["ped"] = 4 / 3600.0
    for width in PED_FIXED_WIDTHS:
        sim.POLICIES[f"w{width}"] = dict(order="fcfs", fixed={"fds": (2, 32), "ped": width})
    rows: list[dict] = []
    policies = [f"w{width}" for width in PED_FIXED_WIDTHS] + ["dyn", "edf"]
    for slo in PED_SLOS:
        sim.DEADLINE_S["ped"] = slo
        sim.DEADLINE_S["fds"] = 48 * 3600.0
        for name in policies:
            for loadx in loads:
                for seed in sim.SEEDS:
                    report = sim.simulate_queue_policy(name, loadx, seed)
                    row = next(r for r in report if r["cls"] == "ped")
                    rows.append({
                        "policy": name,
                        "ped_deadline_s": slo,
                        "total_cores": sim.TOTAL_CORES,
                        "loadx": loadx,
                        "seed": seed,
                        "mean_width": row["mean_width"],
                        "arrived": row["arrived"],
                        "completed": row["completed"],
                        "qos_frac": row["qos_frac"],
                        "qos_count": row["qos_count"],
                        "e2e_mean_s": row["e2e_mean_s"],
                        "e2e_p95_s": row["e2e_p95_s"],
                        "wait_mean_s": row["wait_mean_s"],
                        "throughput_per_h": row["throughput_per_h"],
                        "util": row["util_cluster"],
                        "elapsed_s": row["elapsed_s"],
                    })
            print(f"  PED {name} @ SLO {slo:g}s done ({len(rows)} rows)", flush=True)
    return rows


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {path} ({len(rows)} rows)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cores", type=int, default=64)
    parser.add_argument("--loads", choices=("base", "wide"), default="base")
    parser.add_argument("--suffix", default="", help="appended before .csv")
    args = parser.parse_args()

    sim.TOTAL_CORES = args.cores
    if args.loads == "wide":
        fds_loads, ped_loads = wide_ladders(args.cores)
    else:
        fds_loads, ped_loads = FDS_LOADS_BASE, PED_LOADS_BASE

    start = time.time()
    print(f"cores={args.cores} loads={args.loads} suffix={args.suffix!r}", flush=True)
    fds_rows = run_fds_only(fds_loads)
    write_csv(OUT_DIR / f"split_fds_utilization{args.suffix}.csv", fds_rows)
    ped_rows = run_ped_only(ped_loads)
    write_csv(OUT_DIR / f"split_ped_slo{args.suffix}.csv", ped_rows)
    print(f"total {time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
