#!/usr/bin/env python3
"""Scheduling-gain experiments on the fixed measured matrices (a/b/c).

The split-objective sweeps fix one static mode/width per deployment and
therefore measure the *configuration* ceiling.  These experiments hold the
very same measured matrices (fds2foam_schedule.csv / pedestrian_schedule
.csv, loaded by simulate_gang_dpp) fixed and only change the *decision rule*,
to show where scheduling -- not configuration -- is the source of the gain.

a) FDS heterogeneous deadlines (24/48/72 h, 1/3 each) at every wide load,
   plus all 9 static modes at the top load.  Fixed modes never read the
   deadline, but under the hetero workload their FCFS queue does drop the
   tight jobs, so the comparison is on two axes: cluster utilization and
   own-deadline attainment.  Online rules:
     cheap -- EDF scan, least core-seconds among slack-feasible modes (the
              rule DPP's doomed path uses);
     pack  -- EDF scan, slack-feasible modes only, best-fit packing
              (minimise free % cores, prefer wide on ties).
b) PED 600 s with two SLO-aware width rules over the same measured ladder
   (walls: w15~592 s ... w48=540 s, w32=559 s, w16=586 s):
     R1 -- any feasible width => fastest (maximise P(jitter fits slack));
           infeasible => least core-seconds (max concurrency).
     R6 -- R1 with cap=free on an idle node, cap=free/2 when half the node
           is free and the job has not queued; otherwise the dyn rule
           (feasible => least core-seconds, else least core-seconds
           overall).  Static sheets are reused from split_ped_slo*.csv.
c) PED 900 s under on/off bursts (16 h period, 50% duty, mean load fixed):
   constant and burst phases are both rerun with every fixed width plus
   dyn and R6, so the burst penalty and its recovery are measured in one
   loop.

All simulators share the gang event loop of simulate_gang_dpp.simulate_dpp
(60 s control ticks + an event on every arrival/completion).  Static
policies keep the published strict head-of-line FCFS rule; the new rules
scan the pending queue (skip jobs that cannot start), which is itself part
of the scheduling method.  The pending queue is kept as an ordered heap
(floating deadline order, ties by arrival), so neither strict-HOL groups
nor overload backlogs pay a full re-sort per event; a scan blocks further
attempts at the same free-core level until a completion changes it (the
free<min-width fast path covers the rest).  The controller walks the heap
head, starts what fits, and examines at most SCAN_CAP live jobs per
invocation.  `--section a|b|c` runs one experiment family and flushes the
CSV after every load, so long ladders survive a timeout; the sections are
independent processes that can run in parallel.  Writes
sched_gain{suffix}.csv (or sched_gain{suffix}_{section}.csv per section).
"""

from __future__ import annotations

import argparse
import bisect
import csv
import heapq
import time
from pathlib import Path

import numpy as np

import simulate_gang_dpp as g
import simulate_split_objectives as split

OUT_DIR = Path(__file__).resolve().parent
BURST_PERIOD_H = 16.0
BURST_DUTY = 0.5
BURST_MEAN_LOADS = (2.0, 4.0, 8.0)  # scaled by cores/128
# 600 s runs beyond these caps collapse to a flat ~0.02 line (see the split
# sweeps); the caps keep the pending queues -- and the scans -- small.
B600_TOP = {64: 8.0, 128: 16.0, 256: 32.0, 1024: 96.0}
SCAN_CAP = 200

_W = sorted(g.PED_TABLE)
_T = {w: g.PED_TABLE[w] for w in _W}
_BY_T = sorted((_T[w], w) for w in _W)
_PREFIX_MINCS = []
_best = None
for _t, _w in _BY_T:
    if _best is None or _w * _T[_w] < _best[0]:
        _best = (_w * _T[_w], _w)
    _PREFIX_MINCS.append(_best[1])
_MINCS_ALL = min(_W, key=lambda w: w * _T[w])
_BY_CAP = {
    cap: sorted((_T[w], w) for w in _W if w <= cap) for cap in range(1, 49)
}
_MINCS_CAP = {
    cap: min((w for w in _W if w <= cap), key=lambda w: w * _T[w], default=None)
    for cap in range(1, 49)
}
_T_SORTED = [t for t, _ in _BY_T]
_MIN_T = _T_SORTED[0]


def dyn_width(slack: float) -> int:
    i = bisect.bisect_right(_T_SORTED, slack)
    return _PREFIX_MINCS[i - 1] if i > 0 else _MINCS_ALL


def fast_width(slack: float, cap: int):
    """Fastest slack-feasible width not wider than cap; None => wait."""
    cap = max(1, min(cap, 48))
    if slack < _MIN_T:  # doomed: max concurrency instead
        return _MINCS_CAP[cap]
    for t, w in _BY_CAP[cap]:
        if t <= slack:
            return w
    return None


