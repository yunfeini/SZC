"""Matched intervention: freeze A's answer, separately update B's identity and B's question."""

import json
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from audit import read, save
from hpc2n import SYSTEM, FirstFit
from negotiate import fits, proposals, reconcile, remaining, tenant
from replay_step import dispatch
from workload import TRACE, Simulator

# isort: split
from accasim.base.simulator_class import SimulatorBase


def hpc_allocator(x):
    cores = json.loads(SYSTEM.read_text())["equivalence"]["processor"]["core"]
    jobs = {}
    for i, _, cpu, mem, _ in x["queue"]:
        n = cpu // cores
        assert cpu == cores * n and n > 0 and mem % n == 0
        jobs[i] = SimpleNamespace(
            id=i,
            requested_nodes=n,
            requested_resources={"core": cores, "mem": mem // n},
        )

    def allocate(ids, skip=False):
        alloc = FirstFit()
        alloc.node_names = list(x["availability"])
        alloc.set_resources(deepcopy(x["availability"]))
        return [
            [i, nodes]
            for _, i, nodes in alloc.allocating_method(
                [jobs[i] for i in ids], x["t"], skip=skip
            )
            if nodes
        ]

    assert allocate(list(jobs)) == x["original"]
    for decision in x["strategies"].values():
        assert allocate(decision["selected"]) == decision["firstfit"]
    return allocate


def hpc_placer(x):
    allocate = hpc_allocator(x)

    def launch(ids):
        first = set(ids)
        return {
            i
            for i, _ in allocate(ids + [j[0] for j in x["queue"] if j[0] not in first])
        }

    return launch


def intervene(x, reference, place):
    a, b = reference["adaptive"]["pair"]
    queue, cap = x["queue"], x["capacity"]
    answer = reference["adaptive"]["reply_a"]
    free = remaining(cap, answer)
    initial = remaining(cap, [a[1]])
    # Candidates see no other tenants. The cluster retains only eligible counts
    # and their existing FIFO heads when choosing the second recipient.
    candidates = [v for u, v in proposals(queue, cap, "pressure") if u[0] == a[0]]
    assert list(candidates[0]) == b
    counts = Counter(j[1] for j in queue if fits(j[2:4], free))
    updated = max(
        (v for v in candidates if fits(v[1][2:4], free)), key=lambda v: counts[v[0]]
    )
    result = {
        "t": x["t"],
        "a": a[0],
        "before": b[0],
        "after": updated[0],
        "redirect": int(b[0] != updated[0]),
        "a_jobs": [j[0] for j in answer],
        "initial": initial,
        "remaining": free,
        "candidates": len(candidates),
        "before_count": counts[b[0]],
        "after_count": counts[updated[0]],
    }
    for who, target in [("fixed", b), ("redirect", updated)]:
        for what, limit in [("static", initial), ("residual", free)]:
            name = who + "_" + what
            rows = [j for j in queue if j[1] == target[0]]
            reply = tenant.invoke(
                {"private": rows, "cap": limit, "must": [target[1][0]]}
            )["reply"]
            lookup = {j[0]: j for j in rows}
            chosen = reconcile(
                {"cap": cap, "reply_a": answer, "reply_b": [lookup[i] for i in reply]}
            )["selected"]
            if who == "fixed":
                ref = reference["parallel" if what == "static" else "adaptive"]
                assert chosen == ref["selected"]
            starts = place(chosen)
            result[name] = {
                "reply": reply,
                "selected": chosen,
                "starts": sorted(starts),
                "both": len(set(chosen) & starts),
            }
    return result


def main(root):
    SimulatorBase._define_trace_logger(None)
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
    fifo = {x["t"]: x for x in read(root / "observe/arrivals.jsonl")}
    for name in ("pai", "hpc2n"):
        rows = []
        samples = (
            read(root / "fifo.jsonl")
            if name == "pai"
            else read(root / "hpc/hpc2n.jsonl")
        )
        with (root / (name + "_redirect.jsonl")).open("w") as f:
            for item in samples:
                if name == "pai":
                    if item["rank"] != "pressure" or item["status"] != "ok":
                        continue
                    x = fifo[item["t"]]
                    place = lambda ids, snapshot=x: dispatch(snapshot, ids, jobs)
                else:
                    x = item
                    place = hpc_placer(x)
                rec = intervene(x, item["strategies"], place)
                print(json.dumps(rec, separators=(",", ":")), file=f, flush=True)
                row = {k: v for k, v in rec.items() if type(v) in (str, int)}
                for k, v in rec.items():
                    if isinstance(v, dict):
                        row[k + "_placed"] = v["both"]
                        row[k + "_all"] = len(v["starts"])
                rows.append(row)
        save(root / (name + "_redirect.csv"), rows)
        print(
            name,
            len(rows),
            {
                k: sum(r[k] for r in rows)
                for k in rows[0]
                if k.endswith(("_placed", "_all")) or k == "redirect"
            },
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
