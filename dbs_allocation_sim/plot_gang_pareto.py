#!/usr/bin/env python3
"""Pareto view of the DPP comparison: resource cost vs latency, per load.

FDS jobs start a 2-D mode (n_OF, n_FDS) from the full measured 3x3 matrix;
PED jobs start any integer width on the measured 1..48 ladder.  mean_width
is the booked core count in both cases.

x = core-hours (FDS) / core-seconds (PED) spent per completed job
    = mean_width * (e2e - wait); low is good.
y = mean e2e / deadline (latency ratio); low is good.
Black step line = Pareto frontier over the 7 policies plus the 9-point DPP
V-sweep; the gradient dotted curve joins the DPP V-ladder (5e-10 -> 1e-7),
tracing the DPP family's boundary between the dyn and EDF working points.
The x-axis is a piecewise log scale that stretches the DPP/dyn/EDF
neighbourhood (16% | 68% | 16% of the width) so the tightly clustered
width-rule policies stay readable; tick labels are thinned to avoid overlap.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.scale import FuncScale
from matplotlib.ticker import FuncFormatter, NullFormatter, NullLocator
import numpy as np

ROOT = Path("/data4/nyf/workspace/SZC/dbs_allocation_sim")
CSV_PATH = Path(os.environ.get("GANG_CSV", str(ROOT / "gang_dpp_baselines.csv")))
OUT_PATH = Path(os.environ.get("GANG_OUT", str(ROOT / "gang_pareto.png")))

STYLE = {
    "max": dict(color="#d62728", marker="o", name="max"),
    "min": dict(color="#1f77b4", marker="s", name="min"),
    "adaptive": dict(color="#2ca02c", marker="^", name="adaptive"),
    "dyn": dict(color="#9467bd", marker="D", name="dyn"),
    "edf": dict(color="#8c564b", marker="o", name="EDF+width"),
    "dpp_v1": dict(color="#ff7f0e", marker="X", name="DPP V=1e-9"),
    "dpp_v100": dict(color="#e377c2", marker="X", name="DPP V=1e-7"),
}
V_LADDER = {  # V x 1e9, ascending sweep order
    "dpp_v05": 0.5, "dpp_v1": 1.0, "dpp_v2": 2.0, "dpp_v4": 4.0, "dpp_v8": 8.0,
    "dpp_v16": 16.0, "dpp_v32": 32.0, "dpp_v64": 64.0, "dpp_v100": 100.0,
}
DPP_SWEEP = list(V_LADDER)
LOADS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
CORE_GROUP = ("dyn", "edf") + tuple(n for n in DPP_SWEEP if n not in STYLE)
FDS_TICKS = [600, 620, 750]
PED_TICKS = [1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 9000,
             10000, 15000, 20000, 25000, 30000]


def zoomed_log_x(ax, points, names, candidates, min_gap: float = 0.075) -> None:
    """Piecewise log x-scale: stretch the DPP/dyn/EDF cluster, compress the tails."""
    core = [points[names.index(n)][0] for n in CORE_GROUP]
    xs = [point[0] for point in points]
    lo, hi = min(xs) * 0.94, max(xs) * 1.06
    c0 = min(max(min(core) * 0.97, lo * 1.02), hi / 1.05)
    c1 = max(min(max(core) * 1.03, hi / 1.02), c0 * 1.02)
    nodes_x = np.log10([lo, c0, c1, hi])
    nodes_y = np.array([0.0, 0.16, 0.84, 1.0])

    def forward(values):
        clipped = np.clip(np.asarray(values, dtype=float), lo, hi)
        return np.interp(np.log10(clipped), nodes_x, nodes_y)

    def inverse(display):
        return 10.0 ** np.interp(np.asarray(display, dtype=float), nodes_y, nodes_x)

    ax.set_xscale(FuncScale(ax.xaxis, (forward, inverse)))
    ax.set_xlim(lo, hi)

    kept: list[tuple[float, int]] = []
    for tick in candidates:
        if not lo * 1.002 < tick < hi / 1.002:
            continue
        pos = float(forward(tick))
        if all(abs(pos - other) >= min_gap for other, _ in kept):
            kept.append((pos, tick))
    ax.set_xticks([tick for _, tick in kept])
    for label in ax.get_xticklabels():
        pos = float(forward(label.get_position()[0]))
        if pos > 0.95:
            label.set_horizontalalignment("right")
        elif pos < 0.04:
            label.set_horizontalalignment("left")


def pareto_front(points: list[tuple[float, float]]) -> list[int]:
    """Indices of non-dominated points (minimize x and y), sorted by x."""
    order = sorted(range(len(points)), key=lambda i: points[i])
    keep, best_y = [], float("inf")
    for i in order:
        if points[i][1] < best_y:
            keep.append(i)
            best_y = points[i][1]
    return sorted(keep, key=lambda i: points[i][0])


def main() -> None:
    with CSV_PATH.open() as handle:
        rows = list(csv.DictReader(handle))

    fds_dl_h = float(rows[0].get("fds_deadline_h") or 48.0)
    ped_dl_s = float(rows[0].get("ped_deadline_s") or 600.0)
    fig, axes = plt.subplots(2, len(LOADS), figsize=(26.5, 9.6), constrained_layout=True)
    for row_idx, stream in enumerate(("fds", "ped")):
        deadline = fds_dl_h * 3600.0 if stream == "fds" else ped_dl_s
        cost_unit, cost_scale = ("core·h", 1 / 3600.0) if stream == "fds" else ("core·s", 1.0)
        for col_idx, loadx in enumerate(LOADS):
            ax = axes[row_idx][col_idx]

            def panel_point(name: str) -> tuple[float, float]:
                subset = [
                    row for row in rows
                    if row["cls"] == stream and row["policy"] == name
                    and abs(float(row["loadx"]) - loadx) < 1e-9
                ]
                width = np.mean([float(r["mean_width"]) for r in subset])
                e2e = np.mean([float(r["e2e_mean_s"]) for r in subset])
                wait = np.mean([float(r["wait_mean_s"]) for r in subset])
                cost = width * max(e2e - wait, 1.0)
                return (cost * cost_scale, e2e / deadline)

            points = [panel_point(name) for name in STYLE]
            labels = [STYLE[name]["name"] for name in STYLE]
            sweep_xy = {name: panel_point(name) for name in DPP_SWEEP}

            extra = [n for n in DPP_SWEEP if n not in STYLE]
            all_points = points + [sweep_xy[n] for n in extra]
            all_names = list(STYLE) + extra
            all_labels = labels + [f"DPP V={V_LADDER[n]:g}e-9" for n in extra]

            front = pareto_front(all_points)
            front_x = [all_points[i][0] for i in front]
            front_y = [all_points[i][1] for i in front]
            step_x, step_y = [front_x[0]], [front_y[0]]
            for x_val, y_val in zip(front_x[1:], front_y[1:]):
                step_x.extend([x_val, x_val])
                step_y.extend([step_y[-1], y_val])
            ax.plot(step_x, step_y, color="black", linewidth=1.4, alpha=0.75,
                    label="Pareto frontier")

            sweep_x = [sweep_xy[n][0] for n in DPP_SWEEP]
            sweep_y = [sweep_xy[n][1] for n in DPP_SWEEP]
            ax.plot(sweep_x, sweep_y, color="#b45309", linewidth=1.0, linestyle=":",
                    alpha=0.9, zorder=3, label="DPP V sweep 5e-10→1e-7")
            logs = np.log10([V_LADDER[n] for n in DPP_SWEEP])
            shade = (logs - logs.min()) / max(logs.max() - logs.min(), 1e-9)
            ax.scatter(sweep_x, sweep_y, s=16,
                       c=[plt.cm.YlOrRd(0.25 + 0.75 * t) for t in shade],
                       zorder=3.4, linewidths=0)

            for i, (x_val, y_val) in enumerate(points):
                style = STYLE[all_names[i]]
                on_front = i in front
                ax.scatter(x_val, y_val, s=110 if on_front else 55,
                           zorder=5 if on_front else 4,
                           facecolor=style["color"] if on_front else "white",
                           edgecolor=style["color"],
                           marker=style["marker"], linewidths=1.5,
                           alpha=1.0 if on_front else 0.85)

            annotated: list[tuple[float, float]] = []
            for i in front:
                if i >= len(points):
                    continue  # V-sweep markers stay unannotated
                x_val, y_val = points[i]
                if any(abs(np.log(x_val / px)) < 0.05 and abs(np.log(y_val / py)) < 0.08
                       for px, py in annotated):
                    continue
                annotated.append((x_val, y_val))
                offset = ((6, 6), (6, -13), (6, 20))[len(annotated) % 3]
                ax.annotate(labels[i], (x_val, y_val), textcoords="offset points",
                            xytext=offset, fontsize=8, fontweight="bold", color="black")

            ax.set_yscale("log")
            zoomed_log_x(ax, all_points, all_names,
                         FDS_TICKS if stream == "fds" else PED_TICKS,
                         0.09 if stream == "fds" else 0.115)
            ax.tick_params(axis="x", labelsize=8)
            if stream == "fds":
                ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}"))
            else:
                ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v / 1000:g}k"))
            ax.xaxis.set_minor_locator(NullLocator())
            ax.xaxis.set_minor_formatter(NullFormatter())
            ax.set_xlabel(
                f"cost / job ({cost_unit}, log; DPP zoom)",
                fontsize=9,
            )
            ax.set_ylabel("mean e2e / deadline (log)" if col_idx == 0 else "", fontsize=9)
            ax.set_title(f"{stream.upper()} — load {loadx:g}×", fontsize=11)
            ax.grid(alpha=0.3)
            ax.axhline(1.0, color="gray", linestyle="--", linewidth=1.0)
            if row_idx == 0 and col_idx == 0:
                handles, legend_labels = ax.get_legend_handles_labels()
                for name in STYLE:
                    style = STYLE[name]
                    handles.append(plt.Line2D([], [], color="white", marker=style["marker"],
                                              markerfacecolor=style["color"],
                                              markeredgecolor=style["color"],
                                              markersize=7, label=style["name"]))
                    legend_labels.append(style["name"])
                ax.legend(handles, legend_labels, fontsize=6.8, ncol=2, loc="center left")

            print(f"{stream} load {loadx:g}x frontier:", [all_labels[i] for i in front])

    fig.suptitle(
        "Pareto front: resource cost vs latency ratio (deadline-normalized), 5-seed means",
        fontsize=13,
    )
    fig.savefig(OUT_PATH, dpi=150)
    print(f"wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
