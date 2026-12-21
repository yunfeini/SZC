"""Independent checks against upstream IDs and full recorded model/tool decisions."""

import csv
import gzip
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import median

from audit import read


def check(root):
    calls = {r["hash"]: r for r in read(root / "calls.jsonl")}
    matches = read(root / "qwen.jsonl")
    used = set()
    for x in matches:
        for s in x["strategies"].values():
            for key in ("inference_a", "inference_b", "llm"):
                if key not in s:
                    continue
                used.add(s[key]["hash"])
                rec = calls[s[key]["hash"]]
                assert rec["role"] == ("cluster" if key == "llm" else "tenant")
                assert rec["tool"] in rec["choices"] and rec["tool"] == s[key]["tool"]
    assert used == set(calls)
    print("Inference", len(calls), Counter(r["role"] for r in calls.values()))
    for role in ("cluster", "tenant"):
        print(role, median(r["elapsed_s"] for r in calls.values() if r["role"] == role))
    ref = read(root / "observe/arrivals.jsonl")
    assert len(ref) == 20 and len(matches) == 20
    assert [x["t"] for x in ref] == [x["t"] for x in matches]
    for x in read(root / "hpc/hpc2n.jsonl"):
        assert len(x["availability"]) == 120
        assert x["capacity"] == [
            sum(v[k] for v in x["availability"].values()) for k in ("core", "mem")
        ]
    for arm in (
        "observe",
        "sjgg",
        "fifo_parallel",
        "fifo_adaptive",
        "pressure_parallel",
        "pressure_adaptive",
        "pressure_menu",
    ):
        path = root / arm
        stats = json.loads((path / "metrics.json").read_text())
        with (path / "jobs.csv").open() as f:
            jobs = {
                int(r["job_id"]): [
                    r["user"],
                    int(r["num_gpu"]),
                    int(r["num_cpu"]),
                    int(r["duration"]),
                    int(r["submit_time"]),
                ]
                for r in csv.DictReader(f)
            }
        assert (
            hashlib.sha256(json.dumps(sorted(jobs.items())).encode()).hexdigest()
            == stats["sample_sha256"]
        )
        if arm == "sjgg":
            continue
        if (path / "arrivals.jsonl").exists():
            snapshots = read(path / "arrivals.jsonl")
        else:
            with gzip.open(path / "arrivals.jsonl.gz", "rt") as f:
                snapshots = list(map(json.loads, f))
        assert len(snapshots) == 20
        for x in snapshots:
            keys = {j[0] for j in x["queue"]}
            assert len(keys) == len(x["queue"])
            for i, u, g, c, t in x["queue"]:
                assert jobs[i][:3] == [u, g, c] and jobs[i][-1] == t <= x["t"]
            assert set(x["launched"]) <= keys
            assert set(x.get("result", {}).get("selected", [])) <= set(x["launched"])
    print(
        "Verified job/user identities, arrivals, resource requests, durations and admissions."
    )


if __name__ == "__main__":
    check(Path(sys.argv[1]))
