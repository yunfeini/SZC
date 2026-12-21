"""Test whether a richer fixed slice-count library already describes the newly produced plans."""

import json
import sys
from pathlib import Path

from execute import contracts
from kernel import Task, read


def audit(out):
    jobs = contracts(out)
    entries = []
    for name in sorted({k[0] for k in jobs.values()}):
        task = Task(name, False)
        pre = {}
        for base in ("work", "size"):
            for count in [1, 2, 4, 8, 16]:
                t = task.build(base, slices=count)
                p = task.describe(base, t)
                pre[base + str(count)] = p
        entries.append({"case": name, "library": pre})
    (out / "library.json").write_text(json.dumps(entries, indent=2) + "\n")
    keys = {p["hash"] for row in entries for p in row["library"].values()}
    print("known", len(keys & set(jobs)), "out of", len(jobs))
    for row in read(out / "planning/offers.jsonl"):
        if (
            row["arm"] == "live"
            and row["plans"]
            and row["plans"][row["model"]]["hash"] not in keys
        ):
            print(
                row["case"],
                row["scenario"],
                row["model"],
                row["plans"][row["model"]]["slices"],
            )


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
