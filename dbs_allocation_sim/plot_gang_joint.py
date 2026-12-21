#!/usr/bin/env python3
"""Joint FDS+PED view on log-log axes, classes kept separate.

x = pooled resource cost of the joint run per completed job (both classes)
    = util_cluster * 64 * elapsed / (completed_fds + completed_ped)   [log]
y = class latency ratio: e2e / deadline, FDS on the top row, PED on the
    bottom row                                                         [log]
Lower-left = better. Black step line = Pareto frontier over the 7 policies
plus the 9-point DPP V-sweep; the gradient dotted curve joins the DPP
V-ladder (5e-10 -> 1e-7), tracing the family's boundary around the dyn/EDF
working points.  The x-axis is a piecewise log scale that stretches the
DPP/dyn/EDF neighbourhood so the tightly clustered width-rule policies stay
readable.
"""

from __future__ import annotations

import csv
from pathlib import Path

import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.scale import FuncScale
from matplotlib.ticker import FuncFormatter, NullFormatter, NullLocator
import numpy as np

ROOT = Path("/data4/nyf/workspace/SZC/dbs_allocation_sim")
CSV_PATH = Path(os.environ.get("GANG_CSV", str(ROOT / "gang_dpp_baselines.csv")))
OUT_PATH = Path(os.environ.get("GANG_OUT", str(ROOT / "gang_pareto_joint.png")))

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
DEADLINE_S = {"fds": 48 * 3600.0, "ped": 600.0}
X_TICKS = [14000, 16000, 18000, 20000, 22000, 25000, 30000, 40000]
CORE_GROUP = ("dyn", "edf") + tuple(n for n in DPP_SWEEP if n not in STYLE)


def zoomed_log_x(ax, points, names, candidates, min_gap: float = 0.13) -> None:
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
    """Non-dominated indices for (min x, min y), sorted by x."""
    order = sorted(range(len(points)), key=lambda i: points[i])
    keep, best_y = [], float("inf")
    for i in order:
        if points[i][1] < best_y:
            keep.append(i)
            best_y = points[i][1]
    return sorted(keep, key=lambda i: points[i][0])


def joint_stats(rows: list[dict]) -> dict[tuple[str, float], dict[str, float]]:
    """(policy, load) -> seed-averaged joint cost and per-class latency ratio."""
    by_key: dict[tuple[str, float, int], dict[str, dict]] = {}
    for row in rows:
        by_key.setdefault((row["policy"], float(row["loadx"]), int(row["seed"])), {})[row["cls"]] = row
    grouped: dict[tuple[str, float], dict[str, list[float]]] = {}
    for (policy, loadx, _), pair in by_key.items():
        fds, ped = pair["fds"], pair["ped"]
        # util_cluster is cumulative across classes: the PED row holds the joint value.
        cost = (float(ped["util_cluster"]) * 64.0 * float(ped["elapsed_s"])
                / (int(fds["completed"]) + int(ped["completed"])))
        slot = grouped.setdefault((policy, loadx), {"cost": [], "fds_ratio": [], "ped_ratio": []})
        slot["cost"].append(cost)
        slot["fds_ratio"].append(float(fds["e2e_mean_s"]) / DEADLINE_S["fds"])
        slot["ped_ratio"].append(float(ped["e2e_mean_s"]) / DEADLINE_S["ped"])
    return {key: {name: float(np.mean(vals)) for name, vals in slot.items()}
            for key, slot in grouped.items()}


def main() -> None:
    with CSV_PATH.open() as handle:
        rows = list(csv.DictReader(handle))
    DEADLINE_S["fds"] = float(rows[0].get("fds_deadline_h") or 48.0) * 3600.0
    DEADLINE_S["ped"] = float(rows[0].get("ped_deadline_s") or 600.0)
    stats = joint_stats(rows)

    fig, axes = plt.subplots(2, len(LOADS), figsize=(26.5, 9.6))
    fig.subplots_adjust(left=0.045, right=0.995, top=0.855, bottom=0.075,
                        wspace=0.14, hspace=0.34)
    for row_idx, (stream, y_key) in enumerate((("fds", "fds_ratio"), ("ped", "ped_ratio"))):
        for col_idx, loadx in enumerate(LOADS):
            ax = axes[row_idx][col_idx]
            points = [(stats[(name, loadx)]["cost"], stats[(name, loadx)][y_key])
                      for name in STYLE]
            labels = [STYLE[name]["name"] for name in STYLE]
            sweep_xy = {name: (stats[(name, loadx)]["cost"], stats[(name, loadx)][y_key])
                        for name in DPP_SWEEP}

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
            x_max = max(point[0] for point in all_points)
            for i in front:
                if i >= len(points):
                    continue  # V-sweep markers stay unannotated
                x_val, y_val = points[i]
                if any(abs(np.log(x_val / px)) < 0.05 and abs(np.log(y_val / py)) < 0.08
                       for px, py in annotated):
                    continue
                annotated.append((x_val, y_val))
                if x_val > 0.85 * x_max:
                    offset = (-80, 6)
                else:
                    offset = ((6, 7), (6, -14), (6, 22))[len(annotated) % 3]
                ax.annotate(labels[i], (x_val, y_val), textcoords="offset points",
                            xytext=offset, fontsize=8, fontweight="bold", color="black")

            ax.set_yscale("log")
            zoomed_log_x(ax, all_points, all_names, X_TICKS)
            ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v / 1000:g}k"))
            ax.xaxis.set_minor_locator(NullLocator())
            ax.xaxis.set_minor_formatter(NullFormatter())
            ax.tick_params(axis="x", labelsize=8)
            ax.tick_params(axis="y", labelsize=8)
            ax.set_xlabel(
                "pooled cost / job (core·s, log; DPP zoom)",
                fontsize=9,
            )
            ax.set_ylabel(f"{stream.upper()} mean e2e / deadline (log)" if col_idx == 0 else "",
                          fontsize=9)
            ax.set_title(f"{stream.upper()} — load {loadx:g}×", fontsize=11)
            ax.grid(alpha=0.3)
            ax.axhline(1.0, color="gray", linestyle="--", linewidth=1.0)

            print(f"{stream} load {loadx:g}x frontier:", [all_labels[i] for i in front])

    legend_handles = [
        plt.Line2D([], [], color="black", linewidth=1.4, alpha=0.75, label="Pareto frontier"),
        plt.Line2D([], [], color="#b45309", linewidth=1.0, linestyle=":",
                   label="DPP V sweep 5e-10→1e-7"),
        plt.Line2D([], [], color="gray", linewidth=1.0, linestyle="--", label="deadline (ratio 1.0)"),
    ]
    for name in STYLE:
        style = STYLE[name]
        legend_handles.append(
            plt.Line2D([], [], color="white", marker=style["marker"],
                       markerfacecolor=style["color"], markeredgecolor=style["color"],
                       markersize=7, label=style["name"])
        )
    fig.legend(handles=legend_handles, loc="upper center", ncol=10,
               bbox_to_anchor=(0.5, 0.945), fontsize=8.5, frameon=False)

    fig.suptitle(
        "Joint FDS + PED on log-log axes: pooled resource cost vs per-class latency ratio "
        "(1.0 = deadline), 5-seed means",
        fontsize=13,
    )
    fig.savefig(OUT_PATH, dpi=150)
    print(f"wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
