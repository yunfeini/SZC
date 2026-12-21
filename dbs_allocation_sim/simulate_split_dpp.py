#!/usr/bin/env python3
"""DPP on the split objectives: FDS-only V sweep and PED-only baseline.

DPP is a mixed-class scheduler (guaranteed FDS stage with a Lyapunov
drift-plus-penalty gate, then a soft PED stage that is EDF plus the
least-core-second width rule).  The split runs have a single class, so:

- FDS-only: the FDS gate and dynamic mode choice still act, and a sweep of
  the V cost traces a dynamic-mode operating curve on the utilization vs
  latency plane (the fixed modes each pin one point).
- PED-only: the PED stage is the same width rule as "dyn"/"edf" (minus
  strict head-of-line blocking); V enters only the idle FDS gate, so one
  V value suffices.  The 600 s SLO runs only on the low half of the load
  ladder: past capacity the controller's full-backlog scan per event makes
  the row cost explode, and dyn/edf already characterize that regime.
"""

from __future__ import annotations

import argparse
import csv
import time
from pathlib import Path

import simulate_gang_dpp as sim
import simulate_split_objectives as split

OUT_DIR = Path(__file__).resolve().parent
DPP_PED_VCOST = 1e-9
# Last 600 s load point per scale (first five ladder points); beyond this the
# O(backlog) controller scan per event is impractical to simulate.
PED600_TOP = {64: 8.0, 128: 8.0, 256: 16.0, 1024: 64.0}


def run_fds_dpp(loads) -> list[dict]:
    sim.BASE_LAMBDA["fds"] = 1 / (40 * 3600.0)
    sim.BASE_LAMBDA["ped"] = 1e-15
    sim.DEADLINE_S["fds"] = 48 * 3600.0
    total = sim.TOTAL_CORES
    rows: list[dict] = []
    for vname, vcost in sim.DPP_VCOSTS.items():
        for loadx in loads:
            for seed in sim.SEEDS:
                report = sim.simulate_dpp(vname, vcost, loadx, seed)
                row = next(r for r in report if r["cls"] == "fds")
                rows.append({
                    "policy": vname,
                    "vcost": vcost,
                    "total_cores": total,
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
                    "mean_of": row["mean_of"],
                    "mean_fds": row["mean_fds"],
                })
        print(f"  FDS DPP {vname} done ({len(rows)} rows)", flush=True)
    return rows


def run_ped_dpp(loads) -> list[dict]:
    sim.BASE_LAMBDA["fds"] = 1e-15
    sim.BASE_LAMBDA["ped"] = 4 / 3600.0
    top600 = PED600_TOP.get(sim.TOTAL_CORES, loads[0])
    rows: list[dict] = []
    for slo in split.PED_SLOS:
        sim.DEADLINE_S["ped"] = slo
        sim.DEADLINE_S["fds"] = 48 * 3600.0
        use_loads = [ld for ld in loads if ld <= top600] if slo == 600.0 else list(loads)
        for loadx in use_loads:
            for seed in sim.SEEDS:
                report = sim.simulate_dpp("dpp", DPP_PED_VCOST, loadx, seed)
                row = next(r for r in report if r["cls"] == "ped")
                rows.append({
                    "policy": "dpp",
                    "vcost": DPP_PED_VCOST,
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
        print(f"  PED DPP @ SLO {slo:g}s done ({len(rows)} rows)", flush=True)
    return rows


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {path} ({len(rows)} rows)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cores", type=int, default=128)
    parser.add_argument("--loads", choices=("base", "wide"), default="wide")
    parser.add_argument("--suffix", default="_128")
    args = parser.parse_args()

    sim.TOTAL_CORES = args.cores
    if args.loads == "wide":
        fds_loads, ped_loads = split.wide_ladders(args.cores)
    else:
        fds_loads, ped_loads = split.FDS_LOADS_BASE, split.PED_LOADS_BASE

    start = time.time()
    print(f"cores={args.cores} loads={args.loads} suffix={args.suffix!r} (DPP)", flush=True)
    write_csv(OUT_DIR / f"split_fds_dpp{args.suffix}.csv", run_fds_dpp(fds_loads))
    write_csv(OUT_DIR / f"split_ped_dpp{args.suffix}.csv", run_ped_dpp(ped_loads))
    print(f"total {time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
