"""Compare joint and sequential two-lane choice under identical information."""

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from catalog import TR, load, write
from run import HEADER


def run(root, work):
    cases = ["tensor", "primary", "shape"]
    jobs = [
        (a, s, p, k, r)
        for r in range(13)
        for s, p, k in load(TR / "design.json")["scenarios"]
        for a in cases
    ]

    def execute(job):
        a, s, p, k, r = job
        prefix = work / f"test-{a}-{s}{p}-{r}"
        subprocess.run(
            [work / "solver", work / a, s, str(p), str(k), str(r), prefix, a],
            check=True,
        )
        rows = prefix.with_suffix(".csv").read_text().splitlines()
        assert len(rows) == 4
        print(a, s, p, r, flush=True)
        return [
            dict(info=a, **dict(zip(HEADER.split(","), row.split(","), strict=True)))
            for row in rows
        ]

    for a, filename in [("primary", "tables.txt"), ("shape", "shape.txt")]:
        (work / a).mkdir(exist_ok=True)
        (work / a / "tables.txt").write_bytes((root / filename).read_bytes())
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = [x for rows in pool.map(execute, jobs) for x in rows]
    write(root / "search.csv", results)


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
