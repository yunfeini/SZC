#!/usr/bin/env python3
"""Self-contained multi-core task-offloading scheduling framework.

Replaces the previous DBS-dependent stack (the DBS scheduler has been
changed and can no longer serve as the simulation library).  Nothing in
this module imports from /data4/nyf/workspace/DBS; the two measured task
types, the event loop, the schedulers and the metric helpers all live
here.

Model
-----
A node has ``TOTAL_CORES`` interchangeable cores.  Multi-core tasks
arrive as a Poisson stream and must be *offloaded* onto the node as a
gang: the scheduler picks both the task and the resource mode, the task
then holds that many cores for its whole (measured) wall time.  Jobs
that do not fit wait in a priority queue; ordering and admission are the
scheduler's choice, which is exactly the quantity the experiments vary.

Task type 1 -- FDS coupling (long jobs)
    9 measured modes (n_OF, n_FDS); cores = n_OF + n_FDS + 1 and wall
    time is the 120-window projection from
    ``schedule_plots/fds2foam_schedule.csv``:

        mode      cores   wall (h)   wall (s)
        (1, 8)     10     61.48     221318.01321137615
        (2, 8)     11     62.05     223370.44482555555
        (4, 8)     13     53.75     193517.058327
        (1, 16)    18     41.11     147992.931082
        (2, 16)    19     39.04     140533.05491
        (4, 16)    21     31.39     112990.59224542373
        (1, 32)    34     19.32     69534.287974
        (2, 32)    35     17.51     63021.090913
        (4, 32)    37     20.04     72157.831736

Task type 2 -- PED (short jobs)
    8 measured anchors from ``schedule_plots/pedestrian_schedule.csv``,
    w = 1/2/4/8/16/24/32/48 -> 744.4/681.3/623.3/697.1/586.0/595.5/
    559.1/540.0 s (w=8 is non-monotonic), densified to every integer
    width 1..48 by piecewise-linear interpolation in 1/w; anchors keep
    their exact measured values.

Workload/jitter conventions match the previous simulations: Poisson
arrivals with the same base rates, lognormal service jitter
(sigma 0.03 FDS / 0.10 PED), 480 h horizon, 5 seeds, 60 s control
period.

Scheduler interface
-------------------
``OffloadScheduler.pick(job, now, free, npend)`` returns
``(mode_or_width, cores)`` to start ``job`` at the current control
instant, or ``None`` to leave it queued.  ``order`` is "fcfs" or "edf";
``hol`` selects strict head-of-line blocking (a blocked head stalls the
queue) versus scan admission (blocked jobs are skipped and later jobs
may start).  The framework ships the measured-mode schedulers used in
the report:

    FixedModeScheduler   fixed (OF, FDS) mode or PED width, HOL FCFS
    DynWidthScheduler    published dyn: EDF + least core-seconds width
    MinCoreScheduler     EDF scan + least core-seconds feasible mode
    BestFitScheduler     EDF scan + best-fit packing over feasible modes
    R1Scheduler          EDF scan + fastest slack-feasible width <= free
    R6Scheduler          R1 + free/2 cap on half-idle nodes + freshness
                         gate + dyn fallback under backlog
"""

from __future__ import annotations

import bisect
import csv
import heapq
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# --------------------------------------------------------------- constants
TOTAL_CORES = 64
HORIZON_S = 480 * 3600.0
SEEDS = range(5)
CONTROL_PERIOD_S = 60.0
SCAN_CAP = 200
JITTER_SIGMA = {"fds": 0.03, "ped": 0.10}
BASE_LAMBDA = {"fds": 1 / (40 * 3600.0), "ped": 4 / 3600.0}
DEADLINE_S = {"fds": 48 * 3600.0, "ped": 600.0}

BURST_PERIOD_H = 16.0
BURST_DUTY = 0.5
BURST_MEAN_LOADS = (2.0, 4.0, 8.0)  # scaled by cores/128
# 600 s runs beyond these caps collapse to a flat ~0.02 line (see the split
# sweeps); the caps keep the pending queues -- and the scans -- small.
B600_TOP = {64: 8.0, 128: 16.0, 256: 32.0, 1024: 96.0}

