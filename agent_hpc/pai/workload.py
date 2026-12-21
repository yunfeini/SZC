"""Run Alibaba's unmodified run_simulator.py setting with a scheduling hook."""

import csv
import hashlib
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
UPSTREAM = Path(
    os.environ.get(
        "PAI_SIM", HERE.parents[2] / "clusterdata/cluster-trace-gpu-v2020/simulator"
    )
).resolve()
sys.path.insert(0, str(UPSTREAM))
from scheduler import Scheduler
from simulator import Simulator

TRACE = UPSTREAM / "traces/pai/pai_job_duration_estimate_100K.csv"


def experiment(policy, out, *, controller=None, sample=20000):
    out = Path(out)
    out.mkdir(exist_ok=True, parents=True)
    # Match release run_simulator.py exactly, select FIFO + LGF or SJGG + LGF.
    sim = Simulator(
        csv_file=TRACE,
        alloc_policy=4 if policy == "sjgg" else 8,
        preempt_policy=2,
        sort_node_policy=3,
        num_nodes=1,
        random_seed=42,
        max_time=10**9,
        num_spare_node=0,
        pattern=0,
        hetero=False,
        num_gpus=6500,
        num_cpus=round(23.22 * 6500),
        arrival_rate=1000,
        num_jobs_limit=20000,
        gpu_type_matching=0,
    )
    sim.init_go(num_jobs=sample)
    selected = {
        j["job_id"]: (
            j["user"],
            j["num_gpu"],
            j["num_cpu"],
            j["duration"],
            j["submit_time"],
        )
        for j in sim.job_list + sim.cluster.job_list
    }
    assert len(selected) == sample and all(
        j["num_inst"] == 1 for j in sim.job_list + sim.cluster.job_list
    )
    if policy not in ("fifo", "sjgg", "observe"):
        if controller is None:
            from negotiate import reorder
        else:
            reorder = controller
    observed = set()
    scheduler = sim.scheduler
    records = []

    def at_sort(jobs, running):
        Scheduler.alloc_job_sort(scheduler, jobs, running)
        t = sim.cur_time
        if t in observed or not any(j["submit_time"] == t for j in jobs):
            return
        observed.add(t)
        capacity = [sim.cluster.idl_gpus, sim.cluster.idl_cpus]
        public = [
            [j["job_id"], j["user"], j["num_gpu"], j["num_cpu"], j["submit_time"]]
            for j in jobs
        ]
        entry = {"t": t, "capacity": capacity, "queue": public}
        if policy not in ("fifo", "sjgg", "observe"):
            order, result = reorder(public, capacity, policy)
            assert len(order) == len(set(order)) and set(order) <= {
                r[0] for r in public
            }
            booked = set(order)
            lookup = {j["job_id"]: j for j in jobs}
            jobs[:] = [lookup[k] for k in order] + [
                j for j in jobs if j["job_id"] not in booked
            ]
            entry["result"] = result
        records.append(entry)
        tot = Counter()
        for _, u, g, c, _ in public:
            tot[u] += g
        print(t, capacity, len(public), len(tot), tot.most_common(2), flush=True)

    if policy not in ("fifo", "sjgg"):
        scheduler.alloc_job_sort = at_sort
    start = time.perf_counter()
    with (out / "arrivals.jsonl").open("w") as log:
        while not sim.exit_flag:
            sim.tic(sim.delta)
            if records:
                record = records.pop()
                launched = {x[0] for x in record["queue"]} - {
                    j["job_id"] for j in sim.cluster.job_list
                }
                record["launched"] = sorted(launched)
                if "result" in record:
                    assert set(record["result"].get("selected", [])) <= launched
                print(json.dumps(record, separators=(",", ":")), file=log, flush=True)
    n, jct, wait = sim.exp_summary(0)
    rows = sim.cluster.job_history.job_done_list
    assert len(rows) == len(selected) == n
    assert selected == {
        j["job_id"]: (
            j["user"],
            j["num_gpu"],
            j["num_cpu"],
            j["duration"],
            j["submit_time"],
        )
        for j in rows
    }
    with (out / "jobs.csv").open("w") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "job_id",
                "user",
                "submit_time",
                "num_gpu",
                "num_cpu",
                "duration",
                "jct",
            ],
            extrasaction="ignore",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "policy": policy,
        "n": n,
        "users": len({j["user"] for j in rows}),
        "makespan": sim.cur_time,
        "mean_jct": jct / n,
        "mean_wait": wait / n,
        "wall_s": time.perf_counter() - start,
        "sample_sha256": hashlib.sha256(
            json.dumps(sorted(selected.items())).encode()
        ).hexdigest(),
        "trace_sha256": hashlib.sha256(TRACE.read_bytes()).hexdigest(),
    }
    print(summary)
    (out / "metrics.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    experiment(sys.argv[1], sys.argv[2])
