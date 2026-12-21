"""128-core split-objective views, with Pareto panels.

Figure 1 split_fds_utilization_128.png (2x2): utilization / throughput / e2e vs
load, plus the utilization-vs-e2e Pareto at the top load.
Figure 2 split_ped_slo_128.png (2x2): SLO attainment and e2e at 600 s and 900 s.
Figure 3 split_pareto_128.png: FDS Pareto (util vs e2e at top load) next to the
PED width-vs-attainment Pareto at 8x, one panel per SLO.
"""

from __future__ import annotations

import argparse
import csv
import os
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import FuncFormatter

import plot_split_objectives as base

ROOT = Path(__file__).resolve().parent
FDS_CSV = Path(os.environ.get("SPLIT_FDS_CSV", str(ROOT / "split_fds_utilization_128.csv")))
PED_CSV = Path(os.environ.get("SPLIT_PED_CSV", str(ROOT / "split_ped_slo_128.csv")))
OUT_FDS = Path(os.environ.get("SPLIT_FDS_OUT", str(ROOT / "split_fds_utilization_128.png")))
OUT_PED = Path(os.environ.get("SPLIT_PED_OUT", str(ROOT / "split_ped_slo_128.png")))
OUT_PARETO = Path(os.environ.get("SPLIT_PARETO_OUT", str(ROOT / "split_pareto_128.png")))
PED_PARETO_LOAD = 8.0

FDS_STYLE = base.FDS_STYLE
PED_STYLE = base.PED_STYLE


def rows_of(path: Path) -> list[dict]:
    with path.open(newline="") as fh:
        return list(csv.DictReader(fh))


def mean_by(rows, key, fields):
    buckets = defaultdict(list)
    for r in rows:
        buckets[key(r)].append(r)
    return {
        k: {f: float(np.mean([float(r[f]) for r in rs])) for f in fields}
        for k, rs in buckets.items()
    }


def frontier(points):
    """(x, y) with x minimized, y maximized -> non-dominated staircase."""
    pts = sorted(points)
    out = []
    best = -np.inf
    for x, y in pts:
        if y > best + 1e-12:
            out.append((x, y))
            best = y
    return out


def load_fds_dpp(path: Path):
    if not path.exists():
        return None
    rows = rows_of(path)
    stat = mean_by(rows, lambda r: (r["policy"], float(r["loadx"])),
                   ("util", "e2e_mean_h", "throughput_per_h", "mean_of", "mean_fds"))
    vcost = {r["policy"]: float(r["vcost"]) for r in rows}
    return {"stat": stat, "order": sorted(vcost, key=vcost.get)}


def load_ped_dpp(path: Path):
    if not path.exists():
        return None
    rows = rows_of(path)
    return mean_by(rows, lambda r: (float(r["ped_deadline_s"]), float(r["loadx"])),
                   ("qos_frac", "e2e_mean_s", "mean_width", "util"))


def overlay_fds_dpp(ax, dpp, loadx):
    if dpp is None:
        return
    pts = [(dpp["stat"][(v, loadx)]["e2e_mean_h"], dpp["stat"][(v, loadx)]["util"])
           for v in dpp["order"] if (v, loadx) in dpp["stat"]]
    if not pts:
        return
    ax.plot([p[0] for p in pts], [p[1] for p in pts], color="#111111", lw=1.0,
            ls="-", marker="D", ms=5, mfc="white", mec="#111111", zorder=4,
            label="DPP V sweep (v05\u2192v100)")
    ax.annotate("DPP", pts[0], textcoords="offset points", xytext=(7, 5),
                fontsize=9, fontweight="bold", color="#111111")


