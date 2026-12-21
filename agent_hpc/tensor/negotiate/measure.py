"""On-device preflight records. Do not expose the tail in the pilot message."""

import json
import platform
import random
import sys
from pathlib import Path

import torch

from kernel import MiB, Task, cfg, clock, emit
from plan import options, rule


class Resident(Task):
    def describe(self, root, tree):
        d = super().describe(root, tree)
        self.trees[d["hash"]] = tree
        return d


def measure(t, q):
    t.trees = {}
    start = clock()
    choices = options(t, q * MiB)
    plan = choices.get(rule(choices))
    cpu = clock() - start
    row = {"name": t.name, "q": q, "cpu": cpu, "plan": plan}
    if not plan:
        return row
    tree = t.trees[plan["hash"]]
    assert tree.nslices >= 2
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    startmem = torch.cuda.memory_allocated()
    start = clock()
    value = 0j
    for i in range(tree.nslices):
        y = tree.contract_slice(t.arrays, i, backend="torch", implementation="cotengra")
        assert y.numel() == 1
        value += y.item()
        del y
        if i == 0:
            torch.cuda.synchronize()
            row.update(
                first=clock() - start,
                head_peak=torch.cuda.max_memory_allocated() - startmem,
            )
    torch.cuda.synchronize()
    full = clock() - start
    err = abs(value - t.check) / abs(t.check)
    assert err <= cfg["rtol"][t.dtype]
    row.update(
        full=full,
        peak=torch.cuda.max_memory_allocated() - startmem,
        rel=err,
        dtype=t.dtype,
        value=[value.real, value.imag],
        ref=[t.check.real, t.check.imag],
    )
    return row


def run(root):
    root.mkdir()
    d = json.loads(Path("negotiate/design.json").read_text())
    (root / "design.json").write_bytes(Path("negotiate/design.json").read_bytes())
    tab = json.loads(Path("scale/evidence/catalog.json").read_text())
    keys = sorted({(x["name"], x["quota"]) for x in tab if x["pred"]})
    props = torch.cuda.get_device_properties(0)
    (root / "device.json").write_text(
        json.dumps(
            {
                "uuid": str(props.uuid),
                "device": props.name,
                "torch": torch.__version__,
                "python": platform.python_version(),
                "cases": len(keys),
            },
            indent=2,
        )
        + "\n"
    )
    rng = random.Random(d["random_seed"])
    t = Task("qc_circuits-8")
    assert t.run(t.build("size"))["ok"]
    del t
    for trial in range(d["trials"]):
        order = keys.copy()
        rng.shuffle(order)
        for name, q in order:
            t = Resident(name)
            r = measure(t, q)
            emit(root / "trials.jsonl", dict(trial=trial, **r))
            print(
                trial,
                name,
                q,
                round(r["cpu"], 3),
                round(r.get("first", 0), 3),
                round(r.get("full", 0), 3),
                flush=True,
            )
            del t


if __name__ == "__main__":
    run(Path(sys.argv[1]))
