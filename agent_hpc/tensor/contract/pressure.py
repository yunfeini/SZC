"""Post-hoc dynamic replay. Only change the selector for direct and always."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from build import build
from run import HEAD


def run(root, tmp):
    build(tmp, sequential=True)

    def solve(args):
        s, p, r, g, h, l = args
        out = tmp / ("-".join(map(str, args)))
        subprocess.run([tmp / "sim", s, out, *map(str, (p, r, g, h, 2, l))], check=True)
        data = out.with_suffix(".csv").read_text().splitlines()
        assert len(data) == 2
        return data

    jobs = [
        (s, p, r, g, h, l)
        for r in range(13)
        for s, p in [("pai", 60), ("hpc", 600)]
        for h in (0, 20)
        for g in range(4)
        for l in range(3)
    ]
    with (
        (root / "sequential.csv").open("w") as f,
        ThreadPoolExecutor(max_workers=int(os.environ.get("WORKERS", "6"))) as pool,
    ):
        print(HEAD, file=f)
        for i, data in enumerate(pool.map(solve, jobs)):
            for row in data:
                print(row, file=f)
            if i % 96 == 95:
                print(i + 1, len(jobs), flush=True)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
