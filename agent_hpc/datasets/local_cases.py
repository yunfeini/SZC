"""Use only SZC's existing cases, Slurm records and validators. No job submissions."""

import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
SZC = ROOT.parents[1]
sys.path[:0] = [
    str(SZC / "fds_repart_patch"),
    str(SZC / "pedestrian-sc-test-slurm-20261109"),
]
from entrypoint import validate_results
from fds_mesh_repartition import build_repartition


def write(file, rows):
    with file.open("w") as stream:
        w = csv.DictWriter(stream, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def slurm(out):
    paths = sorted(
        [*SZC.glob("fds_*[0-9]/logs/*.out"), *SZC.glob("ped_cores_[0-9]*/logs/*.out")]
    )
    mapping = {f.stem: f.parent.parent.name for f in paths}
    assert len(mapping) == len(paths)
    if os.environ.get("ARCHIVED_SLURM") == "1":
        rows = list(csv.DictReader((ROOT / "results/slurm.csv").open()))
    else:
        data = subprocess.check_output(
            [
                "sacct",
                "-X",
                "-j",
                ",".join(mapping),
                "-o",
                "JobID,User,JobName,Submit,Eligible,Start,End,NodeList,ElapsedRaw,AllocCPUS,ReqMem,State,ExitCode",
                "-P",
            ],
            text=True,
        )
        rows = list(csv.DictReader(data.splitlines(), delimiter="|"))
        assert len({r["User"] for r in rows}) == 1
        for r in rows:
            r.pop("User")
            r["dir"] = mapping[r["JobID"]]
    assert len(rows) == len(mapping) and all(
        mapping[r["JobID"]] == r["dir"] for r in rows
    )
    write(out / "slurm.csv", rows)
    return {r["JobID"]: r for r in rows}


def ped(out, jobs):
    rows = []
    for d in sorted(SZC.glob("ped_cores_[0-9]*")):
        cpus = int(d.name.split("_")[-1])
        for log in sorted((d / "logs").glob("*.out")):
            job = jobs[log.stem]
            starts = re.findall(
                r"Starting SC_Test \((\d+) pedestrians\) in /output/(attempt-[a-z0-9_-]+)",
                log.read_text(),
            )
            for pop, name in starts:
                if pop != "1000":
                    continue
                attempt = d / "output" / name
                r = {
                    "job": log.stem,
                    "cores": cpus,
                    "attempt": name,
                    "case_sha": digest(d / "input/case.json"),
                    "status": "",
                    "wall_s": "",
                    "evac_s": "",
                    "p95_evac_s": "",
                }
                assert int(job["AllocCPUS"]) == cpus
                if not (attempt / "result.json").exists():
                    err = log.with_suffix(".err").read_text()
                    assert (
                        job["State"] == "FAILED"
                        and name == starts[-1][1]
                        and "simulation exceeded 3600 wall-clock seconds" in err
                    )
                    r.update(status="timeout_log_only")
                else:
                    res = json.loads((attempt / "result.json").read_text())
                    assert res["case"] == {"scene": "SC_Test", "expected_agents": 1000}
                    assert (
                        res["config"]["strategy"] == "baseline"
                        and res["config"]["population"] == 1000
                        and res["config"]["fixed_fps"] == 30
                    )
                    assert res["status"] == "passed" and res["exit_code"] == 0
                    native = validate_results(attempt, res["config"])
                    s = json.loads((attempt / native / "run_summary.json").read_text())
                    r.update(
                        status="passed",
                        wall_s=res["wall_seconds"],
                        evac_s=s["TotalEvacuationTimeSeconds"],
                        p95_evac_s=s["Evacuation95PercentTimeSeconds"],
                    )
                rows.append(r)
    assert len({r["case_sha"] for r in rows}) == 1 and len(
        {r["attempt"] for r in rows}
    ) == len(rows)
    assert {r["attempt"] for r in rows if r["status"] == "passed"} == {
        p.parent.name for p in SZC.glob("ped_cores_*/output/attempt-*/result.json")
    }
    write(out / "ped.csv", rows)


def fds(out, jobs):
    rows = []
    for d in sorted(SZC.glob("fds_*[0-9]")):
        run = d / "output/results/acceptance_run"
        meta = json.loads((run / "manifest.json").read_text())
        g = json.loads((run / "verification/stability_gate.json").read_text())
        assert meta["stability_gate"] == g
        p = meta["parallelism"]
        nf = p["fds_mpi_ranks"]
        no = p["openfoam_mpi_ranks"]
        assert d.name == f"fds_{no}_{nf}"
        block = (d / "job.sbatch").read_text()
        cpus = int(re.search(r"--cpus-per-task=(\d+)", block)[1])
        matching = [
            j
            for j in jobs.values()
            if j["dir"] == d.name
            and abs(int(j["ElapsedRaw"]) - p["wall_total_s"]) < 60
            and int(j["AllocCPUS"]) == cpus
        ]
        assert len(matching) == 1, (d, matching)
        job = matching[0]
        sums = d / "input/input_checksums.json"
        hashes = json.loads(sums.read_text())
        assert all(digest(d / "input" / path) == h for path, h in hashes.items())
        assert all(v["unchanged"] for v in meta["original_case_checks"].values())
        axis = re.search(r"FDS_REPART_AXIS=([0-9,]+)", block)
        os.environ["FDS_REPART_AXIS"] = axis[1] if axis else ""
        source = next((d / "input").rglob("*.fds")).read_text()
        start = time.perf_counter()
        changed, report = build_repartition(source, nf)
        build_s = time.perf_counter() - start
        file = next((d / "output" / f"repart_fds_rank_{nf}").glob("*.fds"))
        assert changed.encode() == file.read_bytes()
        old = json.loads((file.parent / "repartition_report.json").read_text())
        assert all(
            old[k] == report[k] for k in ["total_cells", "assignment", "axis_partition"]
        )
        obs = min(e["max_time_window"] for e in g["evidence"].values())
        ok = (
            meta["status"] == "passed"
            and g["status"] == "passed"
            and g["is_baseline_accepted"]
            and obs == g["expected_windows"]
            and meta["momentum_source_gate"]["is_source_activation_accepted"]
            and meta["cfl_gate"]["status"] == "passed"
            and all(
                meta["participants"][k]["status"] == "passed"
                for k in ["fds", "openfoam"]
            )
        )
        assert ok == (job["State"] == "COMPLETED")
        t, q = np.loadtxt(
            next(run.glob("*_hrr.csv")),
            delimiter=",",
            skiprows=2,
            usecols=(0, 1),
            unpack=True,
        )
        assert np.isfinite(q).all() and np.all(np.diff(t) >= 0)
        if ok:
            assert abs(t[-1] - g["expected_coupling_time_s"]) < 0.01
        rows.append(
            {
                "job": job["JobID"],
                "case": d.name,
                "cores": cpus,
                "of_ranks": no,
                "fds_ranks": nf,
                "input_manifest": digest(sums),
                "files": len(hashes),
                "tag": meta["comparison_tag"],
                "mesh_sha": digest(file),
                "cells": report["total_cells"],
                "build_s": build_s,
                "windows": obs,
                "status": meta["status"],
                "validated": int(ok),
                "wall_s": p["wall_total_s"],
                "last_hrr_t": t[-1],
                "peak_hrr_kw": float(q.max()) if ok else "",
                "hrr_integral_kj": np.trapezoid(q, t) if ok else "",
            }
        )
        print(d.name, job["JobID"], ok, t[-1], q.max(), flush=True)
    assert (
        len({r["input_manifest"] for r in rows}) == len({r["tag"] for r in rows}) == 1
    )
    write(out / "fds.csv", rows)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True, parents=True)
    jobs = slurm(out)
    ped(out, jobs)
    fds(out, jobs)
