#!/usr/bin/env python3
"""Plot the scheduling-gain experiments (a: FDS hetero deadlines, b: PED
600 s SLO-aware rules, c: PED 900 s on/off bursts) as one 3-panel figure
per scale.  Reads sched_gain{suffix}.csv and, for the static references,
split_fds_utilization{suffix}.csv / split_ped_slo{suffix}.csv.
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent
WIDTHS = (1, 8, 16, 24, 32, 48)


def rows_of(path: Path):
    with path.open() as handle:
        return list(csv.DictReader(handle))


def mean_by(rows, key, fields):
    buckets = defaultdict(list)
    for r in rows:
        buckets[key(r)].append(r)
    return {k: {f: float(np.mean([float(r[f]) for r in rs])) for f in fields}
            for k, rs in buckets.items()}


def log2_axis(ax, loads):
    ax.set_xscale("log", base=2)
    ax.set_xticks(loads)
    ax.set_xticklabels([f"{x:g}x" for x in loads])
    ax.minorticks_off()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suffix", default="_128")
    args = parser.parse_args()
    suffix = args.suffix

    gain = rows_of(ROOT / f"sched_gain{suffix}.csv")
    ped_ref = rows_of(ROOT / f"split_ped_slo{suffix}.csv")
    total = float(gain[0]["total_cores"])

    fig, (ax_a, ax_b, ax_c) = plt.subplots(1, 3, figsize=(19.5, 6.4))

    # ------------------------------------------------------------- (a) FDS
    a_rows = [r for r in gain if r["exp"] == "fds_hetero"]
    top = max(float(r["loadx"]) for r in a_rows)
    stat = mean_by(
        [r for r in a_rows if r["policy"].startswith("static_")],
        lambda r: r["policy"], ("util", "qos_own"))
    modes = mean_by(
        [r for r in a_rows if r["policy"] in ("cheap", "pack")
         and abs(float(r["loadx"]) - top) < 1e-9],
        lambda r: r["policy"], ("util", "qos_own"))
    ax_a.scatter([s["qos_own"] for s in stat.values()],
                 [s["util"] for s in stat.values()],
                 s=52, c="#8a8a8a", edgecolor="white", zorder=3, label="static mode")
    offs = [(7, 2), (7, -11), (11, 10), (11, -18)]
    for i, (name, s) in enumerate(stat.items()):
        of, fds = name.split("_")[1:]
        ax_a.annotate(f"({of},{fds})", (s["qos_own"], s["util"]),
                      textcoords="offset points", xytext=offs[i % 4], fontsize=8,
                      color="#555555")
    style = {"cheap": ("#1f77b4", "s", "cheap: least core-seconds (slack-aware)"),
             "pack": ("#d62728", "D", "pack: best-fit + slack-feasible")}
    for name, (color, marker, label) in style.items():
        s = modes[name]
        ax_a.scatter([s["qos_own"]], [s["util"]], s=110, marker=marker,
                     c=color, zorder=5, label=label)
        ax_a.annotate(name, (s["qos_own"], s["util"]), textcoords="offset points",
                      xytext=(-10, 9), fontsize=9, fontweight="bold", color=color)
    ax_a.set_xlabel("own-deadline attainment (24/48/72 h mix; higher better)")
    ax_a.set_ylabel("achieved cluster utilization (higher better)")
    ax_a.set_title(f"FDS on {total:.0f} cores at {top:g}x: "
                   "utilization vs deadline attainment")
    ax_a.set_xlim(-0.03, 1.03)
    ax_a.grid(alpha=0.3)
    ax_a.legend(loc="center right", fontsize=8.5, frameon=False)

    # ------------------------------------------------------------- (b) PED 600
    b_rows = [r for r in gain if r["exp"] == "ped600"]
    loads_b = sorted({float(r["loadx"]) for r in b_rows})
    env = defaultdict(list)
    for r in ped_ref:
        if float(r["ped_deadline_s"]) == 600.0 and r["policy"].startswith("w"):
            env[float(r["loadx"])].append(float(r["qos_frac"]))
    env = {L: max(v) for L, v in env.items() if L in set(loads_b)}
    stat600 = mean_by(
        [r for r in ped_ref if float(r["ped_deadline_s"]) == 600.0 and r["policy"].startswith("w")],
        lambda r: (r["policy"], float(r["loadx"])), ("qos_frac",))
    dyn600 = mean_by(
        [r for r in ped_ref if float(r["ped_deadline_s"]) == 600.0 and r["policy"] == "dyn"],
        lambda r: float(r["loadx"]), ("qos_frac",))
    rules = mean_by(b_rows, lambda r: (r["policy"], float(r["loadx"])), ("qos_own",))
    ax_b.plot(sorted(env), [env[L] for L in sorted(env)], color="#111111", lw=2.4,
              ls="--", label="best static width (per load)")
    for w in ("w16", "w32", "w48"):
        pts = [(L, stat600[(w, L)]["qos_frac"]) for L in loads_b if (w, L) in stat600]
        ax_b.plot([p[0] for p in pts], [p[1] for p in pts], color="#bbbbbb",
                  lw=1.0, label=f"static {w}" if w == "w16" else None)
    ax_b.plot(sorted(dyn600), [dyn600[L]["qos_frac"] for L in sorted(dyn600)],
              color="#111111", lw=1.2, ls=":", label="dyn = EDF + least-core-second width")
    for pol, color, lw in (("R1", "#ff7f0e", 1.6), ("R6", "#d62728", 2.6)):
        pts = sorted(L for (p, L) in rules if p == pol)
        ax_b.plot(pts, [rules[(pol, L)]["qos_own"] for L in pts],
                  color=color, lw=lw, marker="o", ms=3.5, label=pol)
    log2_axis(ax_b, loads_b)
    ax_b.set_xlabel("offered load (x base PED lambda)")
    ax_b.set_ylabel("SLO 600 s attainment (higher better)")
    ax_b.set_title(f"PED on {total:.0f} cores @600 s: attainment vs load")
    ax_b.set_ylim(-0.03, 1.03)
    ax_b.grid(alpha=0.3)
    ax_b.legend(loc="upper right", fontsize=8.3, frameon=False)

    # ------------------------------------------------------------- (c) burst
    c_rows = [r for r in gain if r["exp"] == "ped900_burst"]
    loads_c = sorted({float(r["loadx"]) for r in c_rows})
    ref900 = {L: max(float(r["qos_frac"]) for r in ped_ref
                     if float(r["ped_deadline_s"]) == 900.0
                     and r["policy"].startswith("w") and float(r["loadx"]) == L)
              for L in sorted({float(r["loadx"]) for r in ped_ref})}
    ref900 = {L: v for L, v in ref900.items() if L in set(loads_c)}
    dyn900 = mean_by(
        [r for r in ped_ref if float(r["ped_deadline_s"]) == 900.0 and r["policy"] == "dyn"],
        lambda r: float(r["loadx"]), ("qos_frac",))
    burst = mean_by(c_rows, lambda r: (r["burst_phase"], r["policy"], float(r["loadx"])),
                    ("qos_own",))
    burst_env = {L: max(burst[("burst", f"w{w}", L)]["qos_own"] for w in WIDTHS
                        if ("burst", f"w{w}", L) in burst) for L in loads_c}
    ax_c.plot(sorted(ref900), [ref900[L] for L in sorted(ref900)], color="#777777",
              lw=1.8, ls="--", label="best static width, constant")
    for w in ("w16", "w32"):
        if ("burst", w, loads_c[0]) in burst:
            ax_c.plot(loads_c, [burst[("burst", w, L)]["qos_own"] for L in loads_c],
                      color="#bbbbbb", lw=1.0, marker=".", ms=4,
                      label=f"{w}, burst")
    ax_c.plot(loads_c, [burst_env[L] for L in loads_c], color="#777777",
              lw=1.8, ls=":", marker="s", ms=4, label="best static width, burst")
    ax_c.plot(sorted(dyn900), [dyn900[L]["qos_frac"] for L in sorted(dyn900)],
              color="#111111", lw=1.2, ls="--", label="dyn, constant")
    ax_c.plot(loads_c, [burst[("burst", "dyn", L)]["qos_own"] for L in loads_c],
              color="#111111", lw=1.4, marker="^", ms=4, label="dyn, burst")
    ax_c.plot(loads_c, [burst[("constant", "R6", L)]["qos_own"] for L in loads_c],
              color="#d62728", lw=2.6, label="R6, constant")
    ax_c.plot(loads_c, [burst[("burst", "R6", L)]["qos_own"] for L in loads_c],
              color="#d62728", lw=2.6, ls="--", marker="x", ms=6, label="R6, burst")
    log2_axis(ax_c, loads_c)
    ax_c.set_xlabel("mean offered load (x base PED lambda; on-phase 2x)")
    ax_c.set_ylabel("SLO 900 s attainment (higher better)")
    ax_c.set_title(f"PED on {total:.0f} cores @900 s: on/off bursts (16 h, 50% duty)")
    ax_c.set_ylim(-0.03, 1.05)
    ax_c.grid(alpha=0.3)
    ax_c.legend(loc="lower left", fontsize=8.0, frameon=False)

    fig.suptitle(f"Scheduling gain on fixed matrices ({total:.0f} cores)",
                 y=1.02, fontsize=14, fontweight="bold")
    fig.tight_layout()
    out = ROOT / f"sched_gain{suffix}.png"
    fig.savefig(out, dpi=165, bbox_inches="tight")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
