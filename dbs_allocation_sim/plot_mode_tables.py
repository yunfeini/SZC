#!/usr/bin/env python3
"""The two selection tables driving the gang simulation, straight from the
measurement CSVs.

Left:  FDS is a 2-D choice m = (n_OF, n_FDS) over the full measured 3x3
       matrix (schedule_plots/fds2foam_schedule.csv).  Cell text shows the
       120-window projected wall time, booked cores (OF + FDS + 1) and
       core-hours; cells over the 48 h deadline are hatched, and the
       cheapest deadline-feasible mode is starred.

Right: PED is one-dimensional; the 8 measured thread counts are densified to
       every integer width 1..48 by piecewise-linear interpolation in 1/w
       (the saturating T(n) ~ a + b/n family), keeping the anchors exact.
       The deadline line shows the razor-thin feasibility margin that drives
       the width rule at arrival.
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch, Rectangle

ROOT = Path("/data4/nyf/workspace/SZC")
OUT_PATH = ROOT / "dbs_allocation_sim" / "gang_mode_tables.png"
FDS_CSV = ROOT / "schedule_plots" / "fds2foam_schedule.csv"
PED_CSV = ROOT / "schedule_plots" / "pedestrian_schedule.csv"
FDS_DEADLINE_S = 48 * 3600.0
PED_DEADLINE_S = 600.0


def load_fds() -> tuple[dict[tuple[int, int], dict], list[int], list[int]]:
    modes: dict[tuple[int, int], dict] = {}
    with FDS_CSV.open() as handle:
        for row in csv.DictReader(handle):
            key = (int(row["of_ranks"]), int(row["fds_ranks"]))
            modes[key] = {
                "wall": float(row["wall_projected_120_s"]),
                "cores": key[0] + key[1] + 1,
                "passed": row["passed"] == "True",
            }
    ofs = sorted({key[0] for key in modes})
    fdss = sorted({key[1] for key in modes})
    return modes, ofs, fdss


def load_ped() -> dict[int, float]:
    with PED_CSV.open() as handle:
        return {int(row["cores"]): float(row["wall_mean_s"]) for row in csv.DictReader(handle)}


def densify(anchors: dict[int, float]) -> dict[int, float]:
    measured = sorted(anchors)
    inv_w = np.array([1.0 / w for w in reversed(measured)])
    walls = np.array([anchors[w] for w in reversed(measured)])
    return {
        w: float(np.interp(1.0 / w, inv_w, walls))
        for w in range(measured[0], measured[-1] + 1)
    }


def main() -> None:
    modes, ofs, fdss = load_fds()
    ped = densify(load_ped())

    fig, (ax_matrix, ax_ladder) = plt.subplots(
        1, 2, figsize=(16.5, 7.0), gridspec_kw={"width_ratios": [1.12, 1.0]}
    )
    fig.subplots_adjust(left=0.06, right=0.985, top=0.80, bottom=0.095, wspace=0.22)

    # ---------------- FDS 2-D (n_OF, n_FDS) matrix ----------------------
    grid = np.array([
        [modes[(of, fds)]["cores"] * modes[(of, fds)]["wall"] / 3600.0 for of in ofs]
        for fds in fdss
    ])
    image = ax_matrix.imshow(
        grid, cmap="YlGnBu", origin="lower", aspect="auto",
        extent=(0.5, len(ofs) + 0.5, 0.5, len(fdss) + 0.5),
    )
    ax_matrix.set_xticks(range(1, len(ofs) + 1), [str(of) for of in ofs])
    ax_matrix.set_yticks(range(1, len(fdss) + 1), [str(fds) for fds in fdss])
    ax_matrix.set_xlabel("OpenFOAM ranks  n_OF", fontsize=10)
    ax_matrix.set_ylabel("FDS ranks  n_FDS", fontsize=10)
    ax_matrix.set_title("FDS: measured 3×3 (n_OF, n_FDS) mode matrix", fontsize=12)

    feasible = []
    for row_idx, fds in enumerate(fdss):
        for col_idx, of in enumerate(ofs):
            info = modes[(of, fds)]
            wall_h = info["wall"] / 3600.0
            cost = info["cores"] * wall_h
            is_feasible = info["wall"] <= FDS_DEADLINE_S
            if is_feasible:
                feasible.append((cost, (of, fds)))
            ax_matrix.text(
                col_idx + 1, row_idx + 1,
                f"{wall_h:.1f} h\n{info['cores']} cores\n{cost:.0f} core·h"
                + ("" if info["passed"] else "\n(projected)"),
                ha="center", va="center", fontsize=8.6,
                color="white" if cost > np.median(grid) else "#111827",
            )
            if not is_feasible:
                ax_matrix.add_patch(Rectangle(
                    (col_idx + 0.5, row_idx + 0.5), 1.0, 1.0,
                    facecolor="none", edgecolor="#b91c1c", hatch="//", linewidth=1.6,
                ))
    cheapest_cost, cheapest_mode = min(feasible)
    star_x = ofs.index(cheapest_mode[0]) + 1
    star_y = fdss.index(cheapest_mode[1]) + 1
    ax_matrix.scatter([star_x + 0.30], [star_y + 0.32], marker="*", s=430,
                      facecolor="#f59e0b", edgecolor="black", linewidths=1.1, zorder=6)
    ax_matrix.text(
        star_x - 0.44, star_y + 0.33,
        f"cheapest feasible ({cheapest_mode[0]},{cheapest_mode[1]})\n"
        f"{cheapest_cost:.0f} core·h → dyn/EDF/DPP pick",
        fontsize=7.9, fontweight="bold", color="#7c2d12", va="center",
    )
    baseline_marks = {
        "max (4,32)": ((4, 32), "o", "#d62728"),
        "min (1,8)": ((1, 8), "s", "#1f77b4"),
        "adaptive (1,16)": ((1, 16), "^", "#2ca02c"),
    }
    for label, ((of, fds), marker, color) in baseline_marks.items():
        ax_matrix.scatter([ofs.index(of) + 1.30], [fdss.index(fds) + 0.72],
                          marker=marker, s=95, facecolor="white",
                          edgecolor=color, linewidths=1.8, zorder=5)
    handles = [
        plt.Line2D([], [], marker="*", markersize=15, linestyle="none",
                   markerfacecolor="#f59e0b", markeredgecolor="black",
                   label="cheapest feasible mode"),
    ]
    handles += [
        plt.Line2D([], [], marker=marker, markersize=7, linestyle="none",
                   markerfacecolor="white", markeredgecolor=color, label=label)
        for label, (_, marker, color) in baseline_marks.items()
    ]
    handles.append(Patch(facecolor="none", edgecolor="#b91c1c", hatch="//",
                         label="misses 48 h deadline at arrival"))
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 0.885),
               ncol=5, fontsize=8.8, frameon=False)
    colorbar = fig.colorbar(image, ax=ax_matrix, fraction=0.035, pad=0.02)
    colorbar.set_label("core·hours per job", fontsize=9)

    # ---------------- PED width ladder -----------------------------------
    measured = sorted(ped)
    anchors_w = sorted(load_ped())
    anchors_t = [load_ped()[w] for w in anchors_w]
    widths = sorted(ped)
    ax_ladder.plot(widths, [ped[w] for w in widths], color="#1f77b4",
                   linewidth=1.6, zorder=3, label="densified ladder (linear in 1/w)")
    ax_ladder.scatter(anchors_w, anchors_t, s=55, facecolor="#1f77b4",
                      edgecolor="white", linewidths=1.0, zorder=5,
                      label="measured anchors (3 runs each)")
    ax_ladder.axhline(PED_DEADLINE_S, color="#6b7280", linestyle="--",
                      linewidth=1.2, label="deadline 600 s")
    first_feasible = next(w for w in widths if ped[w] <= PED_DEADLINE_S)
    ax_ladder.axvspan(first_feasible - 0.5, max(widths) + 0.5,
                      color="#22c55e", alpha=0.08, zorder=0)
    best_w = min(range(first_feasible, max(widths) + 1),
                 key=lambda w: w * ped[w])
    ax_ladder.scatter([best_w], [ped[best_w]], marker="*", s=340,
                      facecolor="#f59e0b", edgecolor="black", linewidths=1.1, zorder=6)
    ax_ladder.annotate(
        f"width rule at slack 600 s:\nw={best_w}, T≈{ped[best_w]:.0f} s, "
        f"{best_w * ped[best_w] / 1000:.1f}k core·s",
        (best_w, ped[best_w]), textcoords="offset points", xytext=(14, 34),
        fontsize=8.5, fontweight="bold", color="#7c2d12",
        arrowprops=dict(arrowstyle="-", color="#7c2d12", linewidth=0.9),
    )
    ax_ladder.text(first_feasible + 0.6, PED_DEADLINE_S + 6,
                   f"arrival-feasible: w ≥ {first_feasible}",
                   fontsize=8.5, color="#166534")
    ax_ladder.scatter([1], [ped[1]], marker="*", s=220,
                      facecolor="#f59e0b", edgecolor="black", linewidths=1.1, zorder=6)
    ax_ladder.annotate(
        f"relaxed slack 900 s:\nw=1, T≈{ped[1]:.0f} s, "
        f"{ped[1] / 1000:.1f}k core·s",
        (1, ped[1]), textcoords="offset points", xytext=(12, -44),
        fontsize=8.0, fontweight="bold", color="#7c2d12",
        arrowprops=dict(arrowstyle="-", color="#7c2d12", linewidth=0.9),
    )
    for w in anchors_w:
        ax_ladder.annotate(f"{load_ped()[w]:.0f}", (w, load_ped()[w]),
                           textcoords="offset points", xytext=(0, 8),
                           ha="center", fontsize=7.6)
    ax_ladder.set_xlim(0, max(widths) + 1.5)
    ax_ladder.set_ylim(515, 775)
    ax_ladder.set_xlabel("PED width (threads/cores)", fontsize=10)
    ax_ladder.set_ylabel("wall time (s)", fontsize=10)
    ax_ladder.set_title("PED: 8 measured widths → every integer 1..48", fontsize=12)
    ax_ladder.grid(alpha=0.3)
    ax_ladder.legend(fontsize=8.5, loc="upper right", frameon=False)
    ax_ladder.annotate(
        "w=8 anchor is 12% slower than w=4 (run-to-run noise),\n"
        "kept as measured; the cost rule never selects it",
        (8, load_ped()[8]), textcoords="offset points", xytext=(10, -34),
        fontsize=7.8, color="#4b5563",
        arrowprops=dict(arrowstyle="-", color="#9ca3af", linewidth=0.8),
    )

    fig.suptitle(
        "Selection tables behind the simulator: measured FDS 2-D matrix and "
        "PED width ladder (failed FDS runs by-window projected)",
        fontsize=13,
    )
    fig.savefig(OUT_PATH, dpi=150)
    print(f"wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
