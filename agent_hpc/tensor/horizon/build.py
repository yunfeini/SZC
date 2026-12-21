"""Stage a private SimGrid driver with a variable per-request dispatch horizon."""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "reuse"))
from stage import stage


def replace(text, changes):
    for a, b in changes:
        assert text.count(a) == 1, a
        text = text.replace(a, b)
    return text


def build(tmp):
    stage(tmp)
    p = tmp / "stream/sim.cpp"
    p.write_text(
        replace(
            p.read_text(),
            [
                ("prepare_views(z,user,tick);", "prepare_views(z,user,tick,credit);"),
                (
                    "auto a = ask(b, trial, rule, credit, greedy);",
                    "auto a = decide(b,tick,trial);",
                ),
                ("if (!static_masks) remember(a,user,tick,trial);", ""),
                (
                    "if (!static_masks) account(z.owner[i],z.slot[sl]);",
                    "finished[job.id]=tick;",
                ),
                ("bool ok = true;", "bool ok = settle(z.owner[i],z.slot[sl],tick);"),
                ("if (b.limit(trial, 8).first == 0)\n        ++hit;", ""),
                ("chance <= 3", "chance <= chances"),
                ("chance == 3", "chance == chances"),
                ("q.push_back(j);", "q.push_back(j); finished.push_back(0);"),
            ],
        )
    )
    (tmp / "stream/memory.hpp").write_text(
        replace(
            Path("contract/memory.hpp").read_text(),
            [
                (
                    "struct Memory {",
                    "struct Memory {\n" + (HERE / "select.inc").read_text(),
                ),
                ("b.solve(arm == STEP, 8.).keys", "selectOffers(b,tick)"),
            ],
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
