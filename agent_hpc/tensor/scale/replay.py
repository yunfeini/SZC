"""Recompile both CPU implementations. Timing is checked for plausibility only."""

import subprocess
import sys
import tempfile
from pathlib import Path

from report import read


def main(root):
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp)
        for program in ["bounded", "search"]:
            binary = d / program
            subprocess.run(
                [
                    "g++",
                    "-O3",
                    "-march=native",
                    "-std=c++17",
                    f"scale/{program}.cpp",
                    "-o",
                    binary,
                ],
                check=True,
            )
            total = 0
            for f in sorted(root.glob("*-*.txt")):
                target = root / "bounds" if program == "bounded" else root
                ref = read(target / f.with_suffix(".csv").name)
                count = 500 if program == "bounded" or f.stem == "check-4" else 2
                sample = d / "sample"
                sample.write_text("".join(f.read_text().splitlines(True)[:count]))
                subprocess.run(
                    [binary, root / "catalog.txt", sample, d / "observed.csv"],
                    check=True,
                )

                def stable(x):
                    return {k: v for k, v in x.items() if not k.endswith("_us")}

                for a, b in zip(
                    ref[: count * 2], read(d / "observed.csv"), strict=True
                ):
                    assert stable(a) == stable(b), (f, a, b)
                    assert all(float(v) >= 0 for k, v in a.items() if k.endswith("_us"))
                    total += 1
            print(program, total, "matching records, excluding raw clock readings")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
