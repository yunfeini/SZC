#!/usr/bin/env python3
"""Scheduling-performance visualisation for the fds2foam and pedestrian suites.

Includes finished-but-failed runs, drawn separately from passed ones.

fds2foam:   fds_*/output/results/acceptance_run/manifest.json (+ solver logs)
pedestrian: ped_cores_*/output/attempt-*/result.json

Writes two figures and two CSV tables under <root>/schedule_plots/:
  fds2foam_schedule.png      wall breakdown, solver busy time, coupling progress,
                             plus trends vs FDS ranks: projected wall, FDS time
                             per window, solver speedup (failed runs as red x)
  fds2foam_schedule_3d.png   the OF-ranks x FDS-ranks grid in 3D: projected
                             wall and FDS time per window (bars) + surface
  pedestrian_schedule.png    wall vs cores (+ fit), speedup, utilisation,
                             efficiency; failed attempts as red crosses
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from mpl_toolkits.mplot3d import proj3d

OF_COLOR = "#4c78a8"
FDS_COLOR = "#f58518"
PREP_COLOR = "#b0b0b0"
PASS_COLOR = "#54a24b"
FAIL_COLOR = "#d62728"


OF_TIME_RE = re.compile(r"ExecutionTime\s*=\s*([\d.]+)\s*s\s+ClockTime\s*=\s*([\d.]+)\s*s")
WINDOW_RE = re.compile(r"observed (\d+), expected (\d+)")


def local_output_path(directory: Path, container_path: str) -> Path | None:
    marker = "/output/"
    if not container_path or marker not in container_path:
        return None
    return directory / "output" / container_path.split(marker, 1)[1]


def last_openfoam_clock(directory: Path, manifest: dict) -> tuple[float, float] | None:
    log_path = (manifest.get("participants", {}).get("openfoam") or {}).get("log_path") or ""
    local = local_output_path(directory, log_path)
    if local is None or not local.is_file():
        return None
    last = None
    with local.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            match = OF_TIME_RE.search(line)
            if match:
                last = (float(match.group(1)), float(match.group(2)))
    return last


def coupling_windows(directory: Path, manifest: dict) -> tuple[int | None, int]:
    expected = (manifest.get("coupling") or {}).get("max_time_windows") or 120
    observed = None
    for issue in manifest.get("issues") or []:
        detail = str(issue.get("detail", ""))
        match = WINDOW_RE.search(detail)
        if match and "window_incomplete" in detail:
            observed = int(match.group(1))
            expected = int(match.group(2))
            break
    if observed is None:
        log_path = (manifest.get("participants", {}).get("fds") or {}).get("log_path") or ""
        local = local_output_path(directory, log_path)
        if manifest.get("status") == "passed":
            observed = expected
        elif local is not None and local.is_file():
            with local.open(encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    match = re.search(r"time-window (\d+) \(max: (\d+)\)", line)
                    if match:
                        observed = max(0, int(match.group(1)) - 1)
                        expected = int(match.group(2))
    return observed, expected


def failure_reason(directory: Path, manifest: dict) -> str:
    participants = manifest.get("participants") or {}
    if (participants.get("fds") or {}).get("timed_out") or (participants.get("openfoam") or {}).get("timed_out"):
        return "timeout"
    log_path = (participants.get("fds") or {}).get("log_path") or ""
    local = local_output_path(directory, log_path)
    if local is not None and local.is_file():
        with local.open(encoding="utf-8", errors="replace") as handle:
            if any("Numerical Instability" in line for line in handle):
                return "FDS numerical instability"
    return manifest.get("status", "failed")


def load_fds(root: Path) -> list[dict]:
    rows = []
    for directory in sorted(root.glob("fds_*")):
        if not directory.is_dir():
            continue
        manifest_path = directory / "output/results/acceptance_run/manifest.json"
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        par = manifest.get("parallelism") or {}
        perf = par.get("compute_performance") or {}
        passed = manifest.get("status") == "passed"
        clock = last_openfoam_clock(directory, manifest)
        windows_obs, windows_exp = coupling_windows(directory, manifest)
        wall_total = float(par.get("wall_total_s") or 0.0)
        fds_wall = float(par.get("fds_solver_wall_s") or 0.0)
        projected = wall_total * windows_exp / windows_obs if windows_obs else None
        per_window = fds_wall / windows_obs if windows_obs else None
        rows.append(
            {
                "dir": directory.name,
                "status": manifest.get("status", "unknown"),
                "passed": passed,
                "reason": "ok" if passed else failure_reason(directory, manifest),
                "windows_obs": windows_obs,
                "windows_exp": windows_exp,
                "of_ranks": par.get("openfoam_mpi_ranks"),
                "fds_ranks": par.get("fds_mpi_ranks"),
                "prep_s": float(par.get("wall_preparation_s") or 0.0),
                "of_wall_s": float(par.get("openfoam_solver_wall_s") or 0.0),
                "fds_wall_s": fds_wall,
                "wall_total_s": wall_total,
                "wall_projected_120_s": projected,
                "fds_s_per_window": per_window,
                "load_balance": par.get("load_balance_ratio") if passed else None,
                "compute_imbalance": perf.get("compute_imbalance_ratio") if passed else None,
                "of_active_fraction": (clock[0] / clock[1]) if clock and clock[1] else None,
                "of_clock_s": clock[1] if clock else None,
            }
        )
    rows.sort(key=lambda row: (row["fds_ranks"] or 0, row["of_ranks"] or 0))
    return rows


def load_pedestrian(root: Path) -> dict[int, dict]:
    per_core: dict[int, dict] = {}
    for directory in sorted(root.glob("ped_cores_*")):
        if not directory.is_dir():
            continue
        try:
            cores = int(directory.name.rsplit("_", 1)[-1])
        except ValueError:
            continue
        entry = per_core.setdefault(
            cores,
            {
                "passed_walls": [],
                "passed_cpus": [],
                "failed": [],
                "populations": set(),
            },
        )
        for result in sorted(directory.glob("output/attempt-*/result.json")):
            try:
                data = json.loads(result.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            usage = data.get("engine_rusage") or {}
            wall = data.get("wall_seconds")
            population = (data.get("config") or {}).get("population")
            if population is not None:
                entry["populations"].add(population)
            cpu = float(usage.get("user_seconds") or 0.0) + float(usage.get("system_seconds") or 0.0)
            if data.get("status") != "passed" or wall is None:
                entry["failed"].append(
                    {
                        "wall": float(wall) if wall is not None else math.nan,
                        "cpu": cpu if usage else math.nan,
                        "message": data.get("message") or data.get("status") or "failed",
                    }
                )
                continue
            entry["passed_walls"].append(float(wall))
            entry["passed_cpus"].append(cpu)
    return {cores: entry for cores, entry in per_core.items() if entry["passed_walls"] or entry["failed"]}


def mark_failed(bars, rows) -> None:
    for patch, row in zip(bars, rows):
        if not row["passed"]:
            patch.set_hatch("//")
            patch.set_edgecolor(FAIL_COLOR)
            patch.set_linewidth(1.0)


def failure_legend() -> list[Patch]:
    return [
        Patch(facecolor=PASS_COLOR, label="passed"),
        Patch(facecolor="white", edgecolor=FAIL_COLOR, hatch="//", label="finished but failed"),
    ]


def plot_fds(rows: list[dict], out_path: Path) -> None:
    labels = [f"OF{row['of_ranks']}/FDS{row['fds_ranks']}" for row in rows]
    tick_positions = list(range(len(rows)))
    width = 0.38
    fig, axes = plt.subplots(2, 3, figsize=(19.5, 10.5))
    fig.suptitle("fds2foam scheduling performance (finished runs, hatched / x = failed)", fontsize=13)

    ax = axes[0][0]
    prep_h = [row["prep_s"] / 3600 for row in rows]
    solve_h = [(row["wall_total_s"] - row["prep_s"]) / 3600 for row in rows]
    prep_bars = ax.bar(labels, prep_h, color=PREP_COLOR, label="preparation")
    solve_bars = ax.bar(labels, solve_h, bottom=prep_h, color=OF_COLOR, alpha=0.45, label="solver (wall)")
    mark_failed(prep_bars, rows)
    mark_failed(solve_bars, rows)
    for index, row in enumerate(rows):
        ax.text(index, row["wall_total_s"] / 3600, f"{row['wall_total_s'] / 3600:.1f}h",
                ha="center", va="bottom", fontsize=9)
    top = max(row["wall_total_s"] / 3600 for row in rows)
    ax.set_ylim(0, top * 1.18)
    ax.set_title("Total wall time per configuration")
    ax.set_ylabel("hours")
    ax.legend(loc="upper right")
    ax.grid(axis="y", alpha=0.3)
    ax.tick_params(axis="x", rotation=30)

    ax = axes[0][1]
    # 通过作业的 OF 值是实际求解时间；失败作业记的是进程存活时间，口径不可比，故只画通过作业
    of_busy = [row["of_wall_s"] / 3600 if row["passed"] else float("nan") for row in rows]
    fds_busy = [row["fds_wall_s"] / 3600 for row in rows]
    of_bars = ax.bar([p - width / 2 for p in tick_positions], of_busy, width, color=OF_COLOR, label="OpenFOAM solver")
    fds_bars = ax.bar([p + width / 2 for p in tick_positions], fds_busy, width, color=FDS_COLOR, label="FDS solver")
    mark_failed(of_bars, rows)
    mark_failed(fds_bars, rows)
    for index, row in enumerate(rows):
        total = row["wall_total_s"] or 1.0
        if row["passed"]:
            ax.text(index - width / 2, row["of_wall_s"] / 3600,
                    f"{100 * row['of_wall_s'] / total:.1f}%", ha="center", va="bottom", fontsize=8)
        else:
            ax.text(index - width / 2, 0.5, "n/a", ha="center", va="bottom", fontsize=8, color=FAIL_COLOR)
        ax.text(index + width / 2, row["fds_wall_s"] / 3600,
                f"{100 * row['fds_wall_s'] / total:.1f}%", ha="center", va="bottom", fontsize=8)
    ax.set_xticks(tick_positions, labels, rotation=30)
    ax.set_title("Solver busy time (OpenFOAM n/a for failed runs)")
    ax.set_ylabel("hours")
    top = max(max(row["of_wall_s"] for row in rows), max(row["fds_wall_s"] for row in rows)) / 3600
    ax.set_ylim(0, top * 1.18)
    ax.legend(loc="upper right")
    ax.grid(axis="y", alpha=0.3)

    ax = axes[0][2]
    progress = [
        (100.0 * row["windows_obs"] / row["windows_exp"])
        if row["windows_obs"] is not None and row["windows_exp"] else 0.0
        for row in rows
    ]
    colors = [PASS_COLOR if row["passed"] else FAIL_COLOR for row in rows]
    ax.bar(tick_positions, progress, color=colors, alpha=0.85)
    for index, row in enumerate(rows):
        windows = f"{row['windows_obs']}/{row['windows_exp']}" if row["windows_obs"] is not None else "?"
        ax.text(index, progress[index] + 2, windows, ha="center", va="bottom", fontsize=8)
        if not row["passed"]:
            ax.text(index, progress[index] / 2, row["reason"], ha="center", va="center",
                    fontsize=7.5, rotation=90, color="white")
    ax.set_xticks(tick_positions, labels, rotation=30)
    ax.set_ylim(0, 112)
    ax.set_title("Coupling progress (windows completed)")
    ax.set_ylabel("% of planned windows")
    ax.legend(handles=failure_legend(), loc="lower right", fontsize=9)
    ax.grid(axis="y", alpha=0.3)

    # 下排：随 FDS ranks 变化的二维趋势；失败运行用红 x，其数值按已完成窗口折算
    trend_rows = [row for row in rows
                  if row["fds_ranks"] is not None and row["of_ranks"] is not None
                  and row["windows_obs"]]
    of_values = sorted({row["of_ranks"] for row in trend_rows})
    palette = ["#1f77b4", "#ff7f0e", "#2ca02c", "#9467bd"]
    of_colors = {of_ranks: palette[index % len(palette)] for index, of_ranks in enumerate(of_values)}
    fds_rank_values = sorted({row["fds_ranks"] for row in trend_rows})
    x_limits = (fds_rank_values[0] * 0.78, fds_rank_values[-1] * 1.16)

    def projected_wall_h(row: dict) -> float:
        return row["wall_total_s"] / 3600.0 * row["windows_exp"] / row["windows_obs"]

    def fds_s_per_window(row: dict) -> float:
        return row["fds_wall_s"] / row["windows_obs"]

    def series_by_of():
        for of_ranks in of_values:
            yield of_ranks, sorted((row for row in trend_rows if row["of_ranks"] == of_ranks),
                                   key=lambda item: item["fds_ranks"])

    def style_trend_axis(axis, title, ylabel, legend_loc="upper right"):
        handles, legend_labels = axis.get_legend_handles_labels()
        handles.append(Line2D([], [], color=FAIL_COLOR, marker="x", linestyle="none",
                              markersize=8, label="failed run"))
        legend_labels.append("failed run")
        axis.set_xticks(fds_rank_values, [str(value) for value in fds_rank_values])
        axis.set_xlim(*x_limits)
        axis.set_xlabel("FDS MPI ranks")
        axis.set_ylabel(ylabel)
        axis.set_title(title)
        axis.legend(handles, legend_labels, fontsize=8, loc=legend_loc)
        axis.margins(y=0.12)
        axis.grid(alpha=0.3)

    def annotate_grouped(axis, points: list[tuple[float, float, str]], gap: float = 13.0) -> None:
        by_x: dict[float, list[tuple[float, str]]] = {}
        for x, y, label in points:
            by_x.setdefault(x, []).append((y, label))
        for x, items in by_x.items():
            items.sort()
            on_left = x == fds_rank_values[0]
            for index, (y, label) in enumerate(items):
                dy = (index - (len(items) - 1) / 2) * gap
                axis.annotate(label, (x, y), textcoords="offset points",
                              xytext=(-9 if on_left else 9, dy), va="center",
                              ha="right" if on_left else "left", fontsize=8)

    ax = axes[1][0]
    wall_points = []
    for of_ranks, series in series_by_of():
        color = of_colors[of_ranks]
        xs = [row["fds_ranks"] for row in series]
        ys = [projected_wall_h(row) for row in series]
        ax.plot(xs, ys, color=color, alpha=0.55, linewidth=1.6, label=f"OpenFOAM {of_ranks} rank(s)")
        for row, x, y in zip(series, xs, ys):
            if row["passed"]:
                ax.scatter(x, y, color=color, s=52, zorder=4)
                wall_points.append((x, y, f"{y:.1f}h"))
            else:
                ax.scatter(x, y, marker="x", color=FAIL_COLOR, s=80, zorder=5)
                wall_points.append((x, y, f"{y:.1f}h*"))
    annotate_grouped(ax, wall_points)
    style_trend_axis(ax, "Wall to finish 120 windows vs FDS ranks", "hours")
    ax.text(0.5, 0.03, "* failed run, projected = wall x 120 / completed windows",
            transform=ax.transAxes, ha="center", fontsize=8, color="gray")

    ax = axes[1][1]
    window_points = []
    for of_ranks, series in series_by_of():
        color = of_colors[of_ranks]
        xs = [row["fds_ranks"] for row in series]
        ys = [fds_s_per_window(row) for row in series]
        ax.plot(xs, ys, color=color, alpha=0.55, linewidth=1.6, label=f"OpenFOAM {of_ranks} rank(s)")
        for row, x, y in zip(series, xs, ys):
            if row["passed"]:
                ax.scatter(x, y, color=color, s=52, zorder=4)
            else:
                ax.scatter(x, y, marker="x", color=FAIL_COLOR, s=80, zorder=5)
            window_points.append((x, y, f"{y:.0f}s"))
    annotate_grouped(ax, window_points)
    style_trend_axis(ax, "FDS solver time per coupling window", "seconds / window")
    ax.text(0.5, 0.03, "failed runs: averaged over completed windows",
            transform=ax.transAxes, ha="center", fontsize=8, color="gray")

    ax = axes[1][2]
    base_rank = fds_rank_values[0]
    speedup_points = []
    for of_ranks, series in series_by_of():
        color = of_colors[of_ranks]
        by_rank = {row["fds_ranks"]: row for row in series}
        if base_rank not in by_rank:
            continue
        base = fds_s_per_window(by_rank[base_rank])
        xs = [base_rank]
        ys = [1.0]
        ax.plot(xs, ys, marker="o", color=color, alpha=0.85, linewidth=1.4,
                label=f"OpenFOAM {of_ranks} rank(s)")
        for fds_ranks in fds_rank_values[1:]:
            row = by_rank.get(fds_ranks)
            if row is None:
                continue
            speedup = base / fds_s_per_window(row)
            ax.plot([xs[-1], fds_ranks], [ys[-1], speedup], color=color, alpha=0.55, linewidth=1.6)
            if row["passed"]:
                ax.scatter(fds_ranks, speedup, color=color, s=52, zorder=4)
            else:
                ax.scatter(fds_ranks, speedup, marker="x", color=FAIL_COLOR, s=80, zorder=5)
            speedup_points.append((fds_ranks, speedup,
                                   f"{speedup:.2f}x (eff {speedup / (fds_ranks / base_rank):.2f})"))
            xs.append(fds_ranks)
            ys.append(speedup)
    annotate_grouped(ax, speedup_points, gap=12.0)
    ideal_x = [base_rank, fds_rank_values[-1]]
    ax.plot(ideal_x, [rank / base_rank for rank in ideal_x], linestyle="--", color="gray", label="ideal linear")
    style_trend_axis(ax, "FDS solver speedup vs FDS ranks", "speedup per window", legend_loc="upper left")
    speedup_top = max((value for _, value, _ in speedup_points), default=2.0)
    ax.set_ylim(0.85, speedup_top * 1.14)
    ax.text(0.5, 0.03, "baseline: same OpenFOAM setting at the fewest FDS ranks",
            transform=ax.transAxes, ha="center", fontsize=8, color="gray")

    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_fds_3d(rows: list[dict], out_path: Path) -> None:
    trend_rows = [row for row in rows
                  if row["fds_ranks"] is not None and row["of_ranks"] is not None
                  and row["windows_obs"]]
    if not trend_rows:
        return
    fds_values = sorted({row["fds_ranks"] for row in trend_rows})
    of_values = sorted({row["of_ranks"] for row in trend_rows})

    def projected_wall_h(row: dict) -> float:
        return row["wall_total_s"] / 3600.0 * row["windows_exp"] / row["windows_obs"]

    def fds_s_per_window(row: dict) -> float:
        return row["fds_wall_s"] / row["windows_obs"]

    bar_width = 0.5

    def style_axis(axis, title, zlabel):
        axis.set_xticks(range(len(fds_values)), [f"FDS {value}" for value in fds_values])
        axis.set_yticks(range(len(of_values)), [f"OF {value}" for value in of_values])
        axis.set_xlabel("FDS ranks", fontsize=9, labelpad=8)
        axis.set_ylabel("OF ranks", fontsize=9, labelpad=8)
        axis.set_zlabel(zlabel, fontsize=9, labelpad=8)
        axis.set_title(title, fontsize=11)
        axis.view_init(elev=28, azim=-62)
        axis.tick_params(labelsize=8)

    def draw_bars(axis, metric, title, zlabel, fmt):
        style_axis(axis, title, zlabel)
        labels = []
        for row in trend_rows:
            x = fds_values.index(row["fds_ranks"])
            y = of_values.index(row["of_ranks"])
            height = metric(row)
            passed = row["passed"]
            axis.bar3d(x - bar_width / 2, y - bar_width / 2, 0.0, bar_width, bar_width, height,
                       color=OF_COLOR if passed else FAIL_COLOR,
                       alpha=0.85 if passed else 0.55,
                       edgecolor="none" if passed else FAIL_COLOR,
                       linewidth=0 if passed else 1.4,
                       shade=True)
            labels.append((x, y, height, fmt.format(height) + ("" if passed else "*")))
        return labels

    def add_projected_labels(axis, labels):
        # 投影到 2D 叠加标注，避免被前排柱子的深度排序遮住
        projection = axis.get_proj()
        for x, y, z, text in labels:
            x2, y2, _ = proj3d.proj_transform(x, y, z, projection)
            axis.annotate(text, xy=(x2, y2), xycoords="data", xytext=(0, 3),
                          textcoords="offset points", ha="center", va="bottom",
                          fontsize=9, zorder=1000, annotation_clip=False,
                          bbox=dict(boxstyle="round,pad=0.15", facecolor="white",
                                    edgecolor="none", alpha=0.75))

    bar_legend = [
        Patch(facecolor=OF_COLOR, label="passed"),
        Patch(facecolor=FAIL_COLOR, alpha=0.55, label="failed (*)"),
    ]

    fig = plt.figure(figsize=(19.5, 7.6))
    fig.suptitle("fds2foam scheduling over the rank grid (3D view; failed runs in red, * = adjusted value)",
                 fontsize=13)

    axis = fig.add_subplot(1, 3, 1, projection="3d")
    wall_labels = draw_bars(axis, projected_wall_h, "Wall to finish 120 windows", "hours", "{:.1f}h")
    axis.legend(handles=bar_legend, fontsize=8, loc="upper left")
    axis_wall = axis

    axis = fig.add_subplot(1, 3, 2, projection="3d")
    window_labels = draw_bars(axis, fds_s_per_window, "FDS solver time per coupling window", "seconds / window", "{:.0f}s")
    axis.legend(handles=bar_legend, fontsize=8, loc="upper left")
    axis_window = axis

    axis = fig.add_subplot(1, 3, 3, projection="3d")
    style_axis(axis, "FDS time per window (surface)", "seconds / window")
    grid = np.full((len(of_values), len(fds_values)), np.nan)
    for row in trend_rows:
        grid[of_values.index(row["of_ranks"]), fds_values.index(row["fds_ranks"])] = fds_s_per_window(row)
    x_grid, y_grid = np.meshgrid(range(len(fds_values)), range(len(of_values)))
    axis.plot_surface(x_grid, y_grid, grid, color=OF_COLOR, alpha=0.30,
                      edgecolor="gray", linewidth=0.6)
    for row in trend_rows:
        x = fds_values.index(row["fds_ranks"])
        y = of_values.index(row["of_ranks"])
        z = fds_s_per_window(row)
        if row["passed"]:
            axis.scatter(x, y, z, color=PASS_COLOR, s=60, depthshade=False)
        else:
            axis.scatter(x, y, z, marker="x", color=FAIL_COLOR, s=110, depthshade=False)
    axis.legend(handles=[
        Line2D([], [], color=PASS_COLOR, marker="o", linestyle="none", label="passed"),
        Line2D([], [], color=FAIL_COLOR, marker="x", linestyle="none", label="failed"),
    ], fontsize=8, loc="upper left")

    fig.subplots_adjust(left=0.01, right=0.99, top=0.87, bottom=0.10, wspace=0.02)
    fig.text(0.5, 0.02,
             "* failed runs: wall projected to 120 windows (left panel), "
             "FDS time averaged over completed windows (middle/right)",
             ha="center", fontsize=8, color="gray")
    fig.canvas.draw()
    add_projected_labels(axis_wall, wall_labels)
    add_projected_labels(axis_window, window_labels)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_pedestrian(per_core: dict[int, dict], out_path: Path) -> dict:
    cores_list = sorted(per_core)
    wall_mean = [statistics.fmean(per_core[c]["passed_walls"]) for c in cores_list]
    wall_sd = [statistics.stdev(per_core[c]["passed_walls"]) if len(per_core[c]["passed_walls"]) > 1 else 0.0
               for c in cores_list]
    cpu_mean = [statistics.fmean(per_core[c]["passed_cpus"]) for c in cores_list]
    utilization = [cpu / wall for cpu, wall in zip(cpu_mean, wall_mean)]
    baseline = wall_mean[0]
    speedup = [baseline / wall for wall in wall_mean]
    efficiency = [gain / cores for gain, cores in zip(speedup, cores_list)]

    failed_points = [
        (cores, attempt)
        for cores in cores_list
        for attempt in per_core[cores]["failed"]
    ]

    fit = None
    if len(cores_list) >= 3:
        design = np.vstack([np.ones(len(cores_list)), 1.0 / np.asarray(cores_list, dtype=float)]).T
        coefficients, *_ = np.linalg.lstsq(design, np.asarray(wall_mean), rcond=None)
        grid = np.geomspace(min(cores_list), max(cores_list), 200)
        fit = (grid, coefficients[0] + coefficients[1] / grid, float(coefficients[0]), float(coefficients[1]))

    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    populations = set().union(*(entry["populations"] for entry in per_core.values()))
    subtitle = f" ({populations.pop()} agents)" if len(populations) == 1 else ""
    failed_count = len(failed_points)
    failed_note = f", failed attempts: x ({failed_count})" if failed_count else ""
    fig.suptitle(
        f"pedestrian UE scheduling performance{subtitle}"
        f"  |  passed: mean +/- sd{failed_note}",
        fontsize=13,
    )

    ax = axes[0][0]
    ax.errorbar(cores_list, wall_mean, yerr=wall_sd, marker="o", color=OF_COLOR, capsize=4, label="passed mean")
    if fit is not None:
        ax.plot(fit[0], fit[1], linestyle="--", color="gray",
                label=f"fit: {fit[2]:.0f} + {fit[3]:.0f}/n")
    if failed_points:
        ax.scatter([c for c, _ in failed_points], [a["wall"] for _, a in failed_points],
                   marker="x", color=FAIL_COLOR, s=70, zorder=5, label="failed attempt")
    for x, y in zip(cores_list, wall_mean):
        ax.annotate(f"{y:.0f}s", (x, y), textcoords="offset points", xytext=(0, 6), fontsize=8, ha="center")
    ax.set_title("Mean wall time vs CPU allocation")
    ax.set_xlabel("allocated CPUs")
    ax.set_ylabel("seconds")
    ax.set_xscale("log", base=2)
    ax.set_xticks(cores_list, [str(value) for value in cores_list])
    ax.legend(fontsize=8, loc="upper right")
    ax.grid(alpha=0.3)

    ax = axes[0][1]
    ax.plot(cores_list, speedup, marker="o", color=OF_COLOR, label="passed mean")
    if failed_points:
        ax.scatter(
            [c for c, _ in failed_points],
            [baseline / a["wall"] if a["wall"] and not math.isnan(a["wall"]) else math.nan
             for _, a in failed_points],
            marker="x", color=FAIL_COLOR, s=70, zorder=5, label="failed attempt",
        )
    ax.plot(cores_list, cores_list, linestyle="--", color="gray", label="ideal linear")
    ax.set_title("Speedup vs CPU allocation")
    ax.set_xlabel("allocated CPUs")
    ax.set_ylabel(f"speedup over {cores_list[0]} CPU")
    ax.set_xscale("log", base=2)
    ax.set_xticks(cores_list, [str(value) for value in cores_list])
    ax.legend(fontsize=9)
    ax.grid(alpha=0.3)

    ax = axes[1][0]
    ax.plot(cores_list, utilization, marker="o", color=FDS_COLOR, label="passed (cpu seconds / wall)")
    if failed_points:
        failed_util = [
            (a["cpu"] / a["wall"], c)
            for c, a in failed_points
            if a["wall"] and not math.isnan(a["wall"]) and not math.isnan(a["cpu"])
        ]
        ax.scatter([c for _, c in failed_util], [u for u, _ in failed_util],
                   marker="x", color=FAIL_COLOR, s=70, zorder=5, label="failed attempt")
    ax.plot(cores_list, cores_list, linestyle="--", color="gray", label="allocated CPUs")
    ax.set_title("CPU utilisation vs allocation")
    ax.set_xlabel("allocated CPUs")
    ax.set_ylabel("effective cores used")
    ax.set_xscale("log", base=2)
    ax.set_xticks(cores_list, [str(value) for value in cores_list])
    ax.legend(fontsize=9)
    ax.grid(alpha=0.3)

    ax = axes[1][1]
    ax.plot(cores_list, efficiency, marker="o", color=PASS_COLOR, label="passed mean")
    if failed_points:
        ax.scatter(
            [c for c, _ in failed_points],
            [(baseline / a["wall"]) / c if a["wall"] and not math.isnan(a["wall"]) else math.nan
             for c, a in failed_points],
            marker="x", color=FAIL_COLOR, s=70, zorder=5, label="failed attempt",
        )
    ax.set_title("Parallel efficiency (speedup / CPUs)")
    ax.set_xlabel("allocated CPUs")
    ax.set_ylabel("efficiency")
    ax.set_ylim(0, 1.05)
    ax.set_xscale("log", base=2)
    ax.set_xticks(cores_list, [str(value) for value in cores_list])
    ax.legend(fontsize=9)
    ax.grid(alpha=0.3)

    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return {
        "cores": cores_list,
        "wall_mean": wall_mean,
        "wall_sd": wall_sd,
        "cpu_mean": cpu_mean,
        "utilization": utilization,
        "speedup": speedup,
        "efficiency": efficiency,
    }


def write_fds_csv(rows: list[dict], out_path: Path) -> None:
    fields = ["dir", "status", "passed", "reason", "windows_obs", "windows_exp",
              "of_ranks", "fds_ranks", "prep_s", "of_wall_s", "fds_wall_s", "wall_total_s",
              "wall_projected_120_s", "fds_s_per_window",
              "load_balance", "compute_imbalance", "of_active_fraction", "of_clock_s"]
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def write_pedestrian_csv(per_core: dict[int, dict], stats: dict, out_path: Path) -> None:
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["cores", "passed", "failed", "wall_mean_s", "wall_stdev_s",
                         "cpu_mean_s", "utilization", "speedup", "efficiency"])
        for index, cores in enumerate(stats["cores"]):
            writer.writerow([
                cores,
                len(per_core[cores]["passed_walls"]),
                len(per_core[cores]["failed"]),
                round(stats["wall_mean"][index], 1),
                round(stats["wall_sd"][index], 1),
                round(stats["cpu_mean"][index], 1),
                round(stats["utilization"][index], 2),
                round(stats["speedup"][index], 2),
                round(stats["efficiency"][index], 2),
            ])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent,
                        help="workspace containing fds_* and ped_cores_* directories")
    parser.add_argument("--out", type=Path, default=None, help="output directory (default: <root>/schedule_plots)")
    args = parser.parse_args()
    out_dir = args.out or args.root / "schedule_plots"
    out_dir.mkdir(parents=True, exist_ok=True)

    fds_rows = load_fds(args.root)
    if fds_rows:
        plot_fds(fds_rows, out_dir / "fds2foam_schedule.png")
        plot_fds_3d(fds_rows, out_dir / "fds2foam_schedule_3d.png")
        write_fds_csv(fds_rows, out_dir / "fds2foam_schedule.csv")
        passed = sum(1 for row in fds_rows if row["passed"])
        print(f"fds2foam: {len(fds_rows)} finished configuration(s), {passed} passed, {len(fds_rows) - passed} failed")
        for row in fds_rows:
            windows = f"{row['windows_obs']}/{row['windows_exp']}" if row["windows_obs"] is not None else "?"
            of_busy = (f"{100 * row['of_wall_s'] / (row['wall_total_s'] or 1):.1f}%"
                       if row["passed"] else "n/a")
            projected = (f" proj120={row['wall_projected_120_s'] / 3600:.1f}h"
                         if row["wall_projected_120_s"] else "")
            print(f"  {row['dir']}: status={row['status']} ({row['reason']}) windows={windows} "
                  f"OF={row['of_ranks']} FDS={row['fds_ranks']} total={row['wall_total_s'] / 3600:.1f}h"
                  f"{projected} "
                  f"OF busy={of_busy} "
                  f"FDS busy={100 * row['fds_wall_s'] / (row['wall_total_s'] or 1):.1f}%")
    else:
        print("fds2foam: no manifest.json found, skipped")

    per_core = load_pedestrian(args.root)
    if per_core:
        stats = plot_pedestrian(per_core, out_dir / "pedestrian_schedule.png")
        write_pedestrian_csv(per_core, stats, out_dir / "pedestrian_schedule.csv")
        print(f"pedestrian: {len(per_core)} CPU configuration(s)")
        for index, cores in enumerate(stats["cores"]):
            failed = len(per_core[cores]["failed"])
            print(f"  {cores} CPU: passed={len(per_core[cores]['passed_walls'])} failed={failed} "
                  f"wall={stats['wall_mean'][index]:.1f}s speedup={stats['speedup'][index]:.2f} "
                  f"efficiency={stats['efficiency'][index]:.2f} util={stats['utilization'][index]:.2f}")
    else:
        print("pedestrian: no attempt results found yet, skipped")

    print(f"figures and CSVs written to {out_dir}")


if __name__ == "__main__":
    main()
