"""Execute each distinct proposed contraction exactly once, after planning. Share within matched comparisons."""

import random
import sys
from pathlib import Path

import torch

from kernel import MiB, Task, cfg, emit, read


def contracts(root):
    offers = read(root / "planning/offers.jsonl")
    assert len(offers) == 60
    distinct = {}
    for row in offers:
        for plan in row["plans"].values():
            key = plan["hash"]
            item = (row["case"], plan)
            assert distinct.get(key, item) == item
            distinct[key] = item
    return distinct


def main(root):
    plans = contracts(root)
    print("distinct", len(plans), flush=True)
    jobs = list(plans.values())
    random.Random(42).shuffle(jobs)
    assert not (root / "executed.jsonl").exists()
    warm = Task(cfg["anchor"])
    print("warmup", warm.run(warm.build("size")), flush=True)
    del warm
    for name, p in jobs:
        task = Task(name)
        q = task.build(p["root"])
        for ind in p["cut"]:
            q.remove_ind_(ind)
        assert task.describe(p["root"], q) == p
        result = dict(case=name, **p)
        try:
            result.update(task.run(q))
        except (RuntimeError, ValueError, RecursionError, MemoryError) as e:
            result.update(ok=False, error=str(e)[:200])
        emit(root / "executed.jsonl", result)
        print(
            name,
            p["root"],
            p["slices"],
            result["ok"],
            round(result.get("peak", 0) / MiB, 2),
            round(result.get("seconds", 0), 3),
            str(result.get("error", ""))[:80],
            flush=True,
        )
        del task
        torch.cuda.empty_cache()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
