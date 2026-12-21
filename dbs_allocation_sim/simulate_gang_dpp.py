#!/usr/bin/env python3
"""True Lyapunov drift-plus-penalty (DPP) scheduler on the gang layer,
compared against the fixed / heuristic baselines of simulate_gang_mixed.py.

DBS source is untouched (only dbs.types.Request + dbs.sim.metrics are reused).

Resource model (all cases measured in this workspace):

  FDS coupling jobs choose a 2-D mode m = (n_OF, n_FDS) from the full
  3x3 measured matrix (fds2foam_schedule.csv, dirs fds_{OF}_{FDS}), booked
  cores c(m) = n_OF + n_FDS + 1 (the +1 is the coupling driver seen in the
  Slurm cpus-per-task = OF + FDS + 1).  Wall time is the measured 120-window
  projection; runs that ended early (timeout / numerical instability) use
  the by-window projected value already stored in the CSV.

  PED jobs choose an integer thread count; the measured ladder is
  1,2,4,8,16,24,32,48 (pedestrian_schedule.csv) and is densified to every
  integer 1..48 by piecewise-linear interpolation in 1/w, matching the
  constant-work tail T(n) ~ a + b/n of the design doc.

DPP realization on the discrete gang model (design doc §10):

  Guaranteed class (FDS): deadline-trajectory virtual queue sampled at every
  control instant t:
      Q_i(t) = max(0, (t - s_i)/(d_i - s_i) - done_i(t))
  A queued job may only start at a fixed 2-D mode (the mode is locked for the
  whole run, §10.6).  At each control instant (every 60 s, plus on every
  arrival/completion) a queued job with queue value Q starts iff

      J(m) = Q / T(m) - V * c(m)  >  0     over deadline-feasible modes
      m*   = argmax_m J(m)

  i.e. the per-epoch LP of §10.3 degenerates to a start-time mode choice priced
  by the virtual-queue pressure Q against the per-core cost V.  Bigger V =>
  longer tolerated backlog (O(V) delay) and cheaper modes (O(1/V) cost).

  Soft class (PED): concave utility with marginal value >> V, so the gate never
  binds; soft jobs simply fill the capacity the Guaranteed stage left over,
  earliest-deadline-first, at the least core-second feasible width.
  Doomed jobs (slack < min service time) are started at the least core-second
  width when capacity is free ("miss the deadline, don't waste the node").
"""

from __future__ import annotations

import argparse
import csv
import heapq
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DBS_SRC = "/data4/nyf/workspace/DBS/src"
if DBS_SRC not in sys.path:
    sys.path.insert(0, DBS_SRC)

from dbs.sim.metrics import summarize_requests  # noqa: E402
from dbs.types import Request  # noqa: E402

ROOT = Path("/data4/nyf/workspace/SZC")
OUT_DIR = ROOT / "dbs_allocation_sim"
TOTAL_CORES = 64
HORIZON_S = 480 * 3600.0
SEEDS = range(5)
LOAD_FACTORS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
BASE_LAMBDA = {"fds": 1 / (40 * 3600.0), "ped": 4 / 3600.0}
DEADLINE_S = {"fds": 48 * 3600.0, "ped": 600.0}
JITTER_SIGMA = {"fds": 0.03, "ped": 0.10}
CONTROL_PERIOD_S = 60.0

FDS_CSV = ROOT / "schedule_plots" / "fds2foam_schedule.csv"
PED_CSV = ROOT / "schedule_plots" / "pedestrian_schedule.csv"


def _load_fds_modes() -> dict[tuple[int, int], dict]:
    """(n_OF, n_FDS) -> {cores, wall_s}; all 9 measured matrix entries."""
    modes: dict[tuple[int, int], dict] = {}
    with FDS_CSV.open() as handle:
        for row in csv.DictReader(handle):
            of_ranks = int(row["of_ranks"])
            fds_ranks = int(row["fds_ranks"])
            modes[(of_ranks, fds_ranks)] = {
                "cores": of_ranks + fds_ranks + 1,
                "wall": float(row["wall_projected_120_s"]),
                "passed": row["passed"] == "True",
            }
    return modes


