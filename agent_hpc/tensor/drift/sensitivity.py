"""Post-hoc sweep. Only the three extra plan classes have a shorter execution allowance."""

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from catalog import D
from run import HEAD


def sweep(root, tmp):
    s, p, k = D["primary"]
    # Apply the same discount to cal and service; no rescaling of measured planning cost.
    table = (root / "tables.txt").read_text().split()
    assert len(table) == 13 * 4 + 4 * 2 * 3 * 13 * 2 * 2
    outdirs = {}
    for reserve in [10, 20, 30]:
        out = tmp / f"cut{reserve}"
        out.mkdir()
        outdirs[reserve] = out
        data = table.copy()
        for i in range(13 * 4, len(data), 2):
            sec = float(data[i])
            bits = int(data[i + 1])
            data[i + 1] = str(
                sum(
                    1 << j
                    for j in range(18)
                    if bits & (1 << j)
                    and sec <= (1 - reserve / 100) * 0.5 * (1 << (j % 6))
                )
            )
        (out / "tables.txt").write_text(" ".join(data) + "\n")
    jobs = [(d, r, g) for r in range(13) for d in outdirs for g in D["cards"]]

    def solve(job):
        d, r, g = job
        out = outdirs[d]
        base = out / f"{r}-{g}"
        subprocess.run(
            [
                tmp / "sim",
                out,
                s,
                str(p),
                str(k),
                str(r),
                base,
                str(g),
                str(D["cooldown"]),
                str(D["phase_ticks"]),
            ],
            check=True,
        )
        lines = base.with_suffix(".csv").read_text().splitlines()
        assert len(lines) == 16
        return "".join(f"{d}," + x + "\n" for x in lines)

    with ThreadPoolExecutor(max_workers=5) as pool:
        body = "".join(pool.map(solve, jobs))
    (root / "sensitivity.csv").write_text("reserve," + HEAD + "\n" + body)


if __name__ == "__main__":
    sweep(Path(sys.argv[1]), Path(sys.argv[2]))
