"""New paired runs for requested plans and standalone menu. No LLM needed to verify a plan."""

import hashlib
import json
import random
import sys
from pathlib import Path

import torch
from setup_lab import put, tree

from kernel import MiB, Task, cfg, clock, emit, read
from plan import options, rule

ROOT = Path(__file__).resolve().parent
D = json.loads((ROOT / "design.json").read_text())


def inputs():
    fixed = read(Path("evidence/fixed.jsonl"))
    names = sorted(
        {
            r["case"]
            for r in fixed
            if r["case"] != cfg["anchor"]
            and r["slices"] == 1
            and r["seconds"] < 10
            and r["ok"]
        }
    )
    return names, [r for r in fixed if r["case"] in names]


def run(out):
    out.mkdir()
    names, fixed = inputs()
    put(out / "design.json", D)
    put(
        out / "environment.json",
        {
            "names": names,
            "device": torch.cuda.get_device_name(),
            "uuid": str(torch.cuda.get_device_properties(0).uuid),
            "torch": torch.__version__,
            "menu_sha": hashlib.sha256(
                Path("evidence/fixed.jsonl").read_bytes()
            ).hexdigest(),
        },
    )
    old = {r["hash"]: r for r in fixed}
    rng = random.Random(D["seed"])
    rng.shuffle(names)
    for n in names:
        t = Task(n)
        order = D["tiers_mib"].copy()
        rng.shuffle(order)
        pool = {
            r["hash"]: r
            for r in fixed
            if r["case"] == n and r["peak"] <= max(order) * MiB
        }
        for q in order:
            start = clock()
            menu = options(t, q * MiB)
            k = rule(menu)
            dur = clock() - start
            sel = menu.get(k)
            emit(
                out / "offers.jsonl",
                {"case": n, "q": q, "menu": menu, "choice": k, "search": dur},
            )
            if sel:
                pool[sel["hash"]] = dict(case=n, **sel)
        keys = list(pool)
        rng.shuffle(keys)
        for h in keys:
            row = pool[h]
            g = tree(t, row)
            memo = h in old
            if not memo:
                result = t.run(g)
                assert result["ok"]
                emit(
                    out / "profile.jsonl",
                    dict(case=n, **t.describe(row["root"], g), **result),
                )
            result = t.run(g)
            assert result["ok"]
            emit(
                out / "service.jsonl",
                dict(case=n, known=memo, **t.describe(row["root"], g), **result),
            )
            print(
                n,
                row["root"],
                row["slices"],
                memo,
                round(result["seconds"], 3),
                flush=True,
            )
        del t


if __name__ == "__main__":
    run(Path(sys.argv[1]))
