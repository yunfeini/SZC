#!/usr/bin/env python3
"""3D Pareto view with offered load as the third axis.

FDS jobs start a 2-D mode (n_OF, n_FDS) from the full measured 3x3 matrix;
PED jobs start any integer width on the measured 1..48 ladder.

x = log10 resource cost per completed job (core·h FDS / core·s PED)
y = log10 mean e2e / deadline
z = offered load (x base lambda)

For every load the 2D Pareto frontier (min cost, min latency) is drawn as a
black staircase at that height; coloured polylines trace each policy as the
load grows.  At every load height an amber gradient curve joins the DPP
V-ladder (5e-10 -> 1e-7), showing the family's boundary between the dyn and
EDF working points.  Frontier members are filled, dominated policies hollow.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401  (projection hook)

ROOT = Path("/data4/nyf/workspace/SZC/dbs_allocation_sim")
CSV_PATH = Path(os.environ.get("GANG_CSV", str(ROOT / "gang_dpp_baselines.csv")))
OUT_PATH = Path(os.environ.get("GANG_OUT", str(ROOT / "gang_pareto_3d.png")))

STYLE = {
    "max": dict(color="#d62728", marker="o", linestyle="-", name="max"),
    "min": dict(color="#1f77b4", marker="s", linestyle="-", name="min"),
    "adaptive": dict(color="#2ca02c", marker="^", linestyle="-", name="adaptive"),
    "dyn": dict(color="#9467bd", marker="D", linestyle="-", name="dyn"),
    "edf": dict(color="#8c564b", marker="o", linestyle="--", name="EDF+width"),
    "dpp_v1": dict(color="#ff7f0e", marker="X", linestyle=":", name="DPP V=1e-9"),
    "dpp_v100": dict(color="#e377c2", marker="X", linestyle="-", name="DPP V=1e-7"),
}
LOADS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
ORDER = list(STYLE)
V_LADDER = {  # V x 1e9, ascending sweep order
    "dpp_v05": 0.5, "dpp_v1": 1.0, "dpp_v2": 2.0, "dpp_v4": 4.0, "dpp_v8": 8.0,
    "dpp_v16": 16.0, "dpp_v32": 32.0, "dpp_v64": 64.0, "dpp_v100": 100.0,
}
DPP_SWEEP = list(V_LADDER)
ALL_NAMES = ORDER + [n for n in DPP_SWEEP if n not in STYLE]
ALL_INDEX = {name: i for i, name in enumerate(ALL_NAMES)}
DEADLINE_S = {"fds": 48 * 3600.0, "ped": 600.0}
COST_SCALE = {"fds": 1 / 3600.0, "ped": 1.0}
COST_UNIT = {"fds": "core·h", "ped": "core·s"}
TITLE = {
    "fds": "FDS coupling jobs (deadline 48 h)",
    "ped": "PED jobs (deadline 600 s)",
}
X_TICKS = {"fds": (600, 700, 800, 900), "ped": (1000, 3000, 10000, 30000)}
Y_TICKS = {"fds": (0.5, 1.0, 2.0, 5.0), "ped": (1.0, 10.0, 100.0, 1000.0)}


def pareto_front(points: list[tuple[float, float]]) -> list[int]:
    order = sorted(range(len(points)), key=lambda i: points[i])
    keep, best_y = [], float("inf")
    for i in order:
        if points[i][1] < best_y:
            keep.append(i)
            best_y = points[i][1]
    return sorted(keep, key=lambda i: points[i][0])


def class_points(rows: list[dict], stream: str,
                 names: list[str]) -> dict[str, list[tuple[float, float]]]:
    """policy -> [(cost, ratio)] aligned with LOADS (nan -> dropped)."""
    out: dict[str, list[tuple[float, float]]] = {}
    for name in names:
        series: list[tuple[float, float]] = []
        for loadx in LOADS:
            subset = [
                row for row in rows
                if row["cls"] == stream and row["policy"] == name
                and abs(float(row["loadx"]) - loadx) < 1e-9
            ]
            width = np.mean([float(r["mean_width"]) for r in subset])
            e2e = np.mean([float(r["e2e_mean_s"]) for r in subset])
            wait = np.mean([float(r["wait_mean_s"]) for r in subset])
            cost = width * max(e2e - wait, 1.0) * COST_SCALE[stream]
            series.append((cost, e2e / DEADLINE_S[stream]))
        out[name] = series
    return out


def main() -> None:
    with CSV_PATH.open() as handle:
        rows = list(csv.DictReader(handle))
    fds_dl_h = float(rows[0].get("fds_deadline_h") or 48.0)
    ped_dl_s = float(rows[0].get("ped_deadline_s") or 600.0)
    DEADLINE_S["fds"] = fds_dl_h * 3600.0
    DEADLINE_S["ped"] = ped_dl_s
    TITLE["fds"] = f"FDS coupling jobs (deadline {fds_dl_h:g} h)"
    TITLE["ped"] = f"PED jobs (deadline {ped_dl_s:g} s)"

    fig = plt.figure(figsize=(19.0, 9.2))
    fig.subplots_adjust(left=0.012, right=0.988, top=0.845, bottom=0.035, wspace=0.02)

    for idx, stream in enumerate(("fds", "ped")):
        ax = fig.add_subplot(1, 2, idx + 1, projection="3d")
        series = class_points(rows, stream, ORDER)
        sweep_series = class_points(rows, stream, DPP_SWEEP)

        frontiers: dict[float, list[int]] = {}
        for col, loadx in enumerate(LOADS):
            pts = [series[name][col] for name in ORDER]
            pts += [sweep_series[n][col] for n in ALL_NAMES[len(ORDER):]]
            frontiers[loadx] = pareto_front(pts)

        for loadx, front in frontiers.items():
            col = LOADS.index(loadx)
            pts = [series[name][col] for name in ORDER]
            pts += [sweep_series[n][col] for n in ALL_NAMES[len(ORDER):]]
            step_x, step_y = [], []
            for rank, i in enumerate(front):
                x_val, y_val = np.log10(pts[i][0]), np.log10(pts[i][1])
                if rank == 0:
                    step_x.append(x_val)
                    step_y.append(y_val)
                else:
                    step_x.extend([x_val, x_val])
                    step_y.extend([step_y[-1], y_val])
            ax.plot(step_x, step_y, [loadx] * len(step_x),
                    color="black", linewidth=1.6, alpha=0.85, zorder=10)

        shade = [(V_LADDER[n] - V_LADDER[DPP_SWEEP[0]])
                 / (V_LADDER[DPP_SWEEP[-1]] - V_LADDER[DPP_SWEEP[0]])
                 for n in DPP_SWEEP]
        sweep_colors = [plt.cm.YlOrRd(0.25 + 0.75 * t) for t in shade]
        for col, loadx in enumerate(LOADS):
            sx = [np.log10(sweep_series[n][col][0]) for n in DPP_SWEEP]
            sy = [np.log10(sweep_series[n][col][1]) for n in DPP_SWEEP]
            ax.plot(sx, sy, [loadx] * len(sx), color="#b45309", linestyle=":",
                    linewidth=1.1, alpha=0.75, zorder=4)
            ax.scatter(sx, sy, [loadx] * len(sx), s=12, c=sweep_colors,
                       depthshade=False, linewidths=0, zorder=6)

        for name, style in STYLE.items():
            xs = [np.log10(cost) for cost, _ in series[name]]
            ys = [np.log10(ratio) for _, ratio in series[name]]
            ax.plot(xs, ys, LOADS, color=style["color"], linestyle=style["linestyle"],
                    linewidth=1.0, alpha=0.45, zorder=3)
            for col, loadx in enumerate(LOADS):
                on_front = ALL_INDEX[name] in frontiers[loadx]
                ax.scatter(xs[col], ys[col], loadx,
                           s=60 if on_front else 18,
                           marker=style["marker"],
                           facecolor=style["color"] if on_front else "none",
                           edgecolor=style["color"],
                           linewidths=1.2,
                           alpha=1.0 if on_front else 0.55,
                           depthshade=False, zorder=8 if on_front else 5)

        x_candidates = X_TICKS[stream]
        ax.set_xticks([np.log10(v) for v in x_candidates])
        ax.set_xticklabels([f"{v / 1000:g}k" if v >= 1000 else f"{v:g}" for v in x_candidates],
                           fontsize=8)
        y_candidates = Y_TICKS[stream]
        ax.set_yticks([np.log10(v) for v in y_candidates])
        ax.set_yticklabels([f"{v:g}" for v in y_candidates], fontsize=8)
        ax.set_zticks(LOADS)
        ax.set_zticklabels([f"{v:g}×" for v in LOADS], fontsize=7.5)
        ax.set_xlabel(f"cost / job ({COST_UNIT[stream]}, log10)", fontsize=9, labelpad=8)
        ax.set_ylabel("e2e / deadline (log10)", fontsize=9, labelpad=8)
        ax.set_zlabel("offered load", fontsize=9, labelpad=6)
        ax.view_init(elev=19, azim=-58)
        ax.set_box_aspect((1.35, 1.0, 1.15), zoom=1.12)
        ax.set_title(TITLE[stream], fontsize=11, pad=0)
        for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
            axis.pane.set_facecolor((1.0, 1.0, 1.0, 0.0))
            axis.pane.set_edgecolor("0.85")
        ax.grid(True)

    handles = [plt.Line2D([], [], color="black", linewidth=1.6, label="Pareto frontier (per load)")]
    handles.append(
        plt.Line2D([], [], color="#b45309", linestyle=":", marker="o",
                   markerfacecolor="#b45309", markersize=4, linewidth=1.1,
                   label="DPP V sweep 5e-10→1e-7 (per load)")
    )
    handles += [
        plt.Line2D([], [], color=style["color"], marker=style["marker"],
                   linestyle=style["linestyle"], markersize=6, label=style["name"])
        for style in STYLE.values()
    ]
    fig.legend(handles=handles, loc="upper center", ncol=9, fontsize=8.5,
               frameon=False, bbox_to_anchor=(0.5, 0.915))
    fig.suptitle(
        "Pareto surface with load as the third axis: cost × latency ratio × offered load, 5-seed means",
        fontsize=13,
    )
    fig.savefig(OUT_PATH, dpi=150)
    print(f"wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
