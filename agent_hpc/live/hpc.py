"""Observe every upstream FIFO decision, including the epochs not retained as conflicts."""

import collections
import json
import sys
from pathlib import Path

from traces import hpc2n, proposals


def run(out):
    out.mkdir()
    counts = collections.Counter()
    original = hpc2n.Monitor

    class Count(original):
        def scheduling_method(self, cur_time, jobs, es_dict):
            order, rejected = super().scheduling_method(cur_time, jobs, es_dict)
            counts["epochs"] += 1
            if len(order) < 3:
                return order, rejected
            counts["queue_ge3"] += 1
            if all(j.user_id == order[0].user_id for j in order):
                return order, rejected
            counts["multi"] += 1
            free = self.resource_manager.current_availability
            cpu = sum(v["core"] for v in free.values())
            if cpu < 4:
                return order, rejected
            counts["free_ge4"] += 1
            cap = [cpu, sum(v["mem"] for v in free.values())]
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
            if next(proposals(queue, cap, "pressure"), None):
                counts["pair"] += 1
            return order, rejected

    hpc2n.Monitor = Count
    hpc2n.experiment(out)
    (out / "funnel.json").write_text(json.dumps(counts, indent=2))
    print(counts)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
