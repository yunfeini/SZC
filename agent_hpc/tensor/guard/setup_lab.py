import hashlib
import json
import sys
from pathlib import Path
from statistics import median

import cotengra
import torch

from kernel import MiB, Task, clock, emit
from plan import options, rule

ROOT = Path(__file__).resolve().parent
C = json.loads((ROOT / "config.json").read_text())
CAP = C["cap_mib"] * MiB


def tree(task, offer):
    q = task.build(offer["root"])
    for i in offer["cut"]:
        q.remove_ind_(i)
    assert task.describe(offer["root"], q) == {
        k: offer[k] for k in ["root", "slices", "cut", "hash", "largest", "ops"]
    }
    return q


def put(path, x):
    path.write_text(json.dumps(x, indent=2, ensure_ascii=False) + "\n")


def setup(root):
    root.mkdir()
    put(root / "design.json", C)
    put(
        root / "env.json",
        {
            "device": torch.cuda.get_device_name(),
            "device_id": str(torch.cuda.get_device_properties(0).uuid),
            "torch": torch.__version__,
            "cotengra": cotengra.__version__,
            "config_sha": hashlib.sha256(
                (ROOT / "config.json").read_bytes()
            ).hexdigest(),
        },
    )
    profiles = {}

    def measure(t, p):
        key = p["hash"]
        if key in profiles:
            return profiles[key]
        q = tree(t, p)
        samples = []
        for i in range(C["reps"] + 1):
            r = t.run(q)
            emit(root / "profile.jsonl", dict(case=t.name, seq=i, **p, **r))
            assert r["ok"]
            if i:
                samples.append(r)
        row = dict(
            case=t.name,
            **p,
            seconds=median(r["seconds"] for r in samples),
            peak=max(x["peak"] for x in samples),
        )
        profiles[key] = row
        print(
            t.name,
            p["root"],
            p["slices"],
            round(row["seconds"], 4),
            round(row["peak"] / MiB, 2),
            flush=True,
        )
        return row

    a_profiles = {}
    for n in C["A"]:
        task = Task(n)
        a_profiles[n] = measure(task, task.describe("size", task.build("size")))
        del task
    arms = []
    for n in C["B"]:
        task = Task(n)
        direct = [
            measure(task, task.describe(k, task.build(k))) for k in ("size", "work")
        ]
        direct.sort(key=lambda x: x["seconds"])
        for a, ap in a_profiles.items():
            room = CAP - ap["peak"]
            t0 = clock()
            proposed = options(task, room)
            ct = clock() - t0
            pool = [x for x in direct if x["peak"] <= room]
            choice = rule(proposed)
            if choice != "decline":
                selected = measure(task, proposed[choice])
                if selected["peak"] <= room:
                    pool.append(selected)
            assert pool
            arms.append(
                {
                    "a": a,
                    "b": n,
                    "ap": ap,
                    "direct": direct[0],
                    "compact": min(pool, key=lambda r: r["seconds"]),
                    "private": proposed,
                    "search_s": ct,
                }
            )
        del task
    put(root / "frozen.json", arms)


if __name__ == "__main__":
    setup(Path(sys.argv[1]))
