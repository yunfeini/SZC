"""Blind the planners to current full execution results. Evaluate each returned plan."""

import json
import random
import sys
from pathlib import Path

from measure import execute, inputs

from collect import NATIVE, write

QR = {**NATIVE, "method": "qr"}


def read(p):
    return list(map(json.loads, p.read_text().splitlines()))


def main(folder, pilot=False):
    cfg = json.loads((folder / "assisted/config.json").read_text())
    state = {c: inputs(c)[:2] for c in cfg["cases"]}
    records = []
    for source in ["refined"] if pilot else ["trial", "assisted"]:
        rows = read(folder / source / "actions.jsonl")
        assert len(rows) == 120
        for row in rows:
            if row["offered"]:
                records.append((source, row["b"], row["b_seq"], "gpu", row["plan"]))
    # Registered CPU/GPU plans are profiled on this device for each pilot stratum.
    for rep in (0, 1):
        for case in state:
            for lane, plan in [("cpu", NATIVE), ("gpu", QR)]:
                records.append(("default", case, rep, lane, plan))
    random.Random(42).shuffle(records)
    if pilot:
        folder = folder / "refined"
    f = folder / "actual.jsonl"
    assert not f.exists()
    for lane, plan in [("cpu", NATIVE), ("gpu", QR)]:
        x = execute(*state["HB/sherman1"], plan, lane, cfg)
        assert x["pass"]
        write(folder / "warmup.jsonl", {"lane": lane, **x})
    for src, c, seq, lane, plan in records:
        row = execute(*state[c], plan, lane, cfg)
        print(src, c, seq, lane, row["pass"], row["seconds"], flush=True)
        write(f, {"src": src, "case": c, "seq": seq, "lane": lane, "plan": plan, **row})


if __name__ == "__main__":
    main(Path(sys.argv[1]), "--pilot" in sys.argv)