# -------------------------------------------------------- measured tables
FDS_MODES = {
    (1, 8): {"cores": 10, "wall": 221318.01321137615, "passed": False},
    (2, 8): {"cores": 11, "wall": 223370.44482555555, "passed": False},
    (4, 8): {"cores": 13, "wall": 193517.058327, "passed": True},
    (1, 16): {"cores": 18, "wall": 147992.931082, "passed": True},
    (2, 16): {"cores": 19, "wall": 140533.05491, "passed": True},
    (4, 16): {"cores": 21, "wall": 112990.59224542373, "passed": False},
    (1, 32): {"cores": 34, "wall": 69534.287974, "passed": True},
    (2, 32): {"cores": 35, "wall": 63021.090913, "passed": True},
    (4, 32): {"cores": 37, "wall": 72157.831736, "passed": True},
}

PED_ANCHORS = {1: 744.4, 2: 681.3, 4: 623.3, 8: 697.1,
               16: 586.0, 24: 595.5, 32: 559.1, 48: 540.0}


def _densify(anchors: dict[int, float]) -> dict[int, float]:
    measured = sorted(anchors)
    inv_w = np.array([1.0 / w for w in reversed(measured)])
    walls = np.array([anchors[w] for w in reversed(measured)])
    return {
        w: float(np.interp(1.0 / w, inv_w, walls))
        for w in range(measured[0], measured[-1] + 1)
    }


PED_TABLE = _densify(PED_ANCHORS)

# --------------------------------------------------------------- primitives
_W = sorted(PED_TABLE)
_T = {w: PED_TABLE[w] for w in _W}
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
    """Published dyn width: least core-seconds among slack-feasible widths.

    Falls back to the global least-core-second width when no width can
    finish inside ``slack``.
    """
    i = bisect.bisect_right(_T_SORTED, slack)
    return _PREFIX_MINCS[i - 1] if i > 0 else _MINCS_ALL


def fast_width(slack: float, cap: int):
    """Fastest slack-feasible width not wider than ``cap``; None => wait."""
    cap = max(1, min(cap, 48))
    if slack < _MIN_T:  # doomed: max concurrency instead
        return _MINCS_CAP[cap]
    for t, w in _BY_CAP[cap]:
        if t <= slack:
            return w
    return None


def fds_feasible(slack: float) -> list[tuple[int, int]]:
    return [m for m in FDS_MODES if FDS_MODES[m]["wall"] <= slack]


def fds_cheapest(modes) -> tuple[int, int]:
    return min(modes, key=lambda m: FDS_MODES[m]["cores"] * FDS_MODES[m]["wall"])


# --------------------------------------------------------------------- jobs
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


# --------------------------------------------------------------- schedulers
class OffloadScheduler:
    """Base class: decide which queued task to offload and at what width."""

    name = "scheduler"
    order = "fcfs"
    hol = True

    def pick(self, job: Job, now: float, free: int, npend: int):
        raise NotImplementedError


class FixedModeScheduler(OffloadScheduler):
    """One fixed measured mode (FDS) or fixed width (PED), strict HOL FCFS."""

    def __init__(self, mode_or_width, typ: str, name: str | None = None):
        self.mode_or_width = mode_or_width
        self.typ = typ
        self.name = name or (
            f"static_{mode_or_width[0]}_{mode_or_width[1]}"
            if typ == "fds" else f"w{mode_or_width}"
        )

    def pick(self, job, now, free, npend):
        if self.typ == "fds":
            return self.mode_or_width, int(FDS_MODES[self.mode_or_width]["cores"])
        return self.mode_or_width, int(self.mode_or_width)


class DynWidthScheduler(OffloadScheduler):
    """EDF + least core-seconds feasible width; strict head-of-line."""

    order = "edf"
    hol = True

    def __init__(self, name: str = "dyn"):
        self.name = name

    def pick(self, job, now, free, npend):
        width = dyn_width(job.deadline - now)
        return width, width


