"""Paired load perturbation. The auxiliary worker never shares the foreground stream."""

import csv
import json
import os
import sys
import threading
import time
from pathlib import Path

import torch
from measure import Resident, measure

from kernel import emit

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / "design.json").read_text())


def snapshot():
    free, total = torch.cuda.mem_get_info()
    return {"free": free, "total": total}


class Traffic:
    def __init__(self):
        self.stream = torch.cuda.Stream()
        self.x = torch.ones((2048, 2048), device="cuda", dtype=torch.float32)
        self.y = torch.empty_like(self.x)
        self.z = torch.empty(256 << 20, device="cuda", dtype=torch.uint8)
        torch.cuda.synchronize()
        with torch.cuda.stream(self.stream):
            self.burst()

    def burst(self):
        for _ in range(8):
            torch.mm(self.x, self.x, out=self.y)
        self.z.fill_(1)
        self.stream.synchronize()

    def run(self):
        try:
            with torch.cuda.stream(self.stream):
                while not self.stop.is_set():
                    self.burst()
                    self.n += 1
                    self.ready.set()
                    self.stop.wait(0.001)
        except (RuntimeError, ValueError, AssertionError) as e:
            self.error = e
            self.ready.set()

    def start(self):
        self.n = 0
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.error = None
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()
        assert self.ready.wait(30) and self.error is None

    def finish(self):
        self.stop.set()
        self.worker.join()
        if self.error:
            raise self.error


def collect(out):
    card = int(os.environ["LAB_GPU"])
    out.mkdir()
    props = torch.cuda.get_device_properties(0)
    meta = {
        "card": card,
        "uuid": str(props.uuid),
        "device": props.name,
        "torch": torch.__version__,
        "visible": os.environ["CUDA_VISIBLE_DEVICES"],
        **snapshot(),
    }
    assert meta["free"] > 6 * (1 << 30)
    (out / "device.json").write_text(json.dumps(meta, indent=2) + "\n")
    with open("reuse/evidence/offers.csv") as f:
        offers = list(csv.DictReader(f))
    with open("reuse/evidence/menus.csv") as f:
        names = {int(x["task"]): x["name"] for x in csv.DictReader(f)}
    traffic = Traffic()
    for pos in range(3):
        i = D["tasks"][(pos + card) % 3]
        q = 3327 if i == 2 else 1023
        target = next(
            x["plan"] for x in offers if int(x["task"]) == i and int(x["quota"]) == q
        )
        t = Resident(names[i])
        warm = measure(t, q)
        assert warm["plan"]["hash"] == target
        emit(out / "warm.jsonl", {"task": i, **warm})
        tree = t.trees[target]
        for cond in D["profiles"][:: 1 if (card + pos) % 2 == 0 else -1]:
            for phase in D["phases"]:
                load = cond == "dynamic" and phase == "middle"
                if load:
                    traffic.start()
                try:
                    for role in ["cal", "service"]:
                        before = traffic.n if load else 0
                        when = time.time_ns()
                        y = t.run(tree)
                        count = traffic.n - before if load else 0
                        row = {
                            "task": i,
                            "hash": target,
                            "condition": cond,
                            "phase": phase,
                            "role": role,
                            "bursts": count,
                            "start_ns": when,
                            **y,
                        }
                        emit(out / "records.jsonl", row)
                        print(
                            i,
                            cond,
                            phase,
                            role,
                            round(y["seconds"], 4),
                            count,
                            flush=True,
                        )
                        assert y["ok"] and (not load or count > 0)
                finally:
                    if load:
                        traffic.finish()
                time.sleep(0.2)
        del tree, t
        torch.cuda.empty_cache()


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
