#!/usr/bin/env python3
"""QoS-deadline relaxation sweep on the gang DPP simulator.

One factor at a time around the strict setting (FDS 48 h, PED 600 s):

  * PED deadline ladder 600 / 700 / 800 / 900 / 1200 s at FDS 48 h;
  * FDS deadline ladder 48 / 60 / 72 / 96 h at PED 900 s (the moderately
    relaxed point: both deadlines sit just above the worst measured service
    time, 62.05 h FDS and 744 s PED).

Every setting reruns the full policy grid (5 baselines + 9 DPP V values,
7 load factors, 5 seeds). Rows use the same schema as
gang_dpp_baselines.csv (including the deadline columns), so the plotting
scripts aggregate both files the same way.
"""

from __future__ import annotations

import csv
import time
from pathlib import Path

import simulate_gang_dpp as sim

OUT_PATH = Path(__file__).resolve().parent / "gang_qos_sweep.csv"

SETTINGS = [
    (48.0, 600.0),
    (48.0, 700.0),
    (48.0, 800.0),
    (48.0, 900.0),
    (48.0, 1200.0),
    (60.0, 900.0),
    (72.0, 900.0),
    (96.0, 900.0),
]


def run_setting(fds_h: float, ped_s: float) -> list[dict]:
    sim.DEADLINE_S["fds"] = fds_h * 3600.0
    sim.DEADLINE_S["ped"] = ped_s
    rows: list[dict] = []
    for name in sim.POLICIES:
        for loadx in sim.LOAD_FACTORS:
            for seed in sim.SEEDS:
                rows.extend(sim.simulate_queue_policy(name, loadx, seed))
    for name, vcost in sim.DPP_VCOSTS.items():
        for loadx in sim.LOAD_FACTORS:
            for seed in sim.SEEDS:
                rows.extend(sim.simulate_dpp(name, vcost, loadx, seed))
    return rows


def main() -> None:
    start = time.time()
    all_rows: list[dict] = []
    for fds_h, ped_s in SETTINGS:
        rows = run_setting(fds_h, ped_s)
        all_rows.extend(rows)
        print(
            f"setting fds={fds_h:g}h ped={ped_s:g}s done: {len(rows)} rows "
            f"({time.time() - start:.0f}s elapsed)",
            flush=True,
        )
    with OUT_PATH.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(all_rows[0].keys()))
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"wrote {OUT_PATH} ({len(all_rows)} rows)")


if __name__ == "__main__":
    main()