# ------------------------------------------------------------------ arrivals
def jobs_fds_hetero(loadx: float, seed: int, deadline_h=(24.0, 48.0, 72.0)):
    rng = np.random.default_rng(seed)
    lam = g.BASE_LAMBDA["fds"] * loadx
    jobs: list[g.Job] = []
    seq = 0
    when = float(rng.exponential(1.0 / lam))
    while when <= g.HORIZON_S:
        seq += 1
        span = float(rng.choice(deadline_h)) * 3600.0
        jobs.append(g.Job(seq=seq, typ="fds", arrival=when, deadline=when + span))
        when += float(rng.exponential(1.0 / lam))
    return jobs


def jobs_ped(loadx: float, seed: int) -> list[g.Job]:
    rng = np.random.default_rng(seed)
    lam = g.BASE_LAMBDA["ped"] * loadx
    jobs: list[g.Job] = []
    seq = 0
    when = float(rng.exponential(1.0 / lam))
    while when <= g.HORIZON_S:
        seq += 1
        jobs.append(g.Job(seq=seq, typ="ped", arrival=when,
                          deadline=when + g.DEADLINE_S["ped"]))
        when += float(rng.exponential(1.0 / lam))
    return jobs


def jobs_ped_burst(loadx: float, seed: int) -> list[g.Job]:
    """On/off NHPP via thinning: same mean rate as jobs_ped(loadx)."""
    rng = np.random.default_rng(seed)
    period = BURST_PERIOD_H * 3600.0
    on = BURST_DUTY * period
    lam_max = g.BASE_LAMBDA["ped"] * loadx / BURST_DUTY
    jobs: list[g.Job] = []
    seq = 0
    when = 0.0
    while True:
        when += float(rng.exponential(1.0 / lam_max))
        if when > g.HORIZON_S:
            break
        if (when % period) >= on:
            continue
        seq += 1
        jobs.append(g.Job(seq=seq, typ="ped", arrival=when,
                          deadline=when + g.DEADLINE_S["ped"]))
    return jobs


# ------------------------------------------------------------------- pickers
def pick_fixed(mode_or_width, typ):
    def pick(job, now, free, npend):
        if typ == "fds":
            return mode_or_width, int(g.FDS_MODES[mode_or_width]["cores"])
        return mode_or_width, int(mode_or_width)
    return pick


def pick_ped_dyn(job, now, free, npend):
    width = dyn_width(job.deadline - now)
    return width, width


def pick_fds_cheap(job, now, free, npend):
    slack = job.deadline - now
    feasible = [m for m in g.FDS_MODES if g.FDS_MODES[m]["wall"] <= slack]
    mode = g._fds_cheapest(feasible if feasible else list(g.FDS_MODES))
    return mode, int(g.FDS_MODES[mode]["cores"])


def pick_fds_pack(job, now, free, npend):
    slack = job.deadline - now
    feasible = [m for m in g.FDS_MODES if g.FDS_MODES[m]["wall"] <= slack]
    if feasible:
        pool = [m for m in feasible if g.FDS_MODES[m]["cores"] <= free]
        key = lambda m: (free % g.FDS_MODES[m]["cores"], -g.FDS_MODES[m]["cores"])
    else:  # doomed: still fill the node, but prefer the fastest fitting mode
        pool = [m for m in g.FDS_MODES if g.FDS_MODES[m]["cores"] <= free]
        key = lambda m: (free % g.FDS_MODES[m]["cores"], g.FDS_MODES[m]["wall"])
    if not pool:
        return None
    mode = min(pool, key=key)
    return mode, int(g.FDS_MODES[mode]["cores"])


def pick_ped_r1(job, now, free, npend):
    width = fast_width(job.deadline - now, free)
    return None if width is None else (width, width)


