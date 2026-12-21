"""Paired physical actions with the same nonpreemptible first A call."""

import hashlib
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import torch
from setup_lab import CAP, C, tree

from kernel import MiB, Task, clock, emit
from race import run_scalar


class Bench:
    def __init__(self, root):
        self.profiles = json.loads((root / "frozen.json").read_text())
        self.signature = hashlib.sha256((root / "frozen.json").read_bytes()).hexdigest()
        self.tasks = {n: Task(n) for n in C["A"] + C["B"]}
        self.trees = {}
        for item in self.profiles:
            for k in ("ap", "direct", "compact"):
                p = item[k]
                if p["hash"] not in self.trees:
                    self.trees[p["hash"]] = tree(self.tasks[p["case"]], p)
        self.sa, self.sb = torch.cuda.Stream(), torch.cuda.Stream()
        self.pool = ThreadPoolExecutor(1)
        self.pool.submit(lambda: 0).result()
        for k in ("ap", "direct", "compact"):
            p = self.profiles[0][k]
            with torch.cuda.stream(self.sa if k == "ap" else self.sb):
                assert run_scalar(self.tasks[p["case"]], self.trees[p["hash"]])["ok"]
        torch.cuda.synchronize()

    def execute(self, index, seed, requested, controller=None, count=None):
        r = self.profiles[index]
        count = count or C["batch"]
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        base = torch.cuda.memory_allocated()

        def invoke(p, stream):
            with torch.cuda.stream(stream):
                begin = clock() - zero
                scalar = run_scalar(self.tasks[p["case"]], self.trees[p["hash"]])
                return dict(start=begin, end=clock() - zero, **scalar)

        history = []
        meta = {}
        zero = clock()
        history.append(invoke(r["ap"], self.sa))
        if controller is not None:
            mode, meta = controller(r, history[0]["end"], count)
        else:
            mode = requested
        assert mode in C["modes"]

        def next_b():
            return invoke(r["compact" if mode == "share" else "direct"], self.sb)

        if mode == "gap":
            b = next_b()
        elif mode == "share":
            future = self.pool.submit(next_b)
        for _ in range(count - 1):
            history.append(invoke(r["ap"], self.sa))
        if mode == "serial":
            b = next_b()
        elif mode == "share":
            b = future.result()
        torch.cuda.synchronize()
        peak = torch.cuda.max_memory_allocated() - base
        end = history[-1]["end"]
        ok = peak <= CAP and all(x["ok"] for x in history + [b])
        return {
            "seed": seed,
            "index": index,
            "requested": requested,
            "mode": mode,
            "inputs": self.signature,
            "count": count,
            "history": history,
            "B": b,
            "peak": peak,
            "ok": ok,
            "a_end": end,
            "b_end": b["end"],
            "overlap": b["start"] < end and b["end"] > history[1]["start"],
            "meta": meta,
        }

    def close(self):
        self.pool.shutdown()


def run(root):
    bench = Bench(root)
    path = root / "trials.jsonl"
    assert not path.exists()
    for seed in C["seeds"]:
        rng = random.Random(seed)
        indices = list(range(len(bench.profiles)))
        rng.shuffle(indices)
        for index in indices:
            modes = C["modes"].copy()
            rng.shuffle(modes)
            for mode in modes:
                r = bench.execute(index, seed, mode)
                emit(path, r)
                print(
                    seed,
                    index,
                    mode,
                    round(r["a_end"], 3),
                    round(r["b_end"], 3),
                    round(r["peak"] / MiB, 1),
                    r["ok"],
                    flush=True,
                )
    bench.close()


if __name__ == "__main__":
    run(Path(sys.argv[1]))
