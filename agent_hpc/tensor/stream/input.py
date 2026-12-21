"""Rebuild the online event stream. Only identities and submission times leave the trace reader."""

import csv
import hashlib
import itertools
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / "design.json").read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(path, rows):
    with path.open("w") as f:
        writer = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def jobs(src, path):
    with path.open() as f:
        if src == "pai":
            for x in csv.DictReader(f):
                if float(x["num_gpu"]) > 0:
                    yield int(x["submit_time"]), x["user"]
        else:
            for line in f:
                if line.startswith(";") or not line.strip():
                    continue
                x = line.split()
                if int(x[11]) >= 0:
                    yield int(x[1]), x[11]


def build(root):
    root.mkdir(exist_ok=True)
    (root / "design.json").write_bytes((HERE / "design.json").read_bytes())
    table = []
    info = {}
    sources = {
        "pai": Path(os.environ["PAI_SIM"])
        / "traces/pai/pai_job_duration_estimate_100K.csv",
        "hpc": Path(os.environ["ACCASIM"]) / "workloads/HPC2N-2002-2.2.1-cln.swf",
    }
    for src, path in sources.items():
        events = list(jobs(src, path))
        tenants = {}
        totals = Counter()
        assert all(a[0] <= b[0] for a, b in itertools.pairwise(events))
        with (root / f"{src}.txt").open("w") as f:
            for t, u in events:
                uid = tenants.setdefault(u, len(tenants))
                totals[uid] += 1
                print(t, uid, file=f)
        info[src] = {
            "file": path.name,
            "sha": digest(path),
            "jobs": len(events),
            "users": len(tenants),
            "first": events[0][0],
            "last": events[-1][0],
            "largest": max(totals.values()),
        }
        for period in [8, 60, 600, 3600]:
            bins = defaultdict(set)
            for t, u in events:
                bins[t // period].add(u)
            counts = np.array([len(b) for b in bins.values()])
            table.append(
                {
                    "trace": src,
                    "seconds": period,
                    "active": len(counts),
                    "multi": int((counts >= 2).sum()),
                    "four": int((counts >= 4).sum()),
                    "median": float(np.median(counts)),
                    "p95": int(np.quantile(counts, 0.95, method="higher")),
                    "peak": int(max(counts)),
                }
            )
    info["deps"] = {
        str(p): digest(p)
        for p in map(
            Path,
            [
                "scale/evidence/catalog.txt",
                "negotiate/evidence/messages.txt",
                "negotiate/evidence/trials.jsonl",
                "../experiments/platform.xml",
            ],
        )
    }
    (root / "sources.json").write_text(json.dumps(info, indent=2) + "\n")
    dump(root / "raw.csv", table)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
