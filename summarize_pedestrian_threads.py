#!/usr/bin/env python3
"""Aggregate ped_cores_*/output/attempt-*/result.json into a comparison table."""

import csv
import json
import re
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIR_PATTERN = re.compile(r"^ped_cores_(\d+)$")
CSV_PATH = ROOT / "pedestrian_thread_sweep.csv"

FIELDS = [
    "cores",
    "attempts",
    "passed",
    "wall_mean_s",
    "wall_stdev_s",
    "cpu_mean_s",
    "utilization",
    "speedup",
    "efficiency",
    "peak_rss_mib_max",
]


def collect():
    per_core = {}
    for directory in sorted(p for p in ROOT.iterdir() if p.is_dir() and DIR_PATTERN.match(p.name)):
        cores = int(DIR_PATTERN.match(directory.name).group(1))
        for result in sorted(directory.glob("output/attempt-*/result.json")):
            try:
                data = json.loads(result.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                print(f"skip {result}: {exc}")
                continue
            usage = data.get("engine_rusage") or {}
            wall = data.get("wall_seconds")
            cpu = float(usage.get("user_seconds") or 0.0) + float(usage.get("system_seconds") or 0.0)
            per_core.setdefault(cores, []).append(
                {
                    "status": data.get("status"),
                    "wall": float(wall) if wall is not None else None,
                    "cpu": cpu,
                    "peak_rss_mib": float(usage.get("peak_rss_kib") or 0.0) / 1024.0,
                }
            )
    return per_core


def summarize(per_core):
    rows = []
    baseline = None
    for cores in sorted(per_core):
        attempts = per_core[cores]
        passed = [a for a in attempts if a["status"] == "passed" and a["wall"] is not None]
        walls = [a["wall"] for a in passed]
        cpus = [a["cpu"] for a in passed]
        peaks = [a["peak_rss_mib"] for a in passed]
        wall_mean = statistics.fmean(walls) if walls else None
        cpu_mean = statistics.fmean(cpus) if cpus else None
        row = {
            "cores": cores,
            "attempts": len(attempts),
            "passed": len(passed),
            "wall_mean_s": round(wall_mean, 1) if wall_mean is not None else "",
            "wall_stdev_s": round(statistics.stdev(walls), 1) if len(walls) > 1 else (0.0 if walls else ""),
            "cpu_mean_s": round(cpu_mean, 1) if cpu_mean is not None else "",
            "utilization": round(cpu_mean / wall_mean, 2) if wall_mean and cpu_mean else "",
            "speedup": "",
            "efficiency": "",
            "peak_rss_mib_max": round(max(peaks), 1) if peaks else "",
        }
        if baseline is None and wall_mean is not None:
            baseline = (cores, wall_mean)
        if baseline and wall_mean is not None:
            speedup = baseline[1] / wall_mean
            row["speedup"] = round(speedup, 2)
            row["efficiency"] = round(speedup / (cores / baseline[0]), 2)
        rows.append(row)
    return rows


def print_table(rows):
    header = (
        "| cores | attempts | passed | wall mean (s) | stdev (s) | cpu mean (s) "
        "| util (cpu/wall) | speedup | efficiency | peak RSS (MiB) |"
    )
    print(header)
    print("|" + "---|" * 10)
    for row in rows:
        print(
            "| {cores} | {attempts} | {passed} | {wall_mean_s} | {wall_stdev_s} | {cpu_mean_s} "
            "| {utilization} | {speedup} | {efficiency} | {peak_rss_mib_max} |".format(**row)
        )


def main():
    per_core = collect()
    if not per_core:
        print("No ped_cores_*/output/attempt-*/result.json found; run the sweep first.")
        return
    rows = summarize(per_core)
    print_table(rows)
    with CSV_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nCSV written to {CSV_PATH}")


if __name__ == "__main__":
    main()