# ------------------------------------------------------------------ FDS 128
def draw_fds(rows, dpp=None):
    total = float(rows[0].get("total_cores") or 64)
    loads = sorted({float(r["loadx"]) for r in rows})
    modes = sorted({(int(r["of"]), int(r["fds"])) for r in rows})
    fields = ("util", "throughput_per_h", "e2e_mean_h", "ceiling", "cores", "wall_h")
    stat = mean_by(rows, lambda r: ((int(r["of"]), int(r["fds"])), float(r["loadx"])), fields)
    passed = {
        (int(r["of"]), int(r["fds"])): str(r["passed"]).lower() in ("true", "1")
        for r in rows
    }
    top_load = loads[-1]

    fig, axes = plt.subplots(2, 2, figsize=(18.5, 11.6), sharex=False)
    ax_u, ax_t, ax_e, ax_p = axes.flat
    handles = []
    for mode in modes:
        st = FDS_STYLE[mode]
        c = stat[(mode, loads[0])]["cores"]
        wall = stat[(mode, loads[0])]["wall_h"]
        ceil = stat[(mode, loads[0])]["ceiling"]
        tag = f"OF{mode[0]}/FDS{mode[1]} ({c:.0f}c, {wall:.1f}h, ceil {ceil*100:.1f}%)"
        if not passed[mode]:
            tag += " *"
        lw = 2.4 if mode in ((1, 16), (2, 32), (2, 8)) else 1.5
        xs = [ld for ld in loads if (mode, ld) in stat]
        (ln,) = ax_u.plot(xs, [stat[(mode, ld)]["util"] for ld in xs], lw=lw,
                          label=tag, **st)
        handles.append(ln)
        ax_u.axhline(ceil, color=st["color"], lw=0.8, ls=":", alpha=0.45)
        ax_t.plot(xs, [stat[(mode, ld)]["throughput_per_h"] for ld in xs], lw=lw, **st)
        ax_e.plot(xs, [stat[(mode, ld)]["e2e_mean_h"] for ld in xs], lw=lw, **st)

    ax_u.set_ylabel("achieved cluster utilization")
    ax_u.set_title(f"FDS alone on {total:.0f} cores: utilization vs offered load\n"
                   "(dotted = packing ceiling floor(N/c)*c/N)")
    ax_t.set_ylabel("FDS throughput (jobs / h)")
    ax_t.set_title("throughput: capacity = floor(N/c) slots / wall")
    ax_e.set_yscale("log")
    ax_e.set_ylabel("mean FDS e2e (h, log)")
    ax_e.set_title("e2e time: overload queueing by mode")
    for ax in (ax_u, ax_t, ax_e):
        ax.set_xscale("log", base=2)
        ax.set_xticks(loads)
        ax.set_xticklabels([f"{v:g}" for v in loads], rotation=45, ha="right", fontsize=8.5)
        ax.set_xlabel("offered load (x base FDS lambda)")
        ax.grid(alpha=0.3, which="both")
    ax_u.set_ylim(0.03, 1.03)

    order = sorted(modes, key=lambda m: stat[(m, top_load)]["e2e_mean_h"])
    for mode in order:
        st = FDS_STYLE[mode]
        x = stat[(mode, top_load)]["e2e_mean_h"]
        y = stat[(mode, top_load)]["util"]
        ax_p.scatter([x], [y], s=120, marker="o",
                     facecolor=st["color"], edgecolor="white", zorder=3)
        ax_p.annotate(f"({mode[0]},{mode[1]})", (x, y), textcoords="offset points",
                      xytext=(6, 5), fontsize=8.5, color=st["color"])
    pts = [(stat[(m, top_load)]["e2e_mean_h"], stat[(m, top_load)]["util"])
           for m in modes]
    fr = frontier(pts)
    ax_p.step([p[0] for p in fr], [p[1] for p in fr], where="post",
              color="#111111", lw=1.6, ls="--", label="Pareto frontier")
    ax_p.set_xscale("log")
    fmt = FuncFormatter(lambda v, _: f"{v:.0f}")
    ax_p.xaxis.set_major_formatter(fmt)
    ax_p.xaxis.set_minor_formatter(fmt)
    ax_p.tick_params(axis="x", which="minor", labelsize=8.5)
    ax_p.set_xlabel(f"mean FDS e2e at {top_load:g}x (h, log; lower better)")
    ax_p.set_ylabel("achieved cluster utilization (higher better)")
    ax_p.set_title(f"Pareto at {top_load:g}x: utilization vs latency")
    ax_p.grid(alpha=0.3, which="both")
    overlay_fds_dpp(ax_p, dpp, top_load)
    ax_p.legend(loc="lower left", fontsize=9, frameon=False)

    fig.legend(handles=handles, loc="upper center", ncol=5, frameon=False,
               bbox_to_anchor=(0.5, 1.05), fontsize=8.8)
    fig.suptitle(f"FDS objective on {total:.0f} cores: maximize cluster utilization "
                 "(* = run flagged in schedule table; all modes admitted)",
                 y=1.09, fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT_FDS, dpi=165, bbox_inches="tight")
    print(f"wrote {OUT_FDS}")
    return stat, loads, modes, top_load


