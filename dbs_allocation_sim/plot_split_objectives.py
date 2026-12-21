"""Split-objective views: FDS -> cluster utilization, PED -> SLO attainment.

Figure 1 (split_fds_utilization.png): utilization ceiling per 2-D mode + achieved
utilization / throughput / e2e vs offered load, FDS running alone.
Figure 2 (split_ped_slo.png): per-job success vs per-job service time for fixed
PED widths and the slack-driven rules, PED running alone (FDS parked in one slot).
"""

from __future__ import annotations

import csv
import math
import os
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent
FDS_CSV = Path(os.environ.get("SPLIT_FDS_CSV", str(ROOT / "split_fds_utilization.csv")))
PED_CSV = Path(os.environ.get("SPLIT_PED_CSV", str(ROOT / "split_ped_slo.csv")))
OUT_FDS = Path(os.environ.get("SPLIT_FDS_OUT", str(ROOT / "split_fds_utilization.png")))
OUT_PED = Path(os.environ.get("SPLIT_PED_OUT", str(ROOT / "split_ped_slo.png")))

FDS_LOADS = (0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0)
PED_LOADS = (0.5, 1.0, 2.0, 4.0, 8.0, 12.0, 16.0, 24.0)
PED_FIXED = (1, 8, 16, 24, 32, 48)
PED_RULES = ("dyn", "edf")

# sorted by booked cores ascending
FDS_STYLE = {
    (1, 8): dict(color="#1f77b4", marker="o"),
    (2, 8): dict(color="#ff7f0e", marker="s"),
    (4, 8): dict(color="#2ca02c", marker="^"),
    (1, 16): dict(color="#d62728", marker="D"),
    (2, 16): dict(color="#9467bd", marker="v"),
    (4, 16): dict(color="#8c564b", marker="P", ls="--"),
    (1, 32): dict(color="#e377c2", marker="X"),
    (2, 32): dict(color="#17becf", marker="*"),
    (4, 32): dict(color="#7f7f7f", marker="h"),
}
FDS_KEY = {(1, 8), (2, 32), (4, 16)}

PED_STYLE = {
    "w1": dict(color="#1f77b4", marker="o"),
    "w8": dict(color="#ff7f0e", marker="s"),
    "w16": dict(color="#2ca02c", marker="^"),
    "w24": dict(color="#d62728", marker="D"),
    "w32": dict(color="#9467bd", marker="v"),
    "w48": dict(color="#8c564b", marker="P"),
    "dyn": dict(color="#111111", marker="X"),
    "edf": dict(color="#bcbd22", marker="+", ls="--"),
}


def rows_of(path: Path) -> list[dict]:
    with path.open(newline="") as fh:
        return list(csv.DictReader(fh))


def agg(rows, key, fields):
    """group by key -> mean of fields"""
    buckets = defaultdict(list)
    for r in rows:
        buckets[key(r)].append(r)
    out = {}
    for k, rs in buckets.items():
        out[k] = {f: float(np.mean([float(r[f]) for r in rs])) for f in fields}
        out[k]["n"] = len(rs)
    return out


