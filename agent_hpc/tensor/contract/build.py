"""Inject tenant contracts into a temporary copy of the original SimGrid replay."""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "reuse"))
from stage import stage


def build(root, sequential=False):
    stage(root)
    p = root / "stream/sim.cpp"
    src = p.read_text()
    for a, b in [
        ("prepare_views(z,user,tick);", "prepare_views(z,user,tick,credit);"),
        (
            "auto a = ask(b, trial, rule, credit, greedy);",
            "auto a = decide(b,tick,trial);",
        ),
        ("if (!static_masks) remember(a,user,tick,trial);", ""),
        ("if (!static_masks) account(z.owner[i],z.slot[sl]);", ""),
        ("bool ok = true;", "bool ok = settle(z.owner[i],z.slot[sl],tick);"),
        ("if (b.limit(trial, 8).first == 0)\n        ++hit;", ""),
    ]:
        assert src.count(a) == 1, a
        src = src.replace(a, b)
    p.write_text(src)
    (root / "stream/memory.hpp").write_bytes((HERE / "memory.hpp").read_bytes())
    driver = HERE / "sim.cpp"
    if sequential:
        header = root / "stream/memory.hpp"
        text = header.read_text()
        assert text.count("b.solve(arm == STEP, 8.)") == 1
        header.write_text(text.replace("b.solve(arm == STEP, 8.)", "b.solve(true, 8.)"))
        text = driver.read_text().replace(
            "bool audit = src", "bool audit = false && src"
        )
        assert text.count("worlds.emplace_back(") == 1
        driver = root / "sequential.cpp"
        driver.write_text(
            text.replace(
                "worlds.emplace_back(",
                "if (!c || (arm != REAL && arm != ALWAYS)) continue;\n      worlds.emplace_back(",
            )
        )
    lib = Path(
        os.environ.get("SIMGRID_PREFIX", Path.home() / ".cache/szc-simgrid/3.24/usr")
    )
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O3",
            "-march=native",
            "-I" + str(root),
            "-isystem",
            lib / "include",
            driver,
            "-L" + str(lib / "lib"),
            "-Wl,-rpath," + str(lib / "lib"),
            "-lsimgrid",
            "-o",
            root / "sim",
        ],
        check=True,
    )


if __name__ == "__main__":
    build(Path(sys.argv[1]))
