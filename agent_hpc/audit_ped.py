"""Matched-stream FCFS width sweep against the archived PED 600 s R6 runs."""
import csv
import heapq
import math
import statistics
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "dbs_allocation_sim"
sys.path.insert(0, str(OLD))
import sched_framework as fw


def static_rate(arrivals, durations, servers):
    # Equal widths reduce FCFS to floor(C/w) identical servers, no polling needed.
    free = [0.0] * servers
    hits = 0
    for arrival, duration in zip(arrivals, durations):
        end = max(free[0], arrival) + duration
        heapq.heapreplace(free, end)
        hits += end - arrival <= fw.DEADLINE_S["ped"]
    return hits / len(arrivals)


def main():
    summary, samples = [], []
    for cores, suffix in [(64, ""), (128, "_128"), (1024, "_1024")]:
        fw.TOTAL_CORES = cores
        with (OLD / f"sched_gain_repro{suffix}.csv").open() as f:
            archive = {(float(r["loadx"]), int(r["seed"])): r for r in csv.DictReader(f)
                       if r["exp"] == "ped600" and r["policy"] == "R6"}
        assert archive
        for load in sorted({key[0] for key in archive}):
            scores = {w: [] for w in fw.PED_TABLE}
            r6 = []
            for seed in fw.SEEDS:
                ref = archive[load, seed]
                jobs = fw.jobs_ped(load, seed)
                assert len(jobs) == int(ref["arrived"]) == int(ref["completed"])
                r6.append(float(ref["qos_own"]))
                arrivals = [j.arrival for j in jobs]
                jitter = np.random.default_rng(seed).lognormal(0, fw.JITTER_SIGMA["ped"], len(jobs))
                for w, wall in fw.PED_TABLE.items():
                    score = static_rate(arrivals, (wall * jitter).tolist(), cores // w)
                    scores[w].append(score)
                    samples.append(dict(cores=cores, load=load, seed=seed, width=w, static=score))
                    if cores == 64 and seed == 0 and load in (1, 8) and w in (4, 15, 48):
                        test = fw.simulate(fw.jobs_ped(load, seed), fw.FixedModeScheduler(w, "ped"), seed)
                        assert all(j.completion >= 0 for j in test)
                        assert score == sum(j.completion <= j.deadline for j in test) / len(test)
            means = {w: statistics.mean(s) for w, s in scores.items()}
            old = max(fw.PED_FIXED_WIDTHS, key=means.get)
            best = max(means, key=means.get)
            diffs = [100*(a-b) for a, b in zip(r6, scores[best])]
            row = dict(cores=cores, load=load, old6_w=old, old6=means[old], best48_w=best,
                       best48=means[best], R6=statistics.mean(r6), gap_pp=statistics.mean(diffs),
                       paired_se_pp=statistics.stdev(diffs)/math.sqrt(len(diffs)))
            summary.append(row)
            print(*(round(v, 5) for v in row.values()), flush=True)
        # Choose one width per cluster size, weighting each load point equally.
        points = [r for r in summary if r["cores"] == cores]
        fixed = {w: statistics.mean(r["static"] for r in samples
                                    if r["cores"] == cores and r["width"] == w)
                 for w in fw.PED_TABLE}
        best_fixed = max(fixed, key=fixed.get)
        print("Equal-load mean", cores, best_fixed, fixed[best_fixed],
              statistics.mean(r["R6"] for r in points), flush=True)
    for name, rows in [("ped_audit.csv", summary), ("ped_static_seeds.csv", samples)]:
        with (HERE / name).open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