# ---------------------------------------------------------------- FDS figure
def draw_fds(rows):
    fds = [r for r in rows if r["policy"] != "none"]
    modes = sorted({(int(r["of"]), int(r["fds"])) for r in fds})
    fields = ("util", "throughput_per_h", "e2e_mean_h", "e2e_p95_h", "ceiling", "cores", "wall_h")
    stat = agg(fds, lambda r: ((int(r["of"]), int(r["fds"])), float(r["loadx"])), fields)

    loads = sorted({float(r["loadx"]) for r in fds})
    fig, axes = plt.subplots(1, 3, figsize=(19.0, 6.4), sharex=True)

    ax_u, ax_t, ax_e = axes

    legend_handles = []
    for mode in modes:
        st = FDS_STYLE[mode]
        cores = stat[(mode, loads[0])]["cores"]
        wall = stat[(mode, loads[0])]["wall_h"]
        ceil = stat[(mode, loads[0])]["ceiling"]
        passed = next(
            (r.get("passed", "True") for r in fds if (int(r["of"]), int(r["fds"])) == mode),
            "True",
        )
        tag = f"OF{mode[0]}/FDS{mode[1]} ({cores:.0f}c, {wall:.1f}h)"
        if str(passed).lower() in ("false", "0"):
            tag += " *"
        lw = 2.6 if mode in FDS_KEY else 1.6
        alpha = 1.0
        xs = [ld for ld in loads if (mode, ld) in stat]
        u = [stat[(mode, ld)]["util"] for ld in xs]
        t = [stat[(mode, ld)]["throughput_per_h"] for ld in xs]
        e = [stat[(mode, ld)]["e2e_mean_h"] for ld in xs]
        (ln,) = ax_u.plot(xs, u, lw=lw, alpha=alpha, label=tag, **st)
        legend_handles.append(ln)
        ax_u.axhline(ceil, color=st["color"], lw=0.9, ls=":", alpha=0.5)
        ax_t.plot(xs, t, lw=lw, alpha=alpha, **st)
        ax_e.plot(xs, e, lw=lw, alpha=alpha, **st)

    ax_u.set_ylim(0.18, 1.02)
    ax_u.set_ylabel("achieved cluster utilization (unused cores include whole idle slots)")
    ax_u.set_title("FDS alone: utilization vs offered load\n(dotted = packing ceiling floor(64/c)*c/64)")
    ax_u.text(3.98, 0.995, "ceilings: (4,16) 98.4%*  |  (1,8) 93.8%  |  "
              "(2,16) 89.1%  |  (2,32) 54.7%",
              fontsize=8.8, color="#333333", ha="right", va="top",
              bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="#cccccc", alpha=0.9))

    ax_t.set_ylabel("FDS throughput (jobs / h)")
    ax_t.set_title("throughput: capacity is floor(64/c) slots / wall\n(8-16 wide modes saturate at 0.07-0.08 jobs/h)")
    ax_t.annotate("capacity = floor(64/c)/wall: (1,8) 0.098/h, (4,8) 0.074/h,\n"
                  "(2,16) 0.077/h, (2,32) 0.057/h\n"
                  "measured at 4x sits up to ~20% below (longer wall -> bigger warm-up)",
                  xy=(0.97, 0.03), xycoords="axes fraction", fontsize=9, color="#555555",
                  ha="right", va="bottom")

    ax_e.set_yscale("log")
    ax_e.set_ylabel("mean FDS e2e (h, log)")
    ax_e.set_title("e2e time: queueing explodes once load > ceiling")

    for ax in axes:
        ax.set_xlabel("offered load (x base FDS lambda)")
        ax.set_xlim(0.4, 4.1)
        ax.set_xticks(loads)
        ax.grid(alpha=0.3)

    fig.legend(handles=legend_handles, loc="upper center", ncol=5, frameon=False,
               bbox_to_anchor=(0.5, 1.04), fontsize=9)
    fig.suptitle("FDS objective: maximize cluster utilization (* = measurement flagged failed)",
                 y=1.10, fontsize=13, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 1.0))
    fig.savefig(OUT_FDS, dpi=170, bbox_inches="tight")
    print(f"wrote {OUT_FDS}")