class MinCoreScheduler(OffloadScheduler):
    """EDF scan; least core-seconds among deadline-feasible modes."""

    name = "cheap"
    order = "edf"
    hol = False

    def pick(self, job, now, free, npend):
        slack = job.deadline - now
        feasible = fds_feasible(slack)
        mode = fds_cheapest(feasible if feasible else list(FDS_MODES))
        return mode, int(FDS_MODES[mode]["cores"])


class BestFitScheduler(OffloadScheduler):
    """EDF scan; best-fit packing over deadline-feasible modes."""

    name = "pack"
    order = "edf"
    hol = False

    def pick(self, job, now, free, npend):
        slack = job.deadline - now
        feasible = fds_feasible(slack)
        if feasible:
            pool = [m for m in feasible if FDS_MODES[m]["cores"] <= free]
            key = lambda m: (free % FDS_MODES[m]["cores"], -FDS_MODES[m]["cores"])
        else:  # doomed: still fill the node, but prefer the fastest fitting mode
            pool = [m for m in FDS_MODES if FDS_MODES[m]["cores"] <= free]
            key = lambda m: (free % FDS_MODES[m]["cores"], FDS_MODES[m]["wall"])
        if not pool:
            return None
        mode = min(pool, key=key)
        return mode, int(FDS_MODES[mode]["cores"])


class R1Scheduler(OffloadScheduler):
    """EDF scan; uncapped greedy fastest width (SLO first, no share cap)."""

    name = "R1"
    order = "edf"
    hol = False

    def pick(self, job, now, free, npend):
        width = fast_width(job.deadline - now, free)
        return None if width is None else (width, width)


