"""Exploratory strong baselines on the unrestricted candidate list."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from run import KEY, build


def run(root, tmp):
    build(tmp)

    def solve(job):
        p = tmp / ("extra-" + "-".join(map(str, job)))
        subprocess.run([tmp / "sim", job[0], p, *map(str, job[1:]), "gate"], check=True)
        data = p.with_suffix(".csv").read_text()
        assert len(data.splitlines()) == 8
        return data

    jobs = [
        (s, p, r, g, l)
        for r in range(13)
        for s, p in [("pai", 60), ("hpc", 600)]
        for g in range(4)
        for l in range(3)
    ]
    with (
        ThreadPoolExecutor(max_workers=int(os.environ.get("WORKERS", "6"))) as pool,
        (root / "gates.csv").open("w") as f,
    ):
        print(
            KEY
            + ",solver,submitted,served,paid,failed,exhausted,multi,triggers,activated",
            file=f,
        )
        for i, rows in enumerate(pool.map(solve, jobs)):
            f.write(rows)
            if (i + 1) % 48 == 0:
                print(i + 1, flush=True)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
