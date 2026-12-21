"""A second 4090 checks reproducibility for paths selected by the fresh model and callback."""

import random
import sys
from pathlib import Path

import torch

from kernel import MiB, Task, cfg, emit, read


def main(root):
    picks = {}
    for folder in ["planning", "conservative"]:
        for r in read(root / folder / "offers.jsonl"):
            for a in ["model", "rule"]:
                if r[a] in r["plans"]:
                    p = r["plans"][r[a]]
                    picks[p["hash"]] = r["case"], p
    jobs = list(picks.values())
    random.Random(2026).shuffle(jobs)
    dest = root / "repeat.jsonl"
    assert not dest.exists()
    warm = Task(cfg["anchor"])
    print(
        torch.cuda.get_device_name(),
        len(jobs),
        warm.run(warm.build("size")),
        flush=True,
    )
    del warm
    for name, p in jobs:
        task = Task(name)
        q = task.build(p["root"])
        for i in p["cut"]:
            q.remove_ind_(i)
        assert task.describe(p["root"], q) == p
        print(name, p["slices"], flush=True)
        x = task.run(q)
        emit(dest, dict(case=name, **p, **x))
        print(x["ok"], x["peak"] / MiB, x["seconds"], flush=True)
        del task
        torch.cuda.empty_cache()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
