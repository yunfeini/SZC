#!/usr/bin/env python3
"""DBS allocation-baseline comparison for the FDS / PED workloads.

Uses the DBS simulator at /data4/nyf/workspace/DBS strictly as a library;
no DBS source file is modified.

Mapping notes (DBS engine limitation):
  One DBS server == one homogeneous allocation slice of width ``w`` cores;
  ``k = 64 // w`` servers; every job occupies exactly one server for its
  measured wall time at that allocation (``rate = 1`` work-unit/s, one
  quantum per job). Per-job heterogeneous widths (a gang holding ``n > w``
  cores) are not representable in the DBS engine, so each allocation
  strategy is simulated as its own homogeneous configuration.

Baselines:
  max       largest measured allocation per task type
  min       smallest measured allocation per task type
  adaptive  "best-fit" allocation: the smallest configuration that still
            meets the QoS deadline (FDS <= 48 h -> 16 ranks; PED <= 600 s
            -> 16 cores)
"""

from __future__ import annotations

import csv
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DBS_SRC = "/data4/nyf/workspace/DBS/src"
if DBS_SRC not in sys.path:
    sys.path.insert(0, DBS_SRC)

from dbs.policies.fcfs import FCFSPolicy  # noqa: E402
from dbs.sim.engine import Simulator  # noqa: E402
from dbs.types import ArrivalSpec  # noqa: E402

ROOT = Path("/data4/nyf/workspace/SZC")
OUT_DIR = ROOT / "dbs_allocation_sim"
TOTAL_CORES = 64
SEEDS = range(5)
JITTER_SIGMA = {"fds": 0.03, "ped": 0.10}

FDS_DEADLINE_S = 48 * 3600.0
PED_DEADLINE_S = 600.0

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


@dataclass(frozen=True)
class Strategy:
    stream: str
    name: str
    width: int
    service_s: float
    label: str

    @property
    def k(self) -> int:
        return TOTAL_CORES // self.width


def build_strategies() -> dict[str, list[Strategy]]:
    return {
        "fds": [
            Strategy("fds", "max", 34, _fds_wall_120("fds_1_32"), "FDS 32 ranks (OF1, 34 cores)"),
            Strategy("fds", "min", 10, _fds_wall_120("fds_1_8"), "FDS 8 ranks (OF1, 10 cores)"),
            Strategy("fds", "adaptive", 18, _fds_wall_120("fds_1_16"), "FDS 16 ranks (OF1, 18 cores)"),
        ],
        "ped": [
            Strategy("ped", "max", 48, _ped_wall(48), "PED 48 cores"),
            Strategy("ped", "min", 1, _ped_wall(1), "PED 1 core"),
            Strategy("ped", "adaptive", 16, _ped_wall(16), "PED 16 cores"),
        ],
    }


BASE_LOAD_PER_S = {
    # lambda such that the adaptive strategy runs at offered load rho = 0.6
    "fds": 0.6 * 3 / _fds_wall_120("fds_1_16"),
    "ped": 0.6 * 4 / _ped_wall(16),
}
LOAD_FACTORS = (0.5, 1.0, 2.0)
HORIZON_S = {"fds": 480 * 3600.0, "ped": 12 * 3600.0}
WINDOW_S = {"fds": 3600.0, "ped": 600.0}
DEADLINE_S = {"fds": FDS_DEADLINE_S, "ped": PED_DEADLINE_S}


def simulate(stream: str, strategy: Strategy, lam: float, seed: int, loadx: float) -> dict:
    rng = np.random.default_rng(seed)
    horizon = HORIZON_S[stream]
    deadline = DEADLINE_S[stream]

    specs: list[ArrivalSpec] = []
    when = float(rng.exponential(1.0 / lam))
    while when <= horizon:
        work = strategy.service_s * float(rng.lognormal(0.0, JITTER_SIGMA[stream]))
        specs.append(ArrivalSpec(time=when, work=work))
        when += float(rng.exponential(1.0 / lam))

    sim = Simulator(
        specs,
        FCFSPolicy(),
        k=strategy.k,
        rate=1.0,
        chunk=1e9,
        horizon=horizon,
        window_sec=WINDOW_S[stream],
        slo_seconds=(deadline,),
    )
    metrics = sim.run()

    completions = [r.completion for r in sim.requests if r.completion is not None]
    elapsed = max(horizon, max(completions, default=horizon))
    total_work = float(metrics["total_tokens"])
    util_cluster = total_work * strategy.width / (TOTAL_CORES * elapsed)
    e2e = [r.completion - r.arrival for r in sim.requests if r.completion is not None]
    qos = sum(1 for value in e2e if value <= deadline) / len(e2e) if e2e else float("nan")

    return {
        "stream": stream,
        "strategy": strategy.name,
        "width": strategy.width,
        "k": strategy.k,
        "service_s": strategy.service_s,
        "lam_per_h": lam * 3600.0,
        "loadx": loadx,
        "rho": lam * strategy.service_s / strategy.k,
        "seed": seed,
        "arrived": int(metrics["arrived"]),
        "completed": int(metrics["completed"]),
        "throughput_per_h": metrics["throughput_jobs_per_s"] * 3600.0,
        "e2e_mean_s": metrics["e2e"]["mean"],
        "e2e_p95_s": metrics["e2e"]["p95"],
        "wait_mean_s": metrics["wait"]["mean"],
        "slowdown_p95": metrics["slowdown"]["p95"],
        "util_cluster": util_cluster,
        "qos_frac": qos,
        "elapsed_s": elapsed,
    }


def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    strategies = build_strategies()

    rows: list[dict] = []
    for stream, strategy_list in strategies.items():
        for strategy in strategy_list:
            for factor in LOAD_FACTORS:
                lam = BASE_LOAD_PER_S[stream] * factor
                for seed in SEEDS:
                    rows.append(simulate(stream, strategy, lam, seed, factor))

    csv_path = OUT_DIR / "allocation_baselines.csv"
    with csv_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    header = (
        f"{'stream':5} {'strategy':9} {'width':>5} {'k':>2} {'loadx':>5} "
        f"{'rho':>5} {'done':>4} {'thr/h':>6} {'e2e_mean':>9} {'e2e_p95':>9} "
        f"{'wait':>9} {'util':>5} {'qos':>5}"
    )
    print(header)
    print("-" * len(header))
    for stream in ("fds", "ped"):
        for strategy in strategies[stream]:
            for factor in LOAD_FACTORS:
                subset = [
                    row for row in rows
                    if row["stream"] == stream
                    and row["strategy"] == strategy.name
                    and row["loadx"] == factor
                ]
                if not subset:
                    continue
                def avg(key: str) -> float:
                    return float(np.mean([row[key] for row in subset]))
                unit = 3600.0 if stream == "fds" else 1.0
                print(
                    f"{stream:5} {strategy.name:9} {strategy.width:>5} {strategy.k:>2} "
                    f"{factor:>5.1f} {avg('rho'):>5.2f} {avg('completed'):>4.0f} "
                    f"{avg('throughput_per_h'):>6.2f} {avg('e2e_mean_s') / unit:>9.2f} "
                    f"{avg('e2e_p95_s') / unit:>9.2f} {avg('wait_mean_s') / unit:>9.2f} "
                    f"{avg('util_cluster'):>5.2f} {avg('qos_frac'):>5.2f}"
                )
        print()
    print(f"fds e2e in hours, ped e2e in seconds; deadline fds=48h ped=600s")
    print(f"wrote {csv_path}")


if __name__ == "__main__":
    main()
