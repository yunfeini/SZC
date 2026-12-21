#!/usr/bin/env python3
"""Plot DBS allocation-baseline sweep results (allocation_baselines.csv)."""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path("/data4/nyf/workspace/SZC/dbs_allocation_sim")
CSV_PATH = ROOT / "allocation_baselines.csv"
OUT_PATH = ROOT / "allocation_comparison.png"

STYLE = {
    "max": dict(color="#d62728", marker="o", label="max resources"),
    "min": dict(color="#1f77b4", marker="s", label="min resources"),
    "adaptive": dict(color="#2ca02c", marker="^", label="adaptive (best-fit)"),
}
LOADS = {0.5: "0.5×", 1.0: "1×", 2.0: "2×"}
STREAM_TITLE = {
    "fds": "FDS coupling tasks (64-core node, deadline 48 h)",
    "ped": "PED tasks (64-core node, deadline 600 s)",
}
TIME_SCALE = {"fds": 1 / 3600.0, "ped": 1.0}
TIME_UNIT = {"fds": "h", "ped": "s"}
DEADLINE = {"fds": 48.0, "ped": 600.0}


def load_rows() -> list[dict]:
    with CSV_PATH.open() as handle:
        return [row for row in csv.DictReader(handle)]


def main() -> None:
    rows = load_rows()
    fig, axes = plt.subplots(2, 3, figsize=(15.5, 8.4), constrained_layout=True)

    for row_idx, stream in enumerate(("fds", "ped")):
        scale = TIME_SCALE[stream]
        for col_idx, (metric, title, ylabel) in enumerate(
            (
                ("e2e_mean_s", "Mean end-to-end time", f"mean e2e ({TIME_UNIT[stream]})"),
                ("throughput_per_h", "Throughput", "tasks / h"),
                ("qos_frac", "Deadline attainment", "fraction ≤ deadline"),
            )
        ):
            ax = axes[row_idx][col_idx]
            for strategy in ("max", "min", "adaptive"):
                xs, means, stds = [], [], []
                for loadx in sorted(LOADS):
                    subset = [
                        float(row[metric]) for row in rows
                        if row["stream"] == stream
                        and row["strategy"] == strategy
                        and abs(float(row["loadx"]) - loadx) < 1e-9
                    ]
                    xs.append(loadx)
                    means.append(np.mean(subset) * (scale if metric == "e2e_mean_s" else 1.0))
                    stds.append(np.std(subset) * (scale if metric == "e2e_mean_s" else 1.0))
                style = STYLE[strategy]
                ax.errorbar(xs, means, yerr=stds, capsize=4, linewidth=1.8, markersize=7, **style)
            if metric == "e2e_mean_s":
                ax.axhline(DEADLINE[stream], color="gray", linestyle="--", linewidth=1.2,
                           label="QoS deadline")
                ax.legend(fontsize=9)
                ax.set_yscale("log")
            ax.set_xticks(sorted(LOADS))
            ax.set_xticklabels([LOADS[value] for value in sorted(LOADS)])
            ax.set_title(title, fontsize=11)
            ax.set_ylabel(ylabel, fontsize=9)
            ax.set_xlabel("offered load (× base λ)", fontsize=9)
            ax.grid(alpha=0.3)
        axes[row_idx][0].annotate(
            STREAM_TITLE[stream], xy=(0, 1.16), xycoords="axes fraction",
            fontsize=11, fontweight="bold",
        )

    fig.suptitle("DBS simulation: resource-allocation baselines on measured FDS/PED matrices", fontsize=13)
    fig.savefig(OUT_PATH, dpi=150)
    print(f"wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
