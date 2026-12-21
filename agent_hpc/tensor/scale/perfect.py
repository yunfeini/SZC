"""Post-hoc diagnostic. A separate privileged replay replaces estimates with on-time edges."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from report import groups, read, write


def run(root):
    result = []
    with tempfile.TemporaryDirectory() as name:
        tmp = Path(name)
        subprocess.run(
            [
                "g++",
                "-O3",
                "-std=c++17",
                "-march=native",
                "scale/bounded.cpp",
                "-o",
                tmp / "search",
            ],
            check=True,
        )
        with (tmp / "oracle").open("w") as f:
            for a in json.loads((root / "catalog.json").read_text()):
                print(a["base"], a["extra"], a["delay"], 0, 0, file=f)
        for mode, n in groups():
            src = root / f"{mode}-{n}.txt"
            dst = tmp / "offline.csv"
            subprocess.run([tmp / "search", tmp / "oracle", src, dst], check=True)
            rows = read(dst)
            ref = read(src.with_suffix(".csv"))
            for x, y in zip(ref, rows, strict=True):
                assert all(x[k] == y[k] for k in ("n", "epoch", "menu"))
                assert x["best2"] == y["pred"] and int(x["best1"]) <= int(
                    y["fast_greedy_pred"]
                ) <= int(y["pred"])
            for i, m in enumerate([2, 5]):
                r = rows[i::2]
                joint = sum(int(x["pred"]) for x in r)
                greedy = sum(int(x["fast_greedy_pred"]) for x in r)
                result.append(
                    {
                        "mode": mode,
                        "n": n,
                        "menu": m,
                        "greedy": greedy,
                        "joint": joint,
                        "difference": joint - greedy,
                        "winning_queues": sum(
                            x["pred"] != x["fast_greedy_pred"] for x in r
                        ),
                        "strict": sum(
                            int(x["pred"]) > 0 == int(x["fast_greedy_pred"]) for x in r
                        ),
                    }
                )
    write(root / "perfect.csv", result)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
