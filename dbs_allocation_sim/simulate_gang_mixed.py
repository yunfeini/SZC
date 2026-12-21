#!/usr/bin/env python3
"""Gang-scheduling layer on top of the DBS ecosystem (no DBS source changes).

The stock DBS engine models homogeneous single-slot servers, so a job cannot
hold ``n > 1`` cores and mixed-width workloads cannot be represented.  This
external layer implements a gang discrete-event loop (a job reserves its full
width for its whole lifetime) and reuses DBS's public metric helpers
(``dbs.sim.metrics.summarize_requests`` / ``dbs.types.Request``) for reporting.

Policies compared on a mixed FDS + PED arrival stream:
  max       every job at its type's largest measured allocation (FCFS)
  min       every job at its type's smallest measured allocation (FCFS)
  adaptive  fixed best-fit: smallest allocation whose mean meets the deadline
            (FDS 16 ranks, PED 16 cores), FCFS
  dyn       dynamic deadline-fit: among widths whose measured service time fits
            the remaining slack to the deadline, pick the one with the least
            core-seconds; if none fits, pick the least core-seconds overall
            ("doomed-job" protection: miss the deadline without burning the
            node). FCFS order.
  dpp       DPP-lite: EDF order + the same width rule (urgency sets the order,
            the width rule keeps the capacity price low).
"""

from __future__ import annotations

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
from dbs.types import Request  # noqa: E402  (plain dataclass, no engine coupling)

ROOT = Path("/data4/nyf/workspace/SZC")
OUT_DIR = ROOT / "dbs_allocation_sim"
TOTAL_CORES = 64
HORIZON_S = 480 * 3600.0
SEEDS = range(5)
LOAD_FACTORS = (0.5, 1.0, 2.0)
BASE_LAMBDA = {"fds": 1 / (40 * 3600.0), "ped": 4 / 3600.0}  # arrivals per second
# ped base calibrated to the 48-core "max" configuration (rho ~ 0.6), so the
# load sweep exercises every policy from comfortable to overloaded.
DEADLINE_S = {"fds": 48 * 3600.0, "ped": 600.0}
JITTER_SIGMA = {"fds": 0.03, "ped": 0.10}

FDS_CSV = ROOT / "schedule_plots" / "fds2foam_schedule.csv"
PED_CSV = ROOT / "schedule_plots" / "pedestrian_schedule.csv"


def _fds_wall_120(row_key: str) -> float:
    with FDS_CSV.open() as handle:
        for row in csv.DictReader(handle):
            if row["dir"] == row_key:
                return float(row["wall_projected_120_s"])
    raise KeyError(row_key)


def _ped_wall(cores: int) -> float:
    with PED_CSV.open() as handle:
        for row in csv.DictReader(handle):
            if int(row["cores"]) == cores:
                return float(row["wall_mean_s"])
    raise KeyError(cores)


# width (allocated cores) -> measured mean wall time
FDS_TABLE = {10: _fds_wall_120("fds_1_8"), 18: _fds_wall_120("fds_1_16"), 34: _fds_wall_120("fds_1_32")}
PED_TABLE = {cores: _ped_wall(cores) for cores in (1, 2, 4, 8, 16, 24, 32, 48)}
TABLES = {"fds": FDS_TABLE, "ped": PED_TABLE}

POLICIES = {
    "max": dict(order="fcfs", fixed={"fds": 34, "ped": 48}),
    "min": dict(order="fcfs", fixed={"fds": 10, "ped": 1}),
    "adaptive": dict(order="fcfs", fixed={"fds": 18, "ped": 16}),
    "dyn": dict(order="fcfs", fixed=None),
    "dpp": dict(order="edf", fixed=None),
}


@dataclass(slots=True)
class Job:
    seq: int
    typ: str
    arrival: float
    deadline: float
    width: int = 0
    service: float = 0.0
    start: float = 0.0
    completion: float = 0.0

    @property
    def slack_at_start(self) -> float:
        return self.deadline - self.start


def choose_width(policy: dict, typ: str, now: float, deadline: float) -> int:
    if policy["fixed"] is not None:
        return policy["fixed"][typ]
    table = TABLES[typ]
    slack = deadline - now
    feasible = [width for width in sorted(table) if table[width] <= slack]
    pool = feasible if feasible else list(table)
    return min(pool, key=lambda width: width * table[width])


