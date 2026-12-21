"""Check the archived measurements and summarize each denominator separately."""

import csv
import json
import sys
from datetime import datetime
from pathlib import Path
from statistics import median

out = Path(sys.argv[1])


def rows(name):
    with (out / f"{name}.csv").open() as f:
        return list(csv.DictReader(f))


def span(data, key):
    values = [float(r[key]) for r in data]
    return [min(values), median(values), max(values)]


solves = rows("solves")
sources = json.loads((out / "sources.json").read_text())
mat = [r["case"] for r in sources if r["file"].endswith(".mat")]
assert len(sources) == 3 * len(mat) and len(solves) == 9 * len(mat)
tol = json.loads((out / "device.json").read_text())["tol"]
counts = {}
with (out / "by_case.csv").open("w") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(
        [
            "case",
            "plan",
            "passed",
            "min_s",
            "median_s",
            "max_s",
            "max_relative_residual",
        ]
    )
    for case in mat:
        for plan in ("cpu_lu", "cpu_ilu_bicgstab", "gpu_qr"):
            block = [r for r in solves if r["case"] == case and r["plan"] == plan]
            assert sorted(r["repeat"] for r in block) == ["1", "2", "3"]
            for r in block:
                expected = bool(
                    not r["exception"]
                    and r["info"] in ("", "0")
                    and r["relative_residual"]
                    and float(r["relative_residual"]) <= tol
                )
                assert int(r["passed"]) == expected
            ok = sum(int(r["passed"]) for r in block)
            counts[plan] = counts.get(plan, 0) + ok
            w.writerow(
                [
                    case,
                    plan,
                    ok,
                    *span(block, "time_s"),
                    max(
                        (
                            float(r["relative_residual"])
                            for r in block
                            if r["relative_residual"]
                        ),
                        default="",
                    ),
                ]
            )
ped = rows("ped")
fds = rows("fds")
jobs = {j["JobID"]: j for j in rows("slurm")}
p = [r for r in ped if r["status"] == "passed"]
g = [r for r in fds if r["validated"] == "1"]
assert all(int(r["windows"]) == 120 for r in g)
assert all(
    len({r[k] for r in fds}) == 1 for k in ("input_manifest", "files", "cells", "tag")
)
assert len({r["case_sha"] for r in ped}) == 1
# Eligibility follows the previous job's completion. Restrict to the observed node and jobs.
queued = jobs["66"]
begin, end = queued["Eligible"], queued["Start"]
assert jobs["65"]["End"] == begin and jobs["51"]["End"] == end and begin < end
running = [
    j
    for j in jobs.values()
    if j["NodeList"] == queued["NodeList"] and j["Start"] < end and j["End"] > begin
]
assert all(j["Start"] <= begin and j["End"] >= end for j in running)
capacity = 64  # E11, scontrol show node on the audit date
free = capacity - sum(int(j["AllocCPUS"]) for j in running)
assert free < int(queued["AllocCPUS"])
wait = (datetime.fromisoformat(end) - datetime.fromisoformat(begin)).total_seconds()
previous = jobs["65"]
assert int(previous["AllocCPUS"]) <= free and int(previous["ElapsedRaw"]) <= wait
stats = {
    "solve_passes": counts,
    "total_solves": len(solves),
    "ginkgo_with_solver": sum(r.get("solver", 0) > 0 for r in sources),
    "ginkgo_with_spmv": sum(r.get("spmv", 0) > 0 for r in sources),
    "ped": {
        "starts": len(ped),
        "pass": len(p),
        "widths": len({r["cores"] for r in p}),
        "wall_s": span(p, "wall_s"),
        "evac_s": span(p, "evac_s"),
        "p95_evac_s": span(p, "p95_evac_s"),
    },
    "fds": {
        "slurm_jobs": sum(j["dir"].startswith("fds_") for j in jobs.values()),
        "final_configs": len(fds),
        "pass": len(g),
        "valid_wall_h": [v / 3600 for v in span(g, "wall_s")],
        "all_build_s": span(fds, "build_s"),
    },
    "slurm": {
        "node": queued["NodeList"],
        "observed_cpus": capacity,
        "running_jobs": [j["JobID"] for j in running],
        "free_cpus_est": free,
        "eligible": begin,
        "start": end,
        "wait_s": wait,
        "prior_batch_s": int(previous["ElapsedRaw"]),
    },
}
for k in ("peak_hrr_kw", "hrr_integral_kj"):
    low, mid, high = span(g, k)
    stats["fds"][k] = {
        "min": low,
        "median": mid,
        "max": high,
        "range_over_min_pct": (high / low - 1) * 100,
    }
(out / "summary.json").write_text(json.dumps(stats, indent=2) + "\n")