def _load_ped_table() -> dict[int, float]:
    """Measured anchors densified to every integer width in the measured range.

    Interpolation is linear in 1/w between neighbouring anchors (the measured
    points all lie on the saturating T(n) ~ a + b/n family), so the anchor
    widths keep their exact measured wall times.
    """
    anchors: dict[int, float] = {}
    with PED_CSV.open() as handle:
        for row in csv.DictReader(handle):
            anchors[int(row["cores"])] = float(row["wall_mean_s"])
    measured = sorted(anchors)
    inv_w = np.array([1.0 / w for w in reversed(measured)])
    walls = np.array([anchors[w] for w in reversed(measured)])
    return {
        w: float(np.interp(1.0 / w, inv_w, walls))
        for w in range(measured[0], measured[-1] + 1)
    }


FDS_MODES = _load_fds_modes()
PED_TABLE = _load_ped_table()

# baseline policies replicated from simulate_gang_mixed.py ("dpp" there was an
# EDF+width heuristic, so it is renamed "edf" here; the real DPP follows).
# Fixed FDS widths are 2-D modes (n_OF, n_FDS): widest / narrowest / moderate.
POLICIES = {
    "max": dict(order="fcfs", fixed={"fds": (4, 32), "ped": 48}),
    "min": dict(order="fcfs", fixed={"fds": (1, 8), "ped": 1}),
    "adaptive": dict(order="fcfs", fixed={"fds": (1, 16), "ped": 16}),
    "dyn": dict(order="fcfs", fixed=None),
    "edf": dict(order="edf", fixed=None),
}
DPP_VCOSTS = {
    "dpp_v05": 5e-10,
    "dpp_v1": 1e-9,
    "dpp_v2": 2e-9,
    "dpp_v4": 4e-9,
    "dpp_v8": 8e-9,
    "dpp_v16": 1.6e-8,
    "dpp_v32": 3.2e-8,
    "dpp_v64": 6.4e-8,
    "dpp_v100": 1e-7,
}


@dataclass(slots=True)
class Job:
    seq: int
    typ: str
    arrival: float
    deadline: float
    mode: tuple[int, int] | int = 0
    width: int = 0
    service: float = 0.0
    start: float = -1.0
    completion: float = -1.0


def _make_arrivals(loadx: float, seed: int) -> list[Job]:
    rng = np.random.default_rng(seed)
    jobs: list[Job] = []
    seq = 0
    for typ in ("fds", "ped"):
        lam = BASE_LAMBDA[typ] * loadx
        when = float(rng.exponential(1.0 / lam))
        while when <= HORIZON_S:
            seq += 1
            jobs.append(Job(seq=seq, typ=typ, arrival=when, deadline=when + DEADLINE_S[typ]))
            when += float(rng.exponential(1.0 / lam))
    return jobs


def _report(name: str, loadx: float, seed: int, jobs: list[Job], horizon: float) -> list[dict]:
    completions = [job.completion for job in jobs if job.completion >= 0]
    elapsed = max(horizon, max(completions, default=horizon))
    rows: list[dict] = []
    total_busy = 0.0
    for typ in ("fds", "ped"):
        subset = [job for job in jobs if job.typ == typ]
        finished = [job for job in subset if job.completion >= 0]
        requests = [
            Request(
                id=job.seq,
                arrival=job.arrival,
                work=job.service,
                pred_work=job.service,
                first_dispatch=job.start,
                completion=job.completion,
            )
            for job in finished
        ]
        stats = summarize_requests(
            requests, horizon=horizon, rate=1.0, preemptions=0,
            slo_seconds=(DEADLINE_S[typ],),
        )
        busy = float(sum(job.width * job.service for job in finished))
        total_busy += busy
        if typ == "fds" and finished:
            mean_of = float(np.mean([job.mode[0] for job in finished]))
            mean_fds = float(np.mean([job.mode[1] for job in finished]))
        else:
            mean_of = mean_fds = float("nan")
        rows.append(
            {
                "policy": name,
                "loadx": loadx,
                "seed": seed,
                "cls": typ,
                "arrived": len(subset),
                "completed": int(stats["completed"]),
                "fds_deadline_h": DEADLINE_S["fds"] / 3600.0,
                "ped_deadline_s": DEADLINE_S["ped"],
                "deadline_s": DEADLINE_S[typ],
                "mean_width": float(np.mean([job.width for job in finished])) if finished else float("nan"),
                "mean_of": mean_of,
                "mean_fds": mean_fds,
                "e2e_mean_s": stats["e2e"]["mean"],
                "e2e_p95_s": stats["e2e"]["p95"],
                "wait_mean_s": stats["wait"]["mean"],
                "qos_frac": stats["slo_attainment"][str(DEADLINE_S[typ])],
                "throughput_per_h": stats["throughput_jobs_per_s"] * 3600.0,
                "elapsed_s": elapsed,
                "util_cluster": total_busy / (TOTAL_CORES * elapsed),
                "qos_count": sum(
                    1 for job in finished if job.completion - job.arrival <= DEADLINE_S[typ]
                ),
            }
        )
    return rows