def pick_ped_r6(job, now, free, npend):
    # The SLO-max width is only safe while the node is idle or the job has
    # not queued yet; under any backlog the dyn rule (concurrency first)
    # keeps the completion rate -- and with it the attainment rate -- up.
    span = job.deadline - job.arrival
    fresh = (job.deadline - now) >= span - g.CONTROL_PERIOD_S
    if free == g.TOTAL_CORES:
        width = fast_width(job.deadline - now, free)
    elif 2 * free >= g.TOTAL_CORES and fresh:
        width = fast_width(job.deadline - now, free // 2)
    else:
        width = dyn_width(job.deadline - now)
    return None if width is None or width > free else (width, width)


# ---------------------------------------------------------------- simulation
def simulate(jobs: list[g.Job], pick, order: str, hol: bool, seed: int) -> list[g.Job]:
    rng = np.random.default_rng(seed)
    events: list[tuple] = []
    counter = [0]

    def push(when, kind, job):
        counter[0] += 1
        heapq.heappush(events, (when, kind, counter[0], job))

    for job in jobs:
        push(job.arrival, 0, job)

    scan_heap: list[tuple] = []
    free = g.TOTAL_CORES
    now = 0.0
    min_free = 10 if jobs and jobs[0].typ == "fds" else 1
    blocked_free = [None]

    def start(job, mode, width):
        nonlocal free
        job.mode = mode
        job.width = width
        job.start = now
        base = g.FDS_MODES[mode]["wall"] if job.typ == "fds" else g.PED_TABLE[mode]
        job.service = base * float(rng.lognormal(0.0, g.JITTER_SIGMA[job.typ]))
        job.completion = now + job.service
        free -= width
        push(job.completion, 1, job)

    def order_key(job):
        return (job.deadline, job.seq) if order == "edf" else (job.seq,)

    def controller():
        nonlocal free
        if free < min_free or not scan_heap:
            return
        blk = blocked_free[0]
        if blk is not None and free <= blk:
            return
        blocked_free[0] = None
        if hol:
            while scan_heap:
                while scan_heap and scan_heap[0][2].start >= 0:
                    heapq.heappop(scan_heap)
                if not scan_heap:
                    break
                job = scan_heap[0][2]
                picked = pick(job, now, free, 1)
                if picked is None or picked[1] > free:
                    blocked_free[0] = free
                    return
                heapq.heappop(scan_heap)
                start(job, *picked)
                if free < min_free:
                    return
            blocked_free[0] = None
        else:
            started = 0
            checked = 0
            defer = []
            while scan_heap and checked < SCAN_CAP:
                if scan_heap[0][2].start >= 0:
                    heapq.heappop(scan_heap)
                    continue
                checked += 1
                key, _, job = heapq.heappop(scan_heap)
                picked = pick(job, now, free, checked)
                if picked is None or picked[1] > free:
                    defer.append((key, job.seq, job))
                    continue
                start(job, *picked)
                started += 1
                if free < min_free:
                    break
            for item in defer:
                heapq.heappush(scan_heap, item)
            blocked_free[0] = None if started else free

    next_tick = 0.0
    while events:
        if events[0][0] > next_tick:
            now = next_tick
            controller()
            next_tick += g.CONTROL_PERIOD_S
            continue
        now, kind, _, job = heapq.heappop(events)
        if kind == 0:
            heapq.heappush(scan_heap, (order_key(job), job.seq, job))
            controller()
        else:
            free += job.width
            controller()
    return jobs


def report(jobs, loadx, seed, label, exp, extra=None) -> dict:
    finished = [j for j in jobs if j.completion >= 0]
    completions = [j.completion for j in finished]
    elapsed = max(g.HORIZON_S, max(completions, default=g.HORIZON_S))
    busy = float(sum(j.width * j.service for j in finished))
    e2e = [j.completion - j.arrival for j in finished]
    qos_own = (
        float(np.mean([j.completion - j.arrival <= j.deadline - j.arrival
                       for j in finished])) if finished else float("nan")
    )
    row = {
        "exp": exp,
        "policy": label,
        "total_cores": g.TOTAL_CORES,
        "loadx": loadx,
        "seed": seed,
        "arrived": len(jobs),
        "completed": len(finished),
        "util": busy / (g.TOTAL_CORES * elapsed),
        "throughput_per_h": len(finished) / elapsed * 3600.0,
        "e2e_mean_s": float(np.mean(e2e)) if e2e else float("nan"),
        "e2e_p95_s": float(np.percentile(e2e, 95)) if e2e else float("nan"),
        "qos_own": qos_own,
        "mean_width": float(np.mean([j.width for j in finished])) if finished else float("nan"),
        "mean_of": float(np.mean([j.mode[0] for j in finished
                                  if isinstance(j.mode, tuple)])) if finished else float("nan"),
        "mean_fds": float(np.mean([j.mode[1] for j in finished
                                   if isinstance(j.mode, tuple)])) if finished else float("nan"),
        "elapsed_h": elapsed / 3600.0,
    }
    if extra:
        row.update(extra)
    return row


def write_rows(path: Path, rows: list[dict]) -> None:
    all_keys: list[str] = []
    for row in rows:
        for key in row:
            if key not in all_keys:
                all_keys.append(key)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=all_keys, restval="")
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {path} ({len(rows)} rows)", flush=True)