def simulate(name: str, loadx: float, seed: int) -> list[dict]:
    policy = POLICIES[name]
    rng = np.random.default_rng(seed)
    horizon = HORIZON_S

    jobs: list[Job] = []
    events: list[tuple] = []
    counter = [0]

    def push(when: float, kind: int, job: Job | None) -> None:
        counter[0] += 1
        heapq.heappush(events, (when, kind, counter[0], job))

    seq = 0
    for typ in ("fds", "ped"):
        lam = BASE_LAMBDA[typ] * loadx
        when = float(rng.exponential(1.0 / lam))
        while when <= horizon:
            seq += 1
            job = Job(seq=seq, typ=typ, arrival=when, deadline=when + DEADLINE_S[typ])
            jobs.append(job)
            push(when, 0, job)  # kind 0 = arrival
            when += float(rng.exponential(1.0 / lam))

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

    free = TOTAL_CORES
    now = 0.0

    def dispatch() -> None:
        nonlocal free
        while True:
            job = head()
            if job is None:
                return
            width = choose_width(policy, job.typ, now, job.deadline)
            if width > free:
                return  # strict head-of-line blocking
            pop_head()
            job.width = width
            job.start = now
            job.service = TABLES[job.typ][width] * float(rng.lognormal(0.0, JITTER_SIGMA[job.typ]))
            job.completion = now + job.service
            free -= width
            push(job.completion, 1, job)  # kind 1 = completion

    while events:
        now, kind, _, job = heapq.heappop(events)
        if kind == 0:
            enqueue(job)
            dispatch()
        else:
            free += job.width
            dispatch()

    completions = [job.completion for job in jobs]
    elapsed = max(horizon, max(completions, default=horizon))

    rows: list[dict] = []
    total_busy = 0.0
    for typ in ("fds", "ped"):
        subset = [job for job in jobs if job.typ == typ]
        requests = [
            Request(
                id=job.seq,
                arrival=job.arrival,
                work=job.service,
                pred_work=job.service,
                first_dispatch=job.start,
                completion=job.completion,
            )
            for job in subset
        ]
        stats = summarize_requests(
            requests, horizon=horizon, rate=1.0, preemptions=0,
            slo_seconds=(DEADLINE_S[typ],),
        )
        busy = float(sum(job.width * job.service for job in subset))
        total_busy += busy
        rows.append(
            {
                "policy": name,
                "loadx": loadx,
                "seed": seed,
                "cls": typ,
                "arrived": int(stats["arrived"]),
                "completed": int(stats["completed"]),
                "deadline_s": DEADLINE_S[typ],
                "mean_width": float(np.mean([job.width for job in subset])),
                "e2e_mean_s": stats["e2e"]["mean"],
                "e2e_p95_s": stats["e2e"]["p95"],
                "wait_mean_s": stats["wait"]["mean"],
                "qos_frac": stats["slo_attainment"][str(DEADLINE_S[typ])],
                "slowdown_p95": stats["slowdown"]["p95"],
                "throughput_per_h": stats["throughput_jobs_per_s"] * 3600.0,
                "elapsed_s": elapsed,
                "util_cluster": total_busy / (TOTAL_CORES * elapsed),
            }
        )
    return rows


def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    rows: list[dict] = []
    for name in POLICIES:
        for loadx in LOAD_FACTORS:
            for seed in SEEDS:
                rows.extend(simulate(name, loadx, seed))

    csv_path = OUT_DIR / "gang_mixed_baselines.csv"
    with csv_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(
        f"{'policy':9} {'loadx':>5} {'cls':4} {'meanW':>5} {'done':>6} "
        f"{'e2e_mean':>12} {'e2e_p95':>12} {'wait_mean':>12} {'qos':>5} {'util':>5} {'thr/h':>6}"
    )
    print("-" * 92)
    for name in POLICIES:
        for loadx in LOAD_FACTORS:
            for typ in ("fds", "ped"):
                subset = [
                    row for row in rows
                    if row["policy"] == name and row["loadx"] == loadx and row["cls"] == typ
                ]
                avg = lambda key: float(np.mean([row[key] for row in subset]))
                unit = 3600.0 if typ == "fds" else 1.0
                print(
                    f"{name:9} {loadx:>5.1f} {typ:4} {avg('mean_width'):>5.1f} "
                    f"{avg('completed'):>6.0f} {avg('e2e_mean_s') / unit:>12.2f} "
                    f"{avg('e2e_p95_s') / unit:>12.2f} {avg('wait_mean_s') / unit:>12.2f} "
                    f"{avg('qos_frac'):>5.2f} {avg('util_cluster'):>5.2f} {avg('throughput_per_h'):>6.2f}"
                )
        print()
    print("fds times in hours, ped times in seconds")
    print(f"wrote {csv_path}")


if __name__ == "__main__":
    main()