# ------------------------------------------------------------------ PED 128
def draw_ped(rows, dpp=None):
    total = float(rows[0].get("total_cores") or 64)
    fields = ("qos_frac", "e2e_mean_s", "mean_width", "wait_mean_s", "util")
    stat = mean_by(rows, lambda r: (r["policy"], float(r["ped_deadline_s"]), float(r["loadx"])), fields)
    loads = sorted({float(r["loadx"]) for r in rows})
    policies = [f"w{w}" for w in (1, 8, 16, 24, 32, 48)] + ["dyn", "edf"]

    fig, axes = plt.subplots(2, 2, figsize=(16.0, 10.2))
    (q6, q9), (e6, e9) = axes
    handles = []
    for pol in policies:
        st = PED_STYLE[pol]
        lw = 2.4 if pol in ("w1", "w48", "dyn") else 1.5
        for ax_q, slo in ((q6, 600.0), (q9, 900.0)):
            xs = [ld for ld in loads if (pol, slo, ld) in stat]
            (ln,) = ax_q.plot(xs, [stat[(pol, slo, ld)]["qos_frac"] for ld in xs],
                              lw=lw, **st, label=pol)
            if slo == 600.0:
                handles.append(ln)
        for ax_e_, slo in ((e6, 600.0), (e9, 900.0)):
            xs = [ld for ld in loads if (pol, slo, ld) in stat]
            ax_e_.plot(xs, [stat[(pol, slo, ld)]["e2e_mean_s"] for ld in xs], lw=lw, **st)

    for ax, slo in ((q6, 600.0), (q9, 900.0)):
        ax.set_xscale("log", base=2)
        ax.set_xticks(loads)
        ax.set_xticklabels([f"{v:g}" for v in loads])
        ax.set_ylim(-0.02, 1.03)
        ax.set_ylabel("PED SLO attainment")
        ax.set_title(f"PED alone on {total:.0f} cores, SLO {slo:.0f} s: attainment vs load")
        ax.grid(alpha=0.3)
        ax.axhline(0.9, color="#999999", lw=0.8, ls=":")
    for ax, slo in ((e6, 600.0), (e9, 900.0)):
        ax.set_xscale("log", base=2)
        ax.set_xticks(loads)
        ax.set_xticklabels([f"{v:g}" for v in loads])
        ax.set_yscale("log")
        ax.set_xlabel("offered load (x base PED lambda)")
        ax.set_ylabel("mean PED e2e (s, log)")
        ax.grid(alpha=0.3, which="both")
    e6.set_title("e2e at 600 s: fixed widths explode under overload")
    e9.set_title("e2e at 900 s: w1 stays flat; wide modes queue out")

    dpp_handle = None
    if dpp is not None:
        dpp_style = dict(ls="none", marker="D", ms=4.5, mfc="white", mec="#111111",
                         mew=1.0, zorder=5)
        for ax_q, slo in ((q6, 600.0), (q9, 900.0)):
            xs = [ld for ld in loads if (slo, ld) in dpp]
            if xs:
                (ln,) = ax_q.plot(xs, [dpp[(slo, ld)]["qos_frac"] for ld in xs],
                                  label="DPP", **dpp_style)
                if slo == 600.0:
                    dpp_handle = ln
        for ax_e_, slo in ((e6, 600.0), (e9, 900.0)):
            xs = [ld for ld in loads if (slo, ld) in dpp]
            if xs:
                ax_e_.plot(xs, [dpp[(slo, ld)]["e2e_mean_s"] for ld in xs], **dpp_style)
        if dpp_handle is not None:
            handles.append(dpp_handle)

    best6 = max(((stat[(p, 600.0, ld)]["qos_frac"], p, ld)
                 for p in policies for ld in loads if (p, 600.0, ld) in stat))
    w1_hi6 = stat[("w1", 600.0, loads[-1])]["qos_frac"]
    w1_hi9 = stat[("w1", 900.0, loads[-1])]["qos_frac"]
    q6.text(0.97, 0.03, f"best 600 s attainment anywhere: {best6[0]:.2f} ({best6[1]} at {best6[2]:g}x)\n"
            f"w1 at {loads[-1]:g}x: {w1_hi6:.2f} (600 s) / {w1_hi9:.2f} (900 s);  edf = dyn",
            transform=q6.transAxes, fontsize=8.8, ha="right", va="bottom", color="#333333",
            bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="#cccccc", alpha=0.9))
    w1_lo9 = min(stat[("w1", 900.0, ld)]["qos_frac"] for ld in loads)

    def holds(pol):
        good = [ld for ld in loads if (pol, 900.0, ld) in stat
                and stat[(pol, 900.0, ld)]["qos_frac"] >= 0.5]
        return f"{max(good):g}x" if good else "n/a"

    q9.text(0.97, 0.03, f"w1: {w1_lo9:.2f}-{w1_hi9:.2f} at every load (cap {int(total)} slots)\n"
            f"w8 / w16 / w24 stay >=0.5 up to {holds('w8')} / {holds('w16')} / {holds('w24')}"
            + ("\nDPP (diamonds) rides dyn/edf: same width rule, no FDS to gate"
               if dpp is not None else ""),
            transform=q9.transAxes, fontsize=8.8, ha="right", va="bottom", color="#333333",
            bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="#cccccc", alpha=0.9))

    fig.legend(handles=handles, loc="upper center", ncol=9 if dpp is not None else 8,
               frameon=False, bbox_to_anchor=(0.5, 1.03), fontsize=9)
    fig.suptitle(f"PED objective on {total:.0f} cores: SLO attainment "
                 "(fixed widths in colour; dyn/edf are slack rules)",
                 y=1.06, fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT_PED, dpi=165, bbox_inches="tight")
    print(f"wrote {OUT_PED}")
    return stat, loads


