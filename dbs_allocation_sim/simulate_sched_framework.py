#!/usr/bin/env python3
"""Run the report's scheduling experiments on the self-contained framework.

Sections (independent processes, each flushing after every load so a long
ladder survives a timeout):

    a   FDS unique-class experiment: pack/cheap over the FDS load ladder
        plus all 9 fixed modes at the top load (heterogeneous deadlines).
    b   PED SLO 600 s: dyn / R1 / R6 over the wide PED ladder.
    c   PED SLO 900 s on/off bursts: fixed widths + dyn + R1/R6, constant
        and burst phases.
    env Static-width envelope at 600 s (every measured width at every
        load), used as the (b) comparison baseline.
    all a+b+c in one process (envelope excluded), one merged CSV.
    merge Re-join the per-section part files into the merged CSV.

Writes sched_gain{suffix}.csv (or sched_gain{suffix}_{section}.csv per
section).  The default suffix ``_repro`` keeps the previous DBS-era
results (sched_gain.csv / _128 / _1024) untouched for side-by-side
verification.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import sched_framework as fw

OUT_DIR = Path(__file__).resolve().parent


def run_a(cores: int, fds_loads, flush=None) -> list[dict]:
    fw.BASE_LAMBDA["fds"] = 1 / (40 * 3600.0)
    fw.BASE_LAMBDA["ped"] = 1e-15
    rows: list[dict] = []
    pack = fw.BestFitScheduler()
    cheap = fw.MinCoreScheduler()
    for loadx in fds_loads:
        for seed in fw.SEEDS:
            for label, sched in (("pack", pack), ("cheap", cheap)):
                jobs = fw.jobs_fds_hetero(loadx, seed)
                fw.simulate(jobs, sched, seed)
                rows.append(fw.report(jobs, loadx, seed, label, "fds_hetero"))
        print(f"  [a] {cores}c load {loadx:g}x done", flush=True)
        if flush:
            flush(rows)
    top = max(fds_loads)
    for mode in sorted(fw.FDS_MODES):
        label = f"static_{mode[0]}_{mode[1]}"
        sched = fw.FixedModeScheduler(mode, "fds")
        for seed in fw.SEEDS:
            jobs = fw.jobs_fds_hetero(top, seed)
            fw.simulate(jobs, sched, seed)
            rows.append(fw.report(jobs, top, seed, label, "fds_hetero"))
    print(f"  [a] {cores}c static modes at {top:g}x done", flush=True)
    if flush:
        flush(rows)
    return rows


def run_b(cores: int, ped_loads, flush=None) -> list[dict]:
    fw.BASE_LAMBDA["fds"] = 1e-15
    fw.BASE_LAMBDA["ped"] = 4 / 3600.0
    fw.DEADLINE_S["ped"] = 600.0
    loads = tuple(L for L in ped_loads if L <= fw.B600_TOP.get(cores, 8.0))
    rows: list[dict] = []
    policies = (
        ("dyn_rerun", fw.DynWidthScheduler("dyn_rerun")),
        ("R1", fw.R1Scheduler()),
        ("R6", fw.R6Scheduler()),
    )
    for loadx in loads:
        for seed in fw.SEEDS:
            for label, sched in policies:
                jobs = fw.jobs_ped(loadx, seed)
                fw.simulate(jobs, sched, seed)
                rows.append(fw.report(jobs, loadx, seed, label, "ped600",
                                      {"ped_deadline_s": 600.0}))
        print(f"  [b] {cores}c load {loadx:g}x done", flush=True)
        if flush:
            flush(rows)
    return rows


def run_c(cores: int, loads, flush=None) -> list[dict]:
    fw.BASE_LAMBDA["fds"] = 1e-15
    fw.BASE_LAMBDA["ped"] = 4 / 3600.0
    fw.DEADLINE_S["ped"] = 900.0
    pol_list = [
        (f"w{w}", fw.FixedModeScheduler(w, "ped")) for w in fw.PED_FIXED_WIDTHS
    ]
    pol_list += [("dyn", fw.DynWidthScheduler("dyn")),
                 ("R1", fw.R1Scheduler()),
                 ("R6", fw.R6Scheduler())]
    rows: list[dict] = []
    new_rules = [p for p in pol_list if p[0] in ("R1", "R6")]
    for phase, gen, policies in (("constant", fw.jobs_ped, new_rules),
                                 ("burst", fw.jobs_ped_burst, pol_list)):
        for loadx in loads:
            for seed in fw.SEEDS:
                for label, sched in policies:
                    jobs = gen(loadx, seed)
                    fw.simulate(jobs, sched, seed)
                    rows.append(fw.report(jobs, loadx, seed, label, "ped900_burst",
                                          {"ped_deadline_s": 900.0,
                                           "burst_phase": phase}))
            print(f"  [c] {cores}c {phase} load {loadx:g}x done", flush=True)
            if flush:
                flush(rows)
    return rows


def run_env(cores: int, ped_loads, flush=None) -> list[dict]:
    """Static-width envelope at 600 s: every measured width, every load.

    Uses the split-objective arrival stream so the envelope is directly
    comparable to split_ped_slo*.csv (same RNG order).
    """
    fw.TOTAL_CORES = cores
    fw.BASE_LAMBDA["fds"] = 1e-15
    fw.BASE_LAMBDA["ped"] = 4 / 3600.0
    fw.DEADLINE_S["ped"] = 600.0
    loads = tuple(L for L in ped_loads if L <= fw.B600_TOP.get(cores, 8.0))
    rows: list[dict] = []
    for loadx in loads:
        for seed in fw.SEEDS:
            for w in fw.PED_FIXED_WIDTHS:
                jobs = fw.jobs_ped_solo(loadx, seed)
                fw.simulate(jobs, fw.FixedModeScheduler(w, "ped"), seed)
                rows.append(fw.report(jobs, loadx, seed, f"w{w}", "ped600_env",
                                      {"ped_deadline_s": 600.0}))
        print(f"  [env] {cores}c load {loadx:g}x done", flush=True)
        if flush:
            flush(rows)
    return rows


def merge_parts(suffix: str) -> None:
    rows: list[dict] = []
    for section in ("a", "b", "c"):
        part = OUT_DIR / f"sched_gain{suffix}_{section}.csv"
        if not part.exists():
            raise SystemExit(f"missing part file {part}")
        import csv
        with part.open() as handle:
            rows.extend(csv.DictReader(handle))
    fw.write_rows(OUT_DIR / f"sched_gain{suffix}.csv", rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cores", type=int, default=64)
    parser.add_argument("--suffix", default="_repro")
    parser.add_argument("--section",
                        choices=("a", "b", "c", "env", "all", "merge"),
                        default="all")
    args = parser.parse_args()

    fw.TOTAL_CORES = args.cores
    fds_loads, ped_loads = fw.wide_ladders(args.cores)
    scale = args.cores / 128.0
    burst_loads = tuple(round(v * scale, 4) for v in fw.BURST_MEAN_LOADS)

    if args.section == "merge":
        merge_parts(args.suffix)
        return

    if args.section == "all":
        out_path = OUT_DIR / f"sched_gain{args.suffix}.csv"
        flush = None
    else:
        out_path = OUT_DIR / f"sched_gain{args.suffix}_{args.section}.csv"
        flush = lambda rows: fw.write_rows(out_path, rows)  # noqa: E731

    start = time.time()
    print(f"cores={args.cores} suffix={args.suffix!r} section={args.section}", flush=True)
    rows: list[dict] = []
    if args.section in ("a", "all"):
        rows.extend(run_a(args.cores, fds_loads, flush))
    if args.section in ("b", "all"):
        rows.extend(run_b(args.cores, ped_loads, flush))
    if args.section in ("c", "all"):
        rows.extend(run_c(args.cores, burst_loads, flush))
    if args.section == "env":
        rows.extend(run_env(args.cores, ped_loads, flush))

    fw.write_rows(out_path, rows)
    print(f"done in {time.time() - start:.0f}s", flush=True)


if __name__ == "__main__":
    main()
