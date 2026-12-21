import csv
import hashlib
import json
import sys
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / "design.json").read_text())
TR = Path("stream/evidence")


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def write(p, rows):
    with p.open("w") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def lines(path):
    return list(map(json.loads, path.read_text().splitlines()))


def make(root):
    assert json.loads((root / "design.json").read_text()) == D
    inputs = [
        Path(p)
        for p in [
            "stream/sim.cpp",
            "scale/search.cpp",
            "scale/bounded.cpp",
            "negotiate/replay.cpp",
            "reuse/stage.py",
            "reuse/evidence/offers.csv",
            "reuse/evidence/menus.csv",
            "probe/evidence/profile.jsonl",
            "design.json",
            "../experiments/platform.xml",
            "reuse/evidence/runs.csv",
        ]
    ] + [TR / p for p in ["pai.txt", "hpc.txt", "design.json"]]
    (root / "inputs.json").write_text(
        json.dumps(
            {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs},
            indent=2,
        )
        + "\n"
    )
    menus = {
        (int(x["task"]), x["mode"]): int(x["base"])
        for x in read(Path("reuse/evidence/menus.csv"))
    }
    chosen = {
        int(x["task"]): x
        for x in read(Path("reuse/evidence/offers.csv"))
        if int(x["task"]) in D["tasks"] and int(x["extra"])
    }
    pre = {x["hash"]: x["seconds"] for x in lines(Path("probe/evidence/profile.jsonl"))}
    fields = []
    cells = {}
    plans = []
    for f in range(13):
        base = menus[f, "menu"]
        init = menus[f, "static8"]
        ext = init & ~base if f in chosen else 0
        price = pre[chosen[f]["plan"]] if f in chosen else 0
        cells[f] = ext
        plans.append({"task": f, "initial": init, "extra": ext, "forecast": price})
        fields.extend([base, init, ext, price])
    write(root / "plans.csv", plans)
    rtol = json.loads(Path("design.json").read_text())["rtol"]
    uuid = set()
    results = []
    for card in D["cards"]:
        path = root / f"gpu{card}"
        device = json.loads((path / "device.json").read_text())
        assert device["card"] == card and "4090" in device["device"]
        uuid.add(device["uuid"])
        warm = lines(path / "warm.jsonl")
        raw = lines(path / "records.jsonl")
        expected = []
        for pos in range(3):
            f = D["tasks"][(pos + card) % 3]
            assert (
                warm[pos]["task"] == f
                and warm[pos]["plan"]["hash"] == chosen[f]["plan"]
            )
            for cond in D["profiles"][:: 1 if (pos + card) % 2 == 0 else -1]:
                expected.extend(
                    (f, cond, phase, role)
                    for phase, role in product(D["phases"], ["cal", "service"])
                )
        assert [
            (x["task"], x["condition"], x["phase"], x["role"]) for x in raw
        ] == expected
        ref = {x["task"]: x["ref"] for x in warm}
        for x in raw:
            f = x["task"]
            assert x["hash"] == chosen[f]["plan"] and x["ref"] == ref[f]
            err = abs(complex(*x["value"]) - complex(*ref[f])) / abs(complex(*ref[f]))
            assert (
                x["ok"]
                and err == x["rel"] <= rtol[x["dtype"]]
                and x["peak"] > 0
                and x["seconds"] > 0
            )
            assert (x["bursts"] > 0) == (
                x["condition"] == "dynamic" and x["phase"] == "middle"
            )
        data = {(x["condition"], x["phase"], x["task"], x["role"]): x for x in raw}
        for c, ph, f, role in product(
            D["profiles"], D["phases"], range(13), ["cal", "service"]
        ):
            if f not in chosen:
                fields.extend([0, 0])
                continue
            x = data[c, ph, f, role]
            q = int(chosen[f]["quota"])
            assert cells[f] == int(chosen[f]["extra"])
            bits = sum(
                1 << j
                for j in range(18)
                if (1 << j) & cells[f]
                and x["peak"] <= q * (1 << 20)
                and x["seconds"] <= 0.5 * (1 << (j % 6))
            )
            fields.extend([x["seconds"], bits])
            results.append(
                {
                    "gpu": card,
                    "condition": c,
                    "phase": ph,
                    "task": f,
                    "role": role,
                    "seconds": x["seconds"],
                    "peak_mib": round(x["peak"] / (1 << 20), 4),
                    "mask": bits,
                    "lost": (cells[f] ^ bits).bit_count(),
                    "bursts": x["bursts"],
                }
            )
    assert len(uuid) == 4
    write(root / "samples.csv", results)
    (root / "tables.txt").write_text(" ".join(map(str, fields)) + "\n")


if __name__ == "__main__":
    make(Path(sys.argv[1]))
