"""At each adopted response, compare actual starts to FIFO on that exact pending set."""

import csv
import sys
from collections import Counter
from pathlib import Path

from event_queue import CAP, csvrows, read


def audit(root):
    output = []
    for mode in ("rr", "mr", "rm", "conditional", "strict", "paid", "instant"):
        folder = root / (
            "online"
            if mode in ("paid", "instant")
            else "feedback"
            if mode == "conditional"
            else "contrast"
        )
        rows = csvrows(folder / (mode + ".csv"))
        jobs = {}
        for x in rows:
            key, arrived, g, c, d, jct = (
                int(x[k])
                for k in (
                    "job_id",
                    "submit_time",
                    "num_gpu",
                    "num_cpu",
                    "duration",
                    "jct",
                )
            )
            jobs[key] = (arrived, g, c, arrived + jct - d, arrived + jct)
        for event in read(folder / (mode + ".jsonl")):
            priority = event.get("applied", event["selected"] if event["valid"] else [])
            if not priority:
                continue
            t = event.get("at", event["received"])
            running = [j for j in jobs.values() if j[3] < t < j[4]]
            gpu = CAP[0] - sum(j[1] for j in running)
            cpu = CAP[1] - sum(j[2] for j in running)
            pending = sorted(
                [k for k, v in jobs.items() if v[0] <= t <= v[3]],
                key=lambda k: (jobs[k][0], k),
            )

            def launches(order, free_gpu, free_cpu, jobs=jobs):
                picked = set()
                for i in order:
                    _, g, c, _, _ = jobs[i]
                    if free_gpu >= g and free_cpu >= c:
                        picked.add(i)
                        free_gpu -= g
                        free_cpu -= c
                return picked

            regular = launches(pending, gpu, cpu)
            ids = set(priority)
            actual = launches(priority + [i for i in pending if i not in ids], gpu, cpu)
            assert actual == {i for i in pending if jobs[i][3] == t}
            assert ids <= actual
            output.append(
                {
                    "mode": mode,
                    "epoch": event["start"],
                    "action_time": t,
                    "priority": len(ids),
                    "already_startable": len(ids & regular),
                    "additional_priority": len(ids - regular),
                    "changed": int(actual != regular),
                    "fifo_count": len(regular),
                    "actual_count": len(actual),
                    "gained": len(actual - regular),
                    "displaced": len(regular - actual),
                }
            )
    with (root / "local_effects.csv").open("w") as f:
        w = csv.DictWriter(f, list(output[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(output)
    for mode in sorted({x["mode"] for x in output}):
        print(
            mode,
            Counter(
                {
                    k: sum(x[k] for x in output if x["mode"] == mode)
                    for k in (
                        "changed",
                        "priority",
                        "additional_priority",
                        "gained",
                        "displaced",
                    )
                }
            ),
        )


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