def _fds_feasible(slack: float) -> list[tuple[int, int]]:
    return [m for m in FDS_MODES if FDS_MODES[m]["wall"] <= slack]


def _fds_cheapest(modes: list[tuple[int, int]]) -> tuple[int, int]:
    return min(modes, key=lambda m: FDS_MODES[m]["cores"] * FDS_MODES[m]["wall"])


def _ped_choice(slack: float) -> int:
    feasible = [w for w in sorted(PED_TABLE) if PED_TABLE[w] <= slack]
    if not feasible:
        return min(PED_TABLE, key=lambda w: w * PED_TABLE[w])
    return min(feasible, key=lambda w: w * PED_TABLE[w])


def simulate_queue_policy(name: str, loadx: float, seed: int) -> list[dict]:
    policy = POLICIES[name]
    rng = np.random.default_rng(seed)
    jobs = _make_arrivals(loadx, seed)

    events: list[tuple] = []
    counter = [0]

    def push(when: float, kind: int, job: Job) -> None:
        counter[0] += 1
        heapq.heappush(events, (when, kind, counter[0], job))

    for job in jobs:
        push(job.arrival, 0, job)

    if policy["order"] == "fcfs":
        waiting: deque[Job] = deque()
        waiting_heap: list[tuple] = []
    else:
        waiting = deque()
        waiting_heap = []

    def enqueue(job: Job) -> None:
        if policy["order"] == "fcfs":
            waiting.append(job)
        else:
            heapq.heappush(waiting_heap, (job.deadline, job.seq, job))

    def head() -> Job | None:
        if policy["order"] == "fcfs":
            return waiting[0] if waiting else None
        return waiting_heap[0][2] if waiting_heap else None

    def pop_head() -> Job:
        if policy["order"] == "fcfs":
            return waiting.popleft()
        return heapq.heappop(waiting_heap)[2]

    def choose(job: Job, now: float) -> tuple[tuple[int, int] | int, int]:
        """-> (2-D FDS mode or PED width, booked cores)."""
        if policy["fixed"] is not None:
            mode = policy["fixed"][job.typ]
            if job.typ == "fds":
                return mode, int(FDS_MODES[mode]["cores"])
            return mode, int(mode)
        slack = job.deadline - now
        if job.typ == "fds":
            feasible = _fds_feasible(slack)
            mode = _fds_cheapest(feasible if feasible else list(FDS_MODES))
            return mode, int(FDS_MODES[mode]["cores"])
        width = _ped_choice(slack)
        return width, width

    free = TOTAL_CORES
    now = 0.0

    def dispatch() -> None:
        nonlocal free
        while True:
            job = head()
            if job is None:
                return
            mode, width = choose(job, now)
            if width > free:
                return  # strict head-of-line blocking
            pop_head()
            job.mode = mode
            job.width = width
            job.start = now
            base = FDS_MODES[mode]["wall"] if job.typ == "fds" else PED_TABLE[mode]
            job.service = base * float(rng.lognormal(0.0, JITTER_SIGMA[job.typ]))
            job.completion = now + job.service
            free -= width
            push(job.completion, 1, job)

    while events:
        now, kind, _, job = heapq.heappop(events)
        if kind == 0:
            enqueue(job)
            dispatch()
        else:
            free += job.width
            dispatch()

    return _report(name, loadx, seed, jobs, HORIZON_S)


