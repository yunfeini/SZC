"""One common placement test for the four cells. No scientific tasks inserted into SWF/PAI."""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pai"))
import hpc2n
import workload
from audit import read, save
from negotiate import proposals, remaining, solve, tenant
from redirect import SimulatorBase, hpc_allocator
from replay_step import dispatch

CELLS = ("00", "01", "10", "11")


def decide(queue, cap, cell):
    """Bit 1 reveals A to B. Bit 2 allows B to draw outside its published prefix."""
    start = perf_counter()
    assert cell in CELLS
    opt = next(proposals(queue, cap, "pressure"), None)
    if not opt:
        return [], {"status": "no_pair", "selected": []}
    a, b = opt

    def reply(u, bound, private):
        assert all(j[1] == u[0] for j in private)
        picked = set(
            tenant.invoke({"cap": bound, "private": private, "must": [u[1][0]]})[
                "reply"
            ]
        )
        return [j for j in private if j[0] in picked]

    arows = reply(a, remaining(cap, [b[1]]), [j for j in queue if j[1] == a[0]])
    before = remaining(cap, [a[1]])
    after = remaining(cap, arows)
    own = [j for j in queue if j[1] == b[0]]
    # Fixed menu = maximum-count FIFO-tiebroken offer at the original bound.
    published = reply(b, before, own)
    bound = after if cell[0] == "1" else before
    offered = reply(b, bound, own if cell[1] == "1" else published)
    # Allow the same centralized re-packing of all previously authorized jobs in every cell.
    union = {j[0] for j in published + offered}
    subset = solve(
        {"private": [j for j in own if j[0] in union], "cap": after, "must": [b[1][0]]}
    )["reply"]
    chosen = [j[0] for j in arows] + subset
    assert a[0] != b[0] and set(subset) <= union and len(set(chosen)) == len(chosen)
    return chosen, {
        "status": "ok",
        "a": a[0],
        "b": b[0],
        "a_jobs": [j[0] for j in arows],
        "published": [j[0] for j in published],
        "offered": [j[0] for j in offered],
        "before": before,
        "after": after,
        "query": bound,
        "selected": chosen,
        "elapsed_s": perf_counter() - start,
    }


def snapshots(root, out):
    SimulatorBase._define_trace_logger(None)
    sim = workload.Simulator(
        csv_file=workload.TRACE,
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
    records = []
    with (out / "placement.jsonl").open("w") as f:
        for source, filename in [
            ("pai", "observe/arrivals.jsonl"),
            ("hpc", "hpc/hpc2n.jsonl"),
        ]:
            for x in read(root / filename):
                allocator = hpc_allocator(x) if source == "hpc" else None

                def place(ids, snapshot=x, alloc=allocator):
                    if alloc is None:
                        return dispatch(snapshot, ids, jobs)
                    order = ids + [
                        j[0] for j in snapshot["queue"] if j[0] not in set(ids)
                    ]
                    return {i for i, _ in alloc(order)}

                ref = place([])
                assert ref == set(
                    x["launched"] if source == "pai" else [j for j, _ in x["original"]]
                )
                anchors = []
                for cell in CELLS:
                    ids, event = decide(x["queue"], x["capacity"], cell)
                    starts = place(ids)
                    event.update(
                        source=source, cell=cell, t=x["t"], launched=sorted(starts)
                    )
                    print(json.dumps(event, separators=(",", ":")), file=f)
                    anchors.append((event.get("a_jobs"), event.get("published")))
                    records.append(
                        {
                            "source": source,
                            "t": x["t"],
                            "cell": cell,
                            "pair": int(bool(ids)),
                            "new_offered": len(
                                set(event.get("offered", []))
                                - set(event.get("published", []))
                            ),
                            "selected": len(ids),
                            "placed": len(set(ids) & starts),
                            "all_starts": len(starts),
                            "new_starts": len(starts - ref),
                            "displaced": len(ref - starts),
                        }
                    )
                assert all(k == anchors[0] for k in anchors)
    save(out / "placement.csv", records)


def loop(out, smoke):
    metrics = []
    users = []
    reference = None
    for cell in CELLS:
        folder = out / cell
        workload.experiment(
            cell, folder, controller=decide, sample=250 if smoke else 20000
        )
        meta = json.loads((folder / "metrics.json").read_text())
        with (folder / "jobs.csv").open() as f:
            completed = list(csv.DictReader(f))
        assert len(completed) == len({j["job_id"] for j in completed}) == meta["n"]
        byuser = defaultdict(list)
        for j in completed:
            byuser[j["user"]].append(int(j["jct"]) - int(j["duration"]))
        if reference is None:
            reference = byuser, meta["sample_sha256"]
        assert meta["sample_sha256"] == reference[1]
        effects = []
        for user, waits in byuser.items():
            assert min(waits) >= 0 and len(waits) == len(reference[0][user])
            diff = mean(waits) - mean(reference[0][user])
            effects.append(diff)
            users.append(
                {
                    "cell": cell,
                    "user": user,
                    "n": len(waits),
                    "mean_wait": mean(waits),
                    "change_vs_00": diff,
                }
            )
        times = sorted(t for v in byuser.values() for t in v)
        assert abs(mean(times) - meta["mean_wait"]) < 1e-6
        metrics.append(
            {
                **meta,
                "p95_wait": times[(95 * len(times) - 1) // 100],
                "users_worse": sum(d > 0 for d in effects),
                "worst_change": max(effects),
            }
        )
    save(out / "loop.csv", metrics)
    save(out / "users.csv", users)


def prefix(out):
    path = out / "prefix.swf"
    count = 0
    with hpc2n.TRACE.open("rb") as src, path.open("wb") as f:
        for line in src:
            f.write(line)
            if not line.startswith(b";") and line.strip():
                count += 1
            if count == 500:
                break
    hpc2n.experiment(out / "prefix", path)


if __name__ == "__main__":
    stage, inp, target, mode = sys.argv[1:]
    dest = Path(target)
    dest.mkdir(exist_ok=True)
    if stage == "prefix":
        prefix(dest)
    elif stage == "loop":
        loop(dest, mode == "smoke")
    elif stage == "snapshots":
        snapshots(Path(inp), dest)
    else:
        raise ValueError(stage)
