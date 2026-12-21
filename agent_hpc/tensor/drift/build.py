"""Instrument the original replay in a temporary directory with version-checked hooks."""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "reuse"))
from stage import stage


def build(tmp):
    stage(tmp)
    p = tmp / "stream/sim.cpp"
    src = p.read_text()
    for old, new in [
        (
            "auto a = ask(b, trial, rule, credit, greedy);",
            "auto a = restore(b,tick,trial,credit);",
        ),
        ("if (!static_masks) remember(a,user,tick,trial);", ""),
        ("if (!static_masks) account(z.owner[i],z.slot[sl]);", ""),
        ("bool ok = true;", "bool ok = settle(z.owner[i],z.slot[sl],tick,a,trial);"),
        ("if (b.limit(trial, 8).first == 0)\n        ++hit;", ""),
    ]:
        assert src.count(old) == 1
        src = src.replace(old, new)
    p.write_text(src)
    (tmp / "stream/memory.hpp").write_bytes((HERE / "drift.hpp").read_bytes())
    lib = Path(
        os.environ.get("SIMGRID_PREFIX", Path.home() / ".cache/szc-simgrid/3.24/usr")
    )
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O3",
            "-march=native",
            "-I" + str(tmp),
            "-isystem",
            lib / "include",
            HERE / "sim.cpp",
            "-L" + str(lib / "lib"),
            "-Wl,-rpath," + str(lib / "lib"),
            "-lsimgrid",
            "-o",
            tmp / "sim",
        ],
        check=True,
    )


if __name__ == "__main__":
    build(Path(sys.argv[1]))
