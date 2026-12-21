"""Replay a single FIFO allocation at each observed epoch with Alibaba's own placer."""

import json
import sys
from pathlib import Path

from workload import TRACE, Scheduler, Simulator

# isort: split
from cluster import Cluster
from node import Node


def dispatch(snapshot, order, jobs):
    # The published single-pool policy only reads free CPU/GPU at this step.
    n = Node(id=1, num_gpus=6500, num_cpus=round(23.22 * 6500))
    gpu, cpu = snapshot["capacity"]
    assert n.alloc_res(n.num_gpus - gpu, n.num_cpus - cpu)
    cl = Cluster(node_list=[n], job_list=[], pattern=0)
    cl.cur_time = snapshot["t"]
    scheduler = Scheduler(
        alloc_policy=8, preempt_policy=2, sort_node_policy=3, cluster=cl
    )
    first = set(order)
    sequence = order + [r[0] for r in snapshot["queue"] if r[0] not in first]
    assert len(set(sequence)) == len(sequence) == len(snapshot["queue"])
    for i in sequence:
        result = scheduler.try_allocate_job_to_cluster(jobs[i].copy(), cl)
        if result == -1:
            break
    picked = {j["job_id"] for j in cl.job_runn_list}
    assert first <= picked
    return picked


def main(folder):
    source = Path(folder)
    snapshots = {
        x["t"]: x
        for x in map(
            json.loads, (source / "observe/arrivals.jsonl").read_text().splitlines()
        )
    }
    sim = Simulator(
        csv_file=TRACE,
        alloc_policy=8,
        preempt_policy=2,
        sort_node_policy=3,
        num_nodes=1,
        pattern=0,
        num_spare_node=0,
        num_gpus=6500,
        num_cpus=round(23.22 * 6500),
        random_seed=42,
        arrival_rate=1000,
        num_jobs_limit=20000,
    )
    sim.init_go()
    jobs = {j["job_id"]: j for j in sim.job_list + sim.cluster.job_list}
    assert len(snapshots) == 20
    for x in snapshots.values():
        for i, u, g, c, t in x["queue"]:
            assert [u, g, c, t] == [
                jobs[i][k] for k in ["user", "num_gpu", "num_cpu", "submit_time"]
            ]
            assert t <= x["t"]
        assert dispatch(x, [], jobs) == set(x["launched"])
    with (source / "admission.jsonl").open("w") as f:
        for name in ("fifo", "qwen"):
            for line in (source / (name + ".jsonl")).read_text().splitlines():
                match = json.loads(line)
                if match["status"] != "ok":
                    continue
                x = snapshots[match["t"]]
                ref = set(x["launched"])
                entry = {"t": x["t"], "rank": match["rank"], "fifo_starts": len(ref)}
                for mode, decision in match["strategies"].items():
                    launched = dispatch(x, decision["selected"], jobs)
                    entry[mode] = {
                        "starts": len(launched),
                        "plus": sorted(launched - ref),
                        "minus": sorted(ref - launched),
                    }
                print(json.dumps(entry, separators=(",", ":")), file=f)
    print("Verified the 20 observed Alibaba dispatches. Replayed matched arms.")


if __name__ == "__main__":
    main(sys.argv[1])
