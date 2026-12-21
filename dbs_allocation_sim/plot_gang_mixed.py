#!/usr/bin/env python3
"""Plot gang mixed-stream simulation results (gang_mixed_baselines.csv)."""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path("/data4/nyf/workspace/SZC/dbs_allocation_sim")
CSV_PATH = ROOT / "gang_mixed_baselines.csv"
OUT_PATH = ROOT / "gang_mixed_comparison.png"

STYLE = {
    "max": dict(color="#d62728", marker="o", label="max resources"),
    "min": dict(color="#1f77b4", marker="s", label="min resources"),
    "adaptive": dict(color="#2ca02c", marker="^", label="adaptive (fixed best-fit)"),
    "dyn": dict(color="#9467bd", marker="D", label="dynamic width (FCFS)"),
    "dpp": dict(color="#ff7f0e", marker="*", markersize=11, label="DPP-lite (EDF + width)"),
}
LOADS = (0.5, 1.0, 2.0)
TIME_SCALE = {"fds": 1 / 3600.0, "ped": 1.0}
TIME_UNIT = {"fds": "h", "ped": "s"}
DEADLINE = {"fds": 48.0, "ped": 600.0}
TITLE = {
    "fds": "FDS coupling jobs (deadline 48 h)",
    "ped": "PED jobs (deadline 600 s)",
}


def main() -> None:
    with CSV_PATH.open() as handle:
        rows = list(csv.DictReader(handle))

    fig, axes = plt.subplots(2, 4, figsize=(20.0, 8.6), constrained_layout=True)
    for row_idx, stream in enumerate(("fds", "ped")):
        scale = TIME_SCALE[stream]
        panels = (
            ("e2e_mean_s", "Mean end-to-end time", f"mean e2e ({TIME_UNIT[stream]})"),
            ("qos_frac", "Deadline attainment", "fraction ≤ deadline"),
            ("mean_width", "Mean allocated cores", "cores / job"),
            ("throughput_per_h", "Throughput", "tasks / h"),
        )
        for col_idx, (metric, title, ylabel) in enumerate(panels):
            ax = axes[row_idx][col_idx]
            for name in STYLE:
                xs, means, stds = [], [], []
                for loadx in LOADS:
                    subset = [
                        float(row[metric]) for row in rows
                        if row["cls"] == stream
                        and row["policy"] == name
                        and abs(float(row["loadx"]) - loadx) < 1e-9
                    ]
                    factor = scale if metric in ("e2e_mean_s", "wait_mean_s") else 1.0
                    xs.append(loadx)
                    means.append(np.mean(subset) * factor)
                    stds.append(np.std(subset) * factor)
                ax.errorbar(xs, means, yerr=stds, capsize=3, linewidth=1.7, **STYLE[name])
            if metric == "e2e_mean_s":
                ax.axhline(DEADLINE[stream], color="gray", linestyle="--", linewidth=1.2,
                           label="QoS deadline")
                ax.set_yscale("log")
                ax.legend(fontsize=8, loc="upper left")
            ax.set_xticks(LOADS)
            ax.set_xticklabels([f"{value:g}×" for value in LOADS])
            ax.set_title(title, fontsize=11)
            ax.set_xlabel("offered load (× base λ)", fontsize=9)
            ax.set_ylabel(ylabel, fontsize=9)
            ax.grid(alpha=0.3)
        axes[row_idx][0].annotate(
            TITLE[stream], xy=(0, 1.15), xycoords="axes fraction",
            fontsize=11, fontweight="bold",
        )

    fig.suptitle(
        "Gang-scheduling layer over the measured matrices: mixed FDS + PED stream on 64 cores",
        fontsize=13,
    )
    fig.savefig(OUT_PATH, dpi=150)
    print(f"wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
