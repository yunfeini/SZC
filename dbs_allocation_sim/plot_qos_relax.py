#!/usr/bin/env python3
"""QoS-deadline relaxation sweep figure (gang_qos_sweep.csv).

One factor at a time around the strict setting (FDS 48 h, PED 600 s):
a PED SLO ladder 600/700/800/900/1200 s at FDS 48 h, and an FDS SLO ladder
48/60/72/96 h at PED 900 s (the moderately relaxed point: both deadlines sit
just above the worst measured service time, 62.05 h FDS / 744 s PED).

Panels: PED deadline attainment at 1.0x and 2.0x, PED mean e2e and mean width
at 2.0x, FDS deadline attainment and mean e2e at 2.0x.  The PED width panel
shows the width rule collapsing towards w=1 once the SLO exceeds the 744 s
single-core runtime: least core-seconds stops buying parallelism.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path("/data4/nyf/workspace/SZC/dbs_allocation_sim")
CSV_PATH = Path(os.environ.get("GANG_SWEEP_CSV", str(ROOT / "gang_qos_sweep.csv")))
OUT_PATH = Path(os.environ.get("GANG_OUT", str(ROOT / "gang_qos_relax.png")))

STYLE = {
    "max": dict(color="#d62728", marker="o", linestyle="-", label="max resources"),
    "min": dict(color="#1f77b4", marker="s", linestyle="-", label="min resources"),
    "adaptive": dict(color="#2ca02c", marker="^", linestyle="-", label="adaptive (fixed best-fit)"),
    "dyn": dict(color="#9467bd", marker="D", linestyle="-", label="dynamic width (FCFS)"),
    "edf": dict(color="#8c564b", marker="o", linestyle="--", label="EDF + width (heuristic)"),
    "dpp_v1": dict(color="#ff7f0e", marker="x", linestyle=":", label="DPP V=1e-9"),
    "dpp_v100": dict(color="#e377c2", marker="x", linestyle="-", label="DPP V=1e-7"),
}

PED_LADDER = [600.0, 700.0, 800.0, 900.0, 1200.0]
FDS_LADDER = [48.0, 60.0, 72.0, 96.0]
PED_SWEEP_FDS_H = 48.0
FDS_SWEEP_PED_S = 900.0
RELAXED_PED_S = 900.0
RELAXED_FDS_H = 72.0


def metric(rows: list[dict], policy: str, cls: str, name: str,
           fds_h: float, ped_s: float, loadx: float) -> float:
    vals = [
        float(row[name]) for row in rows
        if row["cls"] == cls and row["policy"] == policy
        and abs(float(row["loadx"]) - loadx) < 1e-9
        and abs(float(row["fds_deadline_h"]) - fds_h) < 1e-9
        and abs(float(row["ped_deadline_s"]) - ped_s) < 1e-9
    ]
    return float(np.mean(vals)) if vals else float("nan")


def draw(ax, rows: list[dict], cls: str, name: str, axis: str,
         loadx: float, scale: float = 1.0) -> None:
    ladder = PED_LADDER if axis == "ped" else FDS_LADDER
    for policy, style in STYLE.items():
        ys = [
            metric(rows, policy, cls, name,
                   fds_h=(PED_SWEEP_FDS_H if axis == "ped" else x),
                   ped_s=(x if axis == "ped" else FDS_SWEEP_PED_S),
                   loadx=loadx) * scale
            for x in ladder
        ]
        ax.plot(ladder, ys, linewidth=1.7, markersize=6, **style)


def main() -> None:
    with CSV_PATH.open() as handle:
        rows = list(csv.DictReader(handle))

    fig, axes = plt.subplots(2, 3, figsize=(19.5, 10.2))
    fig.subplots_adjust(left=0.055, right=0.99, top=0.875, bottom=0.135,
                        wspace=0.24, hspace=0.32)

    panels = (
        (axes[0][0], "ped", "qos_frac", 1.0, "PED deadline attainment — load 1.0x",
         "fraction ≤ PED SLO"),
        (axes[0][1], "ped", "qos_frac", 2.0, "PED deadline attainment — load 2.0x",
         "fraction ≤ PED SLO"),
        (axes[0][2], "fds", "qos_frac", 2.0, "FDS deadline attainment — load 2.0x",
         "fraction ≤ FDS SLO"),
        (axes[1][0], "ped", "e2e_mean_s", 2.0, "PED mean end-to-end — load 2.0x",
         "mean e2e (s)"),
        (axes[1][1], "ped", "mean_width", 2.0, "PED mean allocated cores — load 2.0x",
         "cores / job"),
        (axes[1][2], "fds", "e2e_mean_s", 2.0, "FDS mean end-to-end — load 2.0x",
         "mean e2e (h)"),
    )

    for ax, cls, name, loadx, title, ylabel in panels:
        scale = 1 / 3600.0 if (cls, name) == ("fds", "e2e_mean_s") else 1.0
        draw(ax, rows, cls, name, "ped" if cls == "ped" else "fds", loadx, scale)
        if cls == "ped":
            ax.set_xlabel("PED QoS deadline (s)", fontsize=9)
            ax.axvline(RELAXED_PED_S, color="gray", linestyle="--", linewidth=1.0)
            if name == "mean_width":
                ax.axhline(1.0, color="lightgray", linewidth=0.8)
                ax.annotate("w = 1 (744 s)", (600.0, 1.0), xycoords=("data", "data"),
                            xytext=(4, 5), textcoords="offset points", fontsize=7.5,
                            color="gray")
            ax.set_xticks(PED_LADDER)
            ax.set_xticklabels([f"{value:g}" for value in PED_LADDER], fontsize=8)
        else:
            ax.set_xlabel("FDS QoS deadline (h)", fontsize=9)
            ax.axvline(RELAXED_FDS_H, color="gray", linestyle="--", linewidth=1.0)
            ax.set_xticks(FDS_LADDER)
            ax.set_xticklabels([f"{value:g}" for value in FDS_LADDER], fontsize=8)
        if name == "e2e_mean_s":
            ax.set_yscale("log")
        if name == "qos_frac":
            ax.set_ylim(-0.02, 1.04)
        ax.set_title(title, fontsize=11)
        ax.set_ylabel(ylabel, fontsize=9)
        ax.grid(alpha=0.3)

    handles = [plt.Line2D([], [], linewidth=1.7, markersize=6, **style)
               for style in STYLE.values()]
    handles.append(plt.Line2D([], [], color="gray", linestyle="--", linewidth=1.0))
    fig.legend(handles, [style["label"] for style in STYLE.values()]
               + ["relaxed SLO (PED 900 s / FDS 72 h)"],
               loc="lower center", ncol=8, fontsize=8.5, frameon=False,
               bbox_to_anchor=(0.5, 0.012))
    fig.text(
        0.5, 0.945,
        "QoS deadline relaxation sweep — full measured 2-D FDS matrix + dense PED ladder, 5-seed means",
        ha="center", fontsize=13,
    )
    fig.text(
        0.5, 0.91,
        "PED panels: FDS SLO fixed at 48 h.  FDS panels: PED SLO fixed at 900 s.  "
        "PED single-core measured runtime 744 s, FDS worst measured mode 62.05 h.",
        ha="center", fontsize=9, color="#444444",
    )
    fig.savefig(OUT_PATH, dpi=150)
    print(f"wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
