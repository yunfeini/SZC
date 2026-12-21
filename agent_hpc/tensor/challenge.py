"""Measure any generated path outside the ten-plan library, paired with the same fixed slice count."""

import json
import random
import sys
from pathlib import Path

import torch

from kernel import MiB, Task, cfg, emit, read


def matches(root):
    lib = {
        x["case"]: x["library"] for x in json.loads((root / "library.json").read_text())
    }
    unknown = {}
    for row in read(root / "planning/offers.jsonl"):
        menu = lib[row["case"]]
        for candidate in row["plans"].values():
            if not any(x["hash"] == candidate["hash"] for x in menu.values()):
                sibling = menu[candidate["root"] + str(candidate["slices"])]
                unknown[candidate["hash"]] = (row["case"], candidate, sibling)
    return list(unknown.values())


def main(root):
    dest = root / "challenge.jsonl"
    assert not dest.exists()
    warm = Task(cfg["anchor"])
    print(torch.cuda.get_device_name(), warm.run(warm.build("size")), flush=True)
    del warm
    for name, plan, fixed in matches(root):
        task = Task(name)
        pair = [("dynamic", plan), ("fixed", fixed)]
        random.Random(42).shuffle(pair)
        for label, item in pair:
            tree = task.build(item["root"])
            for symbol in item["cut"]:
                tree.remove_ind_(symbol)
            assert task.describe(item["root"], tree) == item
            print("start", name, label, flush=True)
            result = task.run(tree)
            emit(dest, dict(case=name, method=label, **item, **result))
            print(
                label, result["ok"], result["peak"] / MiB, result["seconds"], flush=True
            )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