# ---------------------------------------------------------------- PED figure
def draw_ped(rows):
    fields = ("qos_frac", "e2e_mean_s", "e2e_p95_s", "wait_mean_s", "mean_width",
              "throughput_per_h", "util")
    stat = agg(rows, lambda r: (r["policy"], float(r["ped_deadline_s"]), float(r["loadx"])), fields)
    policies = [f"w{w}" for w in PED_FIXED] + list(PED_RULES)

    fig, axes = plt.subplots(2, 2, figsize=(16.0, 10.0), sharex=True)
    (q6, q9), (e6, e9) = axes

    x = list(PED_LOADS)
    handles = []
    for pol in policies:
        st = PED_STYLE[pol]
        lw = 2.6 if pol in ("w1", "w48", "dyn") else 1.6
        for ax_q, slo in ((q6, 600.0), (q9, 900.0)):
            xs = [ld for ld in x if (pol, slo, ld) in stat]
            ys = [stat[(pol, slo, ld)]["qos_frac"] for ld in xs]
            (ln,) = ax_q.plot(xs, ys, lw=lw, **st, label=pol)
            if slo == 600.0:
                handles.append(ln)
        for ax_e_, slo in ((e6, 600.0), (e9, 900.0)):
            xs = [ld for ld in x if (pol, slo, ld) in stat]
            ys = [stat[(pol, slo, ld)]["e2e_mean_s"] for ld in xs]
            ax_e_.plot(xs, ys, lw=lw, **st)

    for ax, slo in ((q6, 600.0), (q9, 900.0)):
        ax.set_xscale("log", base=2)
        ax.set_xticks(x)
        ax.set_xticklabels([f"{v:g}" for v in x])
        ax.set_ylim(-0.02, 1.03)
        ax.set_ylabel("PED SLO attainment (fraction)")
        ax.set_title(f"PED alone, SLO = {slo:.0f} s: success fraction vs load")
        ax.grid(alpha=0.3)
        ax.axhline(0.9, color="#999999", lw=0.8, ls=":")
        ax.axvline((64 // 48) * 3600.0 / 540.0 / 4.0, color="#8c564b", lw=0.8, ls=":")
        ax.axvline((64 // 15) * 3600.0 / 593.4 / 4.0, color="#111111", lw=0.8, ls=":")
    q6.text(23.8, 0.99, "grey dotted = 0.9 target;  brown = w48 capacity 1.7x;\n"
            "black = width-rule(w15) capacity 6.1x\n"
            "600 s is infeasible: best 0.74 (w32, low load)\n"
            "edf is identical to dyn (single class: FCFS = EDF)",
            fontsize=9, color="#333333", ha="right", va="top",
            bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="#cccccc", alpha=0.9))
    q9.text(23.8, 0.02, "w16 = 1.00 up to 2x (cap 6.1x);  w8 = 1.00 up to 4x (cap 10.3x)\n"
            "w1 = 0.97 at every load (cap 77x) and is what dyn/edf pick",
            fontsize=9, color="#333333", ha="right", va="bottom",
            bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="#cccccc", alpha=0.9))

    for ax, slo in ((e6, 600.0), (e9, 900.0)):
        ax.set_xscale("log", base=2)
        ax.set_xticks(x)
        ax.set_xticklabels([f"{v:g}" for v in x])
        ax.set_yscale("log")
        ax.set_ylabel("mean PED e2e (s, log)")
        ax.set_xlabel("offered load (x base PED lambda)")
        ax.grid(alpha=0.3, which="both")
    e6.set_title("e2e at 600 s: fixed widths explode under overload;\ndyn keeps ~800 s only by shrinking width (success collapses)")
    e9.set_title("e2e at 900 s: w8/w16 are fastest while feasible;\nw1 is flat ~750 s, and dyn/edf land on w1")

    fig.legend(handles=handles, loc="upper center", ncol=8, frameon=False,
               bbox_to_anchor=(0.5, 1.02), fontsize=9)
    fig.suptitle("PED objective: SLO attainment (fixed widths in colour; dyn/edf are slack rules)",
                 y=1.05, fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT_PED, dpi=170, bbox_inches="tight")
    print(f"wrote {OUT_PED}")


def main():
    draw_fds(rows_of(FDS_CSV))
    draw_ped(rows_of(PED_CSV))


if __name__ == "__main__":
    main()