# ------------------------------------------------------------------ Pareto fig
def draw_pareto(fds_stat, fds_modes, fds_top, ped_stat, ped_loads,
                dpp_fds=None, dpp_ped=None):
    rows = rows_of(FDS_CSV)
    total = float(rows[0].get("total_cores") or 64)
    fig, (ax_f, ax_6, ax_9) = plt.subplots(1, 3, figsize=(19.0, 6.2))

    for mode in fds_modes:
        st = FDS_STYLE[mode]
        x = fds_stat[(mode, fds_top)]["e2e_mean_h"]
        y = fds_stat[(mode, fds_top)]["util"]
        ax_f.scatter([x], [y], s=130, marker="o",
                     facecolor=st["color"], edgecolor="white", zorder=3)
        ax_f.annotate(f"({mode[0]},{mode[1]})", (x, y), textcoords="offset points",
                      xytext=(6, 5), fontsize=9, color=st["color"])
    fr = frontier([(fds_stat[(m, fds_top)]["e2e_mean_h"],
                    fds_stat[(m, fds_top)]["util"]) for m in fds_modes])
    ax_f.step([p[0] for p in fr], [p[1] for p in fr], where="post",
              color="#111111", lw=1.7, ls="--", label="Pareto frontier")
    ax_f.set_xscale("log")
    fmt = FuncFormatter(lambda v, _: f"{v:.0f}")
    ax_f.xaxis.set_major_formatter(fmt)
    ax_f.xaxis.set_minor_formatter(fmt)
    ax_f.tick_params(axis="x", which="minor", labelsize=8.5)
    ax_f.set_xlabel(f"mean FDS e2e at {fds_top:g}x (h, log; lower better)")
    ax_f.set_ylabel("cluster utilization (higher better)")
    ax_f.set_title(f"FDS on {total:.0f} cores: utilization vs latency at {fds_top:g}x")
    ax_f.grid(alpha=0.3, which="both")
    overlay_fds_dpp(ax_f, dpp_fds, fds_top)
    ax_f.legend(loc="lower left", frameon=False, fontsize=9)

    load = PED_PARETO_LOAD
    policies = [f"w{w}" for w in (1, 8, 16, 24, 32, 48)] + ["dyn", "edf"]
    for ax, slo in ((ax_6, 600.0), (ax_9, 900.0)):
        pts = []
        star_xy = {}
        for pol in ("dyn", "edf"):
            if (pol, slo, load) in ped_stat:
                x = ped_stat[(pol, slo, load)]["mean_width"]
                y = ped_stat[(pol, slo, load)]["qos_frac"]
                star_xy[pol] = (x, y)
        dpp_xy = None
        if dpp_ped is not None and (slo, load) in dpp_ped:
            dpp_xy = (dpp_ped[(slo, load)]["mean_width"],
                      dpp_ped[(slo, load)]["qos_frac"])
        star_names = set(star_xy)
        dpp_merged = False
        for pol in policies:
            if pol in star_names:
                continue
            if (pol, slo, load) not in ped_stat:
                continue
            x = ped_stat[(pol, slo, load)]["mean_width"]
            y = ped_stat[(pol, slo, load)]["qos_frac"]
            st = PED_STYLE[pol]
            ax.scatter([x], [y], s=120, marker="o",
                       facecolor=st["color"], edgecolor="white", zorder=4)
            label = pol
            merged = [s for s, (sx, sy) in star_xy.items()
                      if abs(sx - x) < 0.05 and abs(sy - y) < 0.005]
            for s in merged:
                del star_xy[s]
            if dpp_xy is not None and abs(dpp_xy[0] - x) < 0.05 and abs(dpp_xy[1] - y) < 0.005:
                merged.append("DPP")
                dpp_merged = True
            if merged:
                label += " (= " + " = ".join(merged) + ")"
            offset = (4, -13) if y < 0.01 else (6, 5)
            if slo == 900.0 and pol == "w1":
                offset = (10, -16)
            ax.annotate(label, (x, y), textcoords="offset points",
                        xytext=offset, fontsize=9, color=st["color"])
            pts.append((x, y))
        coincident = None
        for pol in ("dyn", "edf"):
            if pol not in star_xy:
                continue
            x, y = star_xy[pol]
            ax.scatter([x], [y], s=170, marker="*",
                       facecolor=PED_STYLE[pol]["color"], edgecolor="white", zorder=3)
            if coincident is None:
                coincident = (x, y)
        if coincident is not None:
            dx = abs(star_xy["dyn"][0] - star_xy["edf"][0]) if len(star_xy) > 1 else 0.0
            dy = abs(star_xy["dyn"][1] - star_xy["edf"][1]) if len(star_xy) > 1 else 0.0
            text = "dyn = edf" if max(dx, 50 * dy) < 0.5 else "dyn / edf"
            off = (8, -15) if slo == 600.0 else (16, -4)
            ax.annotate(text, coincident, textcoords="offset points",
                        xytext=off, fontsize=9, color=PED_STYLE["dyn"]["color"])
        if dpp_xy is not None and not dpp_merged:
            ax.scatter([dpp_xy[0]], [dpp_xy[1]], s=55, marker="D",
                       facecolor="white", edgecolor="#111111", zorder=5)
            off = (-28, 9) if slo == 600.0 else (6, 7)
            ax.annotate("DPP", dpp_xy, textcoords="offset points",
                        xytext=off, fontsize=9, color="#111111")
        fixed = [p for p in policies if p.startswith("w")]
        xs = [ped_stat[(p, slo, load)]["mean_width"] for p in fixed]
        ys = [ped_stat[(p, slo, load)]["qos_frac"] for p in fixed]
        order = np.argsort(xs)
        ax.plot(np.array(xs)[order], np.array(ys)[order], color="#999999", lw=1.0,
                ls=":", zorder=2)
        fr2 = frontier(pts)
        ax.step([p[0] for p in fr2], [p[1] for p in fr2], where="post",
                color="#111111", lw=1.7, ls="--", label="Pareto frontier (fixed widths)")
        ax.set_xlabel("cores per job (mean PED width; lower better)")
        ax.set_ylabel(f"SLO {slo:.0f} s attainment (higher better)")
        ax.set_title(f"PED on {total:.0f} cores at {load:g}x: width vs attainment")
        ax.set_ylim(-0.05, 1.05)
        ax.set_xlim(-2, 54)
        ax.grid(alpha=0.3)
        ax.legend(loc="upper right" if slo == 600.0 else "center right",
                  frameon=False, fontsize=9)

    fig.suptitle(f"Split-objective Pareto views on {total:.0f} cores",
                 y=1.03, fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT_PARETO, dpi=165, bbox_inches="tight")
    print(f"wrote {OUT_PARETO}")