# ------------------------------------------------------------------ sections
def run_a(cores: int, fds_loads, flush=None) -> list[dict]:
    g.BASE_LAMBDA["fds"] = 1 / (40 * 3600.0)
    g.BASE_LAMBDA["ped"] = 1e-15
    rows: list[dict] = []
    for loadx in fds_loads:
        for seed in g.SEEDS:
            for label, pick in (("pack", pick_fds_pack), ("cheap", pick_fds_cheap)):
                jobs = jobs_fds_hetero(loadx, seed)
                simulate(jobs, pick, order="edf", hol=False, seed=seed)
                rows.append(report(jobs, loadx, seed, label, "fds_hetero"))
        print(f"  [a] {cores}c load {loadx:g}x done", flush=True)
        if flush:
            flush(rows)
    top = max(fds_loads)
    for mode in sorted(g.FDS_MODES):
        label = f"static_{mode[0]}_{mode[1]}"
        for seed in g.SEEDS:
            jobs = jobs_fds_hetero(top, seed)
            simulate(jobs, pick_fixed(mode, "fds"), order="fcfs", hol=True, seed=seed)
            rows.append(report(jobs, top, seed, label, "fds_hetero"))
    print(f"  [a] {cores}c static modes at {top:g}x done", flush=True)
    if flush:
        flush(rows)
    return rows


def run_b(cores: int, ped_loads, flush=None) -> list[dict]:
    g.BASE_LAMBDA["fds"] = 1e-15
    g.BASE_LAMBDA["ped"] = 4 / 3600.0
    g.DEADLINE_S["ped"] = 600.0
    loads = tuple(L for L in ped_loads if L <= B600_TOP.get(cores, 8.0))
    rows: list[dict] = []
    policies = (
        ("dyn_rerun", pick_ped_dyn, "edf", True),
        ("R1", pick_ped_r1, "edf", False),
        ("R6", pick_ped_r6, "edf", False),
    )
    for loadx in loads:
        for seed in g.SEEDS:
            for label, pick, order, hol in policies:
                jobs = jobs_ped(loadx, seed)
                simulate(jobs, pick, order=order, hol=hol, seed=seed)
                rows.append(report(jobs, loadx, seed, label, "ped600",
                                   {"ped_deadline_s": 600.0}))
        print(f"  [b] {cores}c load {loadx:g}x done", flush=True)
        if flush:
            flush(rows)
    return rows


def run_c(cores: int, loads, flush=None) -> list[dict]:
    g.BASE_LAMBDA["fds"] = 1e-15
    g.BASE_LAMBDA["ped"] = 4 / 3600.0
    g.DEADLINE_S["ped"] = 900.0
    pol_list = [(f"w{w}", pick_fixed(w, "ped"), "fcfs", True)
                for w in split.PED_FIXED_WIDTHS]
    pol_list += [("dyn", pick_ped_dyn, "edf", True),
                 ("R1", pick_ped_r1, "edf", False),
                 ("R6", pick_ped_r6, "edf", False)]
    rows: list[dict] = []
    new_rules = [p for p in pol_list if p[0] in ("R1", "R6")]
    for phase, gen, policies in (("constant", jobs_ped, new_rules),
                                 ("burst", jobs_ped_burst, pol_list)):
        for loadx in loads:
            for seed in g.SEEDS:
                for label, pick, order, hol in policies:
                    jobs = gen(loadx, seed)
                    simulate(jobs, pick, order=order, hol=hol, seed=seed)
                    rows.append(report(jobs, loadx, seed, label, "ped900_burst",
                                       {"ped_deadline_s": 900.0, "burst_phase": phase}))
            print(f"  [c] {cores}c {phase} load {loadx:g}x done", flush=True)
            if flush:
                flush(rows)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cores", type=int, default=64)
    parser.add_argument("--suffix", default="")
    parser.add_argument("--section", choices=("a", "b", "c", "all"), default="all")
    args = parser.parse_args()

    g.TOTAL_CORES = args.cores
    fds_loads, ped_loads = split.wide_ladders(args.cores)
    scale = args.cores / 128.0
    burst_loads = tuple(round(v * scale, 4) for v in BURST_MEAN_LOADS)

    if args.section == "all":
        out_path = OUT_DIR / f"sched_gain{args.suffix}.csv"
        flush = None
    else:
        out_path = OUT_DIR / f"sched_gain{args.suffix}_{args.section}.csv"
        flush = lambda rows: write_rows(out_path, rows)  # noqa: E731

    start = time.time()
    print(f"cores={args.cores} suffix={args.suffix!r} section={args.section}", flush=True)
    rows: list[dict] = []
    if args.section in ("a", "all"):
        rows.extend(run_a(args.cores, fds_loads, flush))
    if args.section in ("b", "all"):
        rows.extend(run_b(args.cores, ped_loads, flush))
    if args.section in ("c", "all"):
        rows.extend(run_c(args.cores, burst_loads, flush))

    write_rows(out_path, rows)
    print(f"done in {time.time() - start:.0f}s", flush=True)


if __name__ == "__main__":
    main()
