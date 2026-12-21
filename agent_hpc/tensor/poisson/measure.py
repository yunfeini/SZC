"""Periodic 3-D screened Poisson ensembles with manufactured finite-difference solutions."""

import json
import random
import sys
from math import pi
from pathlib import Path
from time import perf_counter as clock

import torch

HERE = Path(__file__).resolve().parent
MB = 1 << 20


def solve(n, count, width, shift=0.25):
    # Unit grid spacing. The manufactured solution is a sum of three axis modes.
    # Generate the RHS with a physical-space finite difference, never by multiplying by the FFT symbol.
    def grid(length):
        return torch.arange(length, device="cuda", dtype=torch.float64)

    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    mem = torch.cuda.memory_allocated()
    start = clock()
    h = 4 * torch.sin(grid(n) * pi / n).square()
    symbol = (
        h[:, None, None] + h[None, :, None] + h[None, None, : n // 2 + 1] + shift
    ).reciprocal_()
    error = torch.zeros((), device="cuda", dtype=torch.float64)
    for b in range(0, count, width):
        m = min(count - b, width)
        ids = grid(m)[:, None] + b

        def waves(k, ids=ids):
            return (
                grid(n)[None, :] * (ids.remainder(9) + k) * (2 * pi / n)
                + ids * 0.037 * k
            ).cos()

        x, y, z = waves(1), waves(3), waves(5)

        def diff(v):
            return (2 + shift) * v - v.roll(1, 1) - v.roll(-1, 1)

        rhs = (diff(x)[:, :, None, None] + diff(y)[:, None, :, None]) + diff(z)[
            :, None, None, :
        ]
        spectrum = torch.fft.rfftn(rhs, dim=(-3, -2, -1))
        del rhs
        spectrum.mul_(symbol)
        field = torch.fft.irfftn(spectrum, s=(n, n, n), dim=(-3, -2, -1))
        del spectrum
        field.sub_(x[:, :, None, None]).sub_(y[:, None, :, None]).sub_(
            z[:, None, None, :]
        )
        error = torch.maximum(error, field.abs_().amax())
        del field
    err = error.item()
    torch.cuda.synchronize()
    seconds = clock() - start
    return {
        "n": n,
        "count": count,
        "width": width,
        "seconds": seconds,
        "peak": torch.cuda.max_memory_allocated() - mem,
        "error": err,
    }


def pilot():
    solve(64, 2, 1)
    for n, w in [
        (128, 16),
        (160, 16),
        (192, 8),
        (224, 8),
        (256, 4),
        (288, 4),
        (320, 2),
        (336, 2),
        (360, 2),
        (384, 1),
    ]:
        for k in [1, w]:
            r = solve(n, w, k)
            print(
                n,
                k,
                w,
                round(r["peak"] / MB, 2),
                round(r["seconds"], 5),
                r["error"],
                flush=True,
            )


def run(root):
    from spec import D, choose, widths

    root.mkdir()
    (root / "design.json").write_bytes((HERE / "design.json").read_bytes())
    p = torch.cuda.get_device_properties(0)
    meta = {
        "torch": torch.__version__,
        "cuda": torch.version.cuda,
        "device": p.name,
        "uuid": str(p.uuid),
        "free_at_start": torch.cuda.mem_get_info()[0],
    }
    (root / "device.json").write_text(json.dumps(meta, indent=2) + "\n")
    rng = random.Random(D["seed"])
    jobs = [(n, c, w) for n, c in D["grids"] for w in widths(n)]

    def log(f, x):
        f.write(json.dumps(x) + "\n")
        f.flush()

    with (root / "planner.jsonl").open("w") as f:
        for trial in range(3):
            for n, c in D["grids"]:
                for q in D["quotas"]:
                    start = clock()
                    calls = 500
                    for _ in range(calls):
                        k = choose(n, q)
                    log(
                        f,
                        {
                            "n": n,
                            "quota": q,
                            "trial": trial,
                            "width": k,
                            "seconds": (clock() - start) / calls,
                            "loops": calls,
                        },
                    )
    with (root / "measurements.jsonl").open("w") as f:
        for trial in range(-1, D["trials"]):
            for role in ["warmup"] if trial < 0 else ["calibration", "service"]:
                rng.shuffle(jobs)
                for n, c, w in jobs:
                    rec = solve(n, w if trial < 0 else c, w)
                    assert rec["error"] < D["atol"]
                    log(f, dict(role=role, trial=trial, **rec))
                    print(
                        role,
                        trial,
                        n,
                        w,
                        round(rec["seconds"], 4),
                        round(rec["peak"] / MB, 3),
                        flush=True,
                    )


if __name__ == "__main__":
    if sys.argv[1] == "pilot":
        pilot()
    else:
        run(Path(sys.argv[1]))