def main():
    global FDS_CSV, PED_CSV, OUT_FDS, OUT_PED, OUT_PARETO
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", default="_128", help="scale suffix, e.g. _256")
    args = parser.parse_args()
    FDS_CSV = Path(os.environ.get("SPLIT_FDS_CSV")
                   or ROOT / f"split_fds_utilization{args.suffix}.csv")
    PED_CSV = Path(os.environ.get("SPLIT_PED_CSV")
                   or ROOT / f"split_ped_slo{args.suffix}.csv")
    OUT_FDS = Path(os.environ.get("SPLIT_FDS_OUT")
                   or ROOT / f"split_fds_utilization{args.suffix}.png")
    OUT_PED = Path(os.environ.get("SPLIT_PED_OUT")
                   or ROOT / f"split_ped_slo{args.suffix}.png")
    OUT_PARETO = Path(os.environ.get("SPLIT_PARETO_OUT")
                      or ROOT / f"split_pareto{args.suffix}.png")
    fds_rows = rows_of(FDS_CSV)
    ped_rows = rows_of(PED_CSV)
    dpp_fds = load_fds_dpp(Path(os.environ.get("SPLIT_FDS_DPP_CSV")
                                or ROOT / f"split_fds_dpp{args.suffix}.csv"))
    dpp_ped = load_ped_dpp(Path(os.environ.get("SPLIT_PED_DPP_CSV")
                                or ROOT / f"split_ped_dpp{args.suffix}.csv"))
    fds_stat, fds_loads, fds_modes, top = draw_fds(fds_rows, dpp_fds)
    ped_stat, ped_loads = draw_ped(ped_rows, dpp_ped)
    draw_pareto(fds_stat, fds_modes, top, ped_stat, ped_loads, dpp_fds, dpp_ped)


if __name__ == "__main__":
    main()
