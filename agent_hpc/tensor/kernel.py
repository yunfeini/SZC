import hashlib
import json
import random
import sys
import time
from pathlib import Path

import cotengra as ctg
import torch

from data import load

sys.setrecursionlimit(20000)
cfg = json.loads(Path("design.json").read_text())
MiB = 2**20
clock = time.perf_counter


def emit(path, r):
    with open(path, "a") as f:
        print(json.dumps(r, allow_nan=False), file=f)


def read(path):
    return list(map(json.loads, Path(path).read_text().splitlines()))


def cohort():
    for name in sorted(json.loads(Path("sources.json").read_text())):
        eq, a, paths, _result = load(name)
        yield {
            "name": name,
            "n": len(a),
            "out": len(eq.split("->")[1]),
            "dtype": str(a[0].dtype),
            "size": [p[1] for p in paths],
            "work": [p[2] for p in paths],
            "eligible": not eq.split("->")[1]
            and len(a) <= 4000
            and max(p[1] for p in paths) <= 27
            and max(p[2] for p in paths) <= 11.5,
        }


class Task:
    def __init__(self, name, reside=True):
        self.name = name
        eq, a, self.paths, check = load(name)
        self.check = complex(check)
        self.inputs = eq.split("->")[0].split(",")
        self.widths = {
            i: int(v)
            for term, t in zip(self.inputs, a, strict=True)
            for i, v in zip(term, t.shape, strict=True)
        }
        self.dtype = str(a[0].dtype)
        assert len({str(x.dtype) for x in a}) == 1 and eq.endswith("->") and self.check
        self.unit = a[0].dtype.itemsize
        if not reside:
            return
        self.arrays = [torch.as_tensor(x.copy(), device="cuda") for x in a]
        torch.cuda.synchronize()

    def build(self, root, slices=1, target=None):
        path = self.paths[int(root == "work")][0]
        tree = ctg.ContractionTree.from_path(self.inputs, "", self.widths, path=path)
        if target is not None and target < tree.max_size():
            tree = tree.slice(target_size=target, max_repeats=2, seed=42)
        if slices > 1:
            tree = tree.slice(target_slices=slices, max_repeats=2, seed=42)
        return tree

    def run(self, tree):
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        start = torch.cuda.memory_allocated()
        t0 = clock()
        total = 0j
        for i in range(tree.nslices):
            y = tree.contract_slice(
                self.arrays, i, backend="torch", implementation="cotengra"
            )
            assert y.numel() == 1
            total += y.item()
            del y
        torch.cuda.synchronize()
        cost = clock() - t0
        peak = torch.cuda.max_memory_allocated() - start
        err = abs(total - self.check) / abs(self.check)
        return {
            "peak": peak,
            "seconds": cost,
            "value": [total.real, total.imag],
            "ref": [self.check.real, self.check.imag],
            "dtype": self.dtype,
            "rel": err,
            "ok": err <= cfg["rtol"][self.dtype],
        }

    def describe(self, root, tree):
        cut = list(tree.sliced_inds)
        digest = hashlib.sha256(
            json.dumps(
                [self.name, root, self.paths[int(root == "work")][0], cut]
            ).encode()
        ).hexdigest()
        return {
            "root": root,
            "slices": int(tree.nslices),
            "cut": cut,
            "hash": digest,
            "largest": int(tree.max_size()) * self.unit,
            "ops": int(tree.total_flops()),
        }


def benchmark(out):
    out.mkdir()
    data = list(cohort())
    for r in data:
        emit(out / "cohort.jsonl", r)
    names = [x["name"] for x in data if x["eligible"]]
    names.remove(cfg["anchor"])
    random.Random(42).shuffle(names)
    names.insert(0, cfg["anchor"])
    print(torch.cuda.get_device_name(), torch.__version__, ctg.__version__, flush=True)
    for name in names:
        task = Task(name)
        if name == cfg["anchor"]:
            print("warmup", task.run(task.build("size")), flush=True)
        modes = cfg["fixed"].copy()
        random.Random(name).shuffle(modes)
        for m in modes:
            row = {"case": name, "mode": m}
            try:
                start = clock()
                tree = task.build(m[:-1], int(m[-1]))
                row.update(plan_s=clock() - start, **task.describe(m[:-1], tree))
                row.update(task.run(tree))
            except (RuntimeError, ValueError, RecursionError, MemoryError) as e:
                row.update(ok=False, error=str(e)[:200])
            print(
                name,
                m,
                row.get("ok"),
                round(row.get("peak", 0) / MiB, 2),
                round(row.get("seconds", 0), 3),
                str(row.get("error", ""))[:60],
                flush=True,
            )
            emit(out / "fixed.jsonl", row)
        del task
        torch.cuda.empty_cache()


if __name__ == "__main__":
    benchmark(Path(sys.argv[1]))
