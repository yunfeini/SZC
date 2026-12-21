"""Post-replay external check of the single tensor plan crossing the 2 s cutoff."""

import json
import sys
from pathlib import Path
from statistics import median

from freeze import read


def measure(root):
    import torch
    from measure import Resident
    from measure import measure as plan_and_first

    root.mkdir()
    card = torch.cuda.get_device_properties(0)
    (root / "device.json").write_text(
        json.dumps(
            {
                "device": card.name,
                "uuid": str(card.uuid),
                "torch": torch.__version__,
                "cuda": torch.version.cuda,
            },
            indent=2,
        )
        + "\n"
    )
    with (root / "records.jsonl").open("w") as f:
        for block in range(3):
            t = Resident("qc_circuits-14")
            x = plan_and_first(t, 1023)
            plan = x["plan"]["hash"]
            tree = t.trees[plan]
            for k in range(11):
                y = t.run(tree) if k else {**x, "seconds": x["full"], "ok": True}
                row = {"block": block, "order": k, "plan_hash": plan, **y}
                f.write(json.dumps(row) + "\n")
                f.flush()
                print(block, k, round(y["seconds"], 5), flush=True)
            del tree, t


def check(root):
    rows = [json.loads(s) for s in (root / "records.jsonl").read_text().splitlines()]
    digest = next(
        x["plan"] for x in read(Path("reuse/evidence/offers.csv")) if x["task"] == "6"
    )
    assert [(x["block"], x["order"]) for x in rows] == [
        (b, k) for b in range(3) for k in range(11)
    ]
    assert all(
        x["plan_hash"] == digest
        and x["ok"]
        and x["seconds"] > 0
        and x["rel"] <= json.loads(Path("design.json").read_text())["rtol"][x["dtype"]]
        and x["peak"] <= 1023 * (1 << 20)
        for x in rows
    )
    summary = {}
    for k, order in [("first", False), ("reuse", True)]:
        subset = [r for r in rows if bool(r["order"]) == order]
        seconds = [r["seconds"] for r in subset]
        summary[k] = {
            "count": len(seconds),
            "le2": sum(v <= 2 for v in seconds),
            "min": min(seconds),
            "median": median(seconds),
            "max": max(seconds),
            "max_rel": max(r["rel"] for r in subset),
            "peak_mib": max(r["peak"] for r in subset) / (1 << 20),
        }
    print(summary)
    (root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    root = Path(sys.argv[1])
    if sys.argv[2:] != ["--check"]:
        measure(root)
    check(root)