class R6Scheduler(OffloadScheduler):
    """Three-tier rule: idle-node fastest width, free/2 cap while fresh,
    dyn fallback under backlog (see the report's rule section)."""

    name = "R6"
    order = "edf"
    hol = False

    def pick(self, job, now, free, npend):
        span = job.deadline - job.arrival
        fresh = (job.deadline - now) >= span - CONTROL_PERIOD_S
        if free == TOTAL_CORES:
            width = fast_width(job.deadline - now, free)
        elif 2 * free >= TOTAL_CORES and fresh:
            width = fast_width(job.deadline - now, free // 2)
        else:
            width = dyn_width(job.deadline - now)
        return None if width is None or width > free else (width, width)


# -------------------------------------------------------------- simulation
def simulate(jobs: list[Job], scheduler: OffloadScheduler, seed: int) -> list[Job]:
    """Event-driven node simulation; identical semantics to the report runs.

    Control instants are every arrival/completion plus a 60 s tick.  The
    pending queue is an ordered heap (EDF or FCFS); HOL schedulers stop at
    a blocked head, scan schedulers skip blocked jobs up to SCAN_CAP per
    instant.  A scan that finds nothing at a given free-core level is not
    repeated until a completion frees more cores.
    """
    rng = np.random.default_rng(seed)
    order = scheduler.order
    hol = scheduler.hol
    events: list[tuple] = []
    counter = [0]

    def push(when, kind, job):
        counter[0] += 1
        heapq.heappush(events, (when, kind, counter[0], job))

    for job in jobs:
        push(job.arrival, 0, job)

    scan_heap: list[tuple] = []
    free = TOTAL_CORES
    now = 0.0
    min_free = 10 if jobs and jobs[0].typ == "fds" else 1
    blocked_free = [None]

    def start(job, mode, width):
        nonlocal free
        job.mode = mode
        job.width = width
        job.start = now
        base = FDS_MODES[mode]["wall"] if job.typ == "fds" else PED_TABLE[mode]
        job.service = base * float(rng.lognormal(0.0, JITTER_SIGMA[job.typ]))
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
                picked = scheduler.pick(job, now, free, 1)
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
                picked = scheduler.pick(job, now, free, checked)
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
            next_tick += CONTROL_PERIOD_S
            continue
        now, kind, _, job = heapq.heappop(events)
        if kind == 0:
            heapq.heappush(scan_heap, (order_key(job), job.seq, job))
            controller()
        else:
            free += job.width
            controller()
    return jobs


# --------------------------------------------------------------- workloads
def jobs_fds_hetero(loadx: float, seed: int, deadline_h=(24.0, 48.0, 72.0)) -> list[Job]:
    rng = np.random.default_rng(seed)
    lam = BASE_LAMBDA["fds"] * loadx
    jobs: list[Job] = []
    seq = 0
    when = float(rng.exponential(1.0 / lam))
    while when <= HORIZON_S:
        seq += 1
        span = float(rng.choice(deadline_h)) * 3600.0
        jobs.append(Job(seq=seq, typ="fds", arrival=when, deadline=when + span))
        when += float(rng.exponential(1.0 / lam))
    return jobs


def jobs_ped(loadx: float, seed: int) -> list[Job]:
    rng = np.random.default_rng(seed)
    lam = BASE_LAMBDA["ped"] * loadx
    jobs: list[Job] = []
    seq = 0
    when = float(rng.exponential(1.0 / lam))
    while when <= HORIZON_S:
        seq += 1
        jobs.append(Job(seq=seq, typ="ped", arrival=when,
                        deadline=when + DEADLINE_S["ped"]))
        when += float(rng.exponential(1.0 / lam))
    return jobs


def jobs_ped_solo(loadx: float, seed: int) -> list[Job]:
    """PED-only stream in the RNG order of the legacy split-objective runs.

    simulate_split_objectives._make_arrivals draws the FDS class first, whose
    rate is pinned at 1e-15 so that draw always exceeds the horizon and is
    discarded; the PED draws then start at RNG position 2.  Reproducing that
    order (one discarded draw) is what makes the static envelope bit-identical
    to split_ped_slo*.csv.
    """
    rng = np.random.default_rng(seed)
    rng.exponential(1.0 / (1e-15 * loadx))  # never-arriving FDS job
    lam = BASE_LAMBDA["ped"] * loadx
    jobs: list[Job] = []
    seq = 0
    when = float(rng.exponential(1.0 / lam))
    while when <= HORIZON_S:
        seq += 1
        jobs.append(Job(seq=seq, typ="ped", arrival=when,
                        deadline=when + DEADLINE_S["ped"]))
        when += float(rng.exponential(1.0 / lam))
    return jobs


def jobs_ped_burst(loadx: float, seed: int) -> list[Job]:
    """On/off NHPP via thinning: same mean rate as jobs_ped(loadx)."""
    rng = np.random.default_rng(seed)
    period = BURST_PERIOD_H * 3600.0
    on = BURST_DUTY * period
    lam_max = BASE_LAMBDA["ped"] * loadx / BURST_DUTY
    jobs: list[Job] = []
    seq = 0
    when = 0.0
    while True:
        when += float(rng.exponential(1.0 / lam_max))
        if when > HORIZON_S:
            break
        if (when % period) >= on:
            continue
        seq += 1
        jobs.append(Job(seq=seq, typ="ped", arrival=when,
                        deadline=when + DEADLINE_S["ped"]))
    return jobs


# ---------------------------------------------------------------- reporting
def report(jobs, loadx, seed, label, exp, extra=None) -> dict:
    finished = [j for j in jobs if j.completion >= 0]
    completions = [j.completion for j in finished]
    elapsed = max(HORIZON_S, max(completions, default=HORIZON_S))
    busy = float(sum(j.width * j.service for j in finished))
    e2e = [j.completion - j.arrival for j in finished]
    qos_own = (
        float(np.mean([j.completion - j.arrival <= j.deadline - j.arrival
                       for j in finished])) if finished else float("nan")
    )
    row = {
        "exp": exp,
        "policy": label,
        "total_cores": TOTAL_CORES,
        "loadx": loadx,
        "seed": seed,
        "arrived": len(jobs),
        "completed": len(finished),
        "util": busy / (TOTAL_CORES * elapsed),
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


# ------------------------------------------------------------------ ladders
FDS_LOADS_WIDE = (0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0)
PED_LOADS_WIDE = (0.5, 1.0, 2.0, 4.0, 8.0, 12.0, 16.0, 24.0, 32.0, 48.0)
PED_FIXED_WIDTHS = (1, 8, 16, 24, 32, 48)


def wide_ladders(cores: int):
    scale = cores / 128.0
    return (tuple(round(v * scale, 4) for v in FDS_LOADS_WIDE),
            tuple(round(v * scale, 4) for v in PED_LOADS_WIDE))