def simulate_dpp(name: str, vcost: float, loadx: float, seed: int) -> list[dict]:
    rng = np.random.default_rng(seed)
    jobs = _make_arrivals(loadx, seed)

    events: list[tuple] = []
    counter = [0]

    def push(when: float, kind: int, job: Job) -> None:
        counter[0] += 1
        heapq.heappush(events, (when, kind, counter[0], job))

    for job in jobs:
        push(job.arrival, 0, job)

    pending = {"fds": [], "ped": []}
    free = TOTAL_CORES
    now = 0.0

    def start(job: Job, mode: tuple[int, int] | int, width: int) -> None:
        nonlocal free
        job.mode = mode
        job.width = width
        job.start = now
        base = FDS_MODES[mode]["wall"] if job.typ == "fds" else PED_TABLE[mode]
        job.service = base * float(rng.lognormal(0.0, JITTER_SIGMA[job.typ]))
        job.completion = now + job.service
        free -= width
        push(job.completion, 1, job)

    def queue_value(job: Job) -> float:
        """Deadline-trajectory backlog Q_i(t), sampled at now (§10.2)."""
        span = job.deadline - job.arrival
        return max(0.0, (now - job.arrival) / span)

    def controller() -> None:
        nonlocal free
        # ---- Guaranteed stage: DPP gate J(m) = Q/T(m) - V*c(m) on FDS ------
        for job in sorted(pending["fds"], key=queue_value, reverse=True):
            q = queue_value(job)
            slack = job.deadline - now
            feasible = _fds_feasible(slack)
            if feasible:
                mode = max(
                    feasible,
                    key=lambda m: q / FDS_MODES[m]["wall"] - vcost * FDS_MODES[m]["cores"],
                )
                if q / FDS_MODES[mode]["wall"] - vcost * FDS_MODES[mode]["cores"] <= 0.0:
                    continue  # on track: idling is cheaper than running (O(V) delay)
            else:
                mode = _fds_cheapest(list(FDS_MODES))  # doomed-job protection
            width = int(FDS_MODES[mode]["cores"])
            if width <= free:
                pending["fds"].remove(job)
                start(job, mode, width)
        # ---- Soft stage: leftover capacity, EDF, least core-seconds --------
        for job in sorted(pending["ped"], key=lambda j: (j.deadline, j.seq)):
            width = _ped_choice(job.deadline - now)
            if width <= free:
                pending["ped"].remove(job)
                start(job, width, width)

    next_tick = 0.0
    while events:
        if events[0][0] > next_tick:
            now = next_tick
            controller()
            next_tick += CONTROL_PERIOD_S
            continue
        now, kind, _, job = heapq.heappop(events)
        if kind == 0:
            pending[job.typ].append(job)
            controller()
        else:
            free += job.width
            controller()

    return _report(name, loadx, seed, jobs, HORIZON_S)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fds-deadline-h", type=float, default=48.0,
                        help="FDS QoS deadline in hours (default 48)")
    parser.add_argument("--ped-deadline-s", type=float, default=600.0,
                        help="PED QoS deadline in seconds (default 600)")
    parser.add_argument("--out", default="gang_dpp_baselines.csv",
                        help="output CSV filename under dbs_allocation_sim/")
    args = parser.parse_args()
    DEADLINE_S["fds"] = args.fds_deadline_h * 3600.0
    DEADLINE_S["ped"] = args.ped_deadline_s

    OUT_DIR.mkdir(exist_ok=True)
    rows: list[dict] = []
    for name in POLICIES:
        for loadx in LOAD_FACTORS:
            for seed in SEEDS:
                rows.extend(simulate_queue_policy(name, loadx, seed))
    for name, vcost in DPP_VCOSTS.items():
        for loadx in LOAD_FACTORS:
            for seed in SEEDS:
                rows.extend(simulate_dpp(name, vcost, loadx, seed))

    csv_path = OUT_DIR / args.out
    with csv_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    names = list(POLICIES) + list(DPP_VCOSTS)
    print(
        f"{'policy':9} {'loadx':>5} {'cls':4} {'mode':>9} {'meanW':>5} {'done':>6} "
        f"{'e2e_mean':>12} {'qos':>5} {'util':>5} {'thr/h':>6}"
    )
    print("-" * 80)
    for name in names:
        for loadx in LOAD_FACTORS:
            for typ in ("fds", "ped"):
                subset = [
                    row for row in rows
                    if row["policy"] == name and row["loadx"] == loadx and row["cls"] == typ
                ]
                avg = lambda key: float(np.mean([row[key] for row in subset]))
                unit = 3600.0 if typ == "fds" else 1.0
                if typ == "fds":
                    mode_txt = f"OF{avg('mean_of'):.1f}/FDS{avg('mean_fds'):.1f}"
                else:
                    mode_txt = f"w{avg('mean_width'):.1f}"
                print(
                    f"{name:9} {loadx:>5.1f} {typ:4} {mode_txt:>9} {avg('mean_width'):>5.1f} "
                    f"{avg('completed'):>6.0f} {avg('e2e_mean_s') / unit:>12.2f} "
                    f"{avg('qos_frac'):>5.2f} {avg('util_cluster'):>5.2f} {avg('throughput_per_h'):>6.2f}"
                )
        print()
    print("fds times in hours, ped times in seconds")
    print(f"wrote {csv_path}")


if __name__ == "__main__":
    main()
