"""Observe unmodified AccaSim FIFO/FirstFit. Recheck placements on the same state."""

import collections
import collections.abc
import datetime
import json
import os
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(os.environ["ACCASIM"]).resolve()
sys.path.insert(0, str(ROOT))
# Python >= 3.10 removed this re-export used by the upstream package.
if not hasattr(collections, "Mapping"):
    collections.Mapping = collections.abc.Mapping
from accasim.base.allocator_class import FirstFit
from accasim.base.scheduler_class import FirstInFirstOut
from accasim.base.simulator_class import Simulator

from negotiate import proposals, reorder

TRACE = ROOT / "workloads/HPC2N-2002-2.2.1-cln.swf"
SYSTEM = ROOT / "config/HPC2N.config"


class Monitor(FirstInFirstOut):
    """One paired observation per UTC month, no change in the reference schedule."""

    def __init__(self, log):
        super().__init__(FirstFit())
        self.log = log
        self.sampled = set()
        self.events = 0

    def scheduling_method(self, cur_time, jobs, es_dict):
        order, rejected = super().scheduling_method(cur_time, jobs, es_dict)
        self.events += 1
        month = datetime.datetime.fromtimestamp(
            cur_time, datetime.timezone.utc
        ).strftime("%Y-%m")
        if (
            month in self.sampled
            or len(order) < 3
            or all(j.user_id == order[0].user_id for j in order)
        ):
            return order, rejected
        available = self.resource_manager.current_availability
        free = [sum(v[k] for v in available.values()) for k in ("core", "mem")]
        if free[0] < 4:
            return order, rejected
        queue = [
            [
                j.id,
                j.user_id,
                j.requested_resources["core"] * j.requested_nodes,
                j.requested_resources.get("mem", 0) * j.requested_nodes,
                j.queued_time,
            ]
            for j in order
        ]
        if next(proposals(queue, free, "pressure"), None) is None:
            return order, rejected

        def placement(ids):
            allocator = FirstFit()
            allocator.set_resource_manager(self.resource_manager)
            dispatch = allocator.allocate(
                [es_dict[i] for i in ids], cur_time, skip=False
            )
            return [[i, nodes] for _, i, nodes in dispatch if nodes]

        record = {
            "month": month,
            "t": cur_time,
            "queue": queue,
            "capacity": free,
            "availability": available,
            "strategies": {},
        }
        for name in ["parallel", "adaptive", "menu"]:
            ids, s = reorder(queue, free, "pressure_" + name)
            s["firstfit"] = placement(ids)
            record["strategies"][name] = s
        assert available == self.resource_manager.current_availability
        record["original"] = placement([j.id for j in order])
        print(json.dumps(record, separators=(",", ":")), file=self.log, flush=True)
        self.sampled.add(month)
        print(month, len(jobs), len(self.sampled), self.events, flush=True)
        return order, rejected


def experiment(out, trace=TRACE):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    with (out / "hpc2n.jsonl").open("w") as f:
        probe = Monitor(f)
        sim = Simulator(
            str(trace),
            str(SYSTEM),
            probe,
            RESULTS_FOLDER_NAME=str(out),
            scheduling_output=False,
            statistics_output=True,
        )
        sim.start_simulation(system_status=False)
        stats = {
            "events": probe.events,
            "months": sorted(probe.sampled),
            "source_sha256": {
                p.name: sha256(p.read_bytes()).hexdigest() for p in [trace, SYSTEM]
            },
        }
        (out / "metadata.json").write_text(json.dumps(stats, indent=2) + "\n")


if __name__ == "__main__":
    experiment(sys.argv[1])
