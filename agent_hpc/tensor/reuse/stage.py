"""Build a private variant of the frozen simulator without changing any original input hashes."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def stage(tmp):
    # Expand table indices from 13 shared templates to 128 tenant-local views.
    edits = {
        "scale/search.cpp": [("Public pub[2][13][3];", "Public pub[2][128][3];")],
        "scale/bounded.cpp": [],
        "negotiate/replay.cpp": [
            ("Record measured[3][2][13][3];", "Record measured[3][2][128][3];")
        ],
        "stream/sim.cpp": [
            ("struct World {", '#include "memory.hpp"\nstruct World : Memory {'),
            (
                "for (auto &row : m)\n      for (auto &p : row)",
                "for(int row=0;row<13;row++)\n      for (auto &p : m[row])",
            ),
            (
                "    Batch b(z, static_masks ? 0 : 1);",
                "    if (!static_masks) prepare_views(z,user,tick);\n    Batch b(z, static_masks ? 0 : 1);",
            ),
            (
                "    spent += a.charge;",
                "    if (!static_masks) remember(a,user,tick,trial);\n    spent += a.charge;",
            ),
            (
                "        ++u.served;",
                "        if (!static_masks) account(z.owner[i],z.slot[sl]);\n        ++u.served;",
            ),
        ],
    }
    for name, changes in edits.items():
        src = Path(name).read_text()
        for old, new in changes:
            assert src.count(old) == 1, old
            src = src.replace(old, new)
        p = tmp / name
        p.parent.mkdir(exist_ok=True)
        p.write_text(src)
    (tmp / "stream/memory.hpp").write_bytes((HERE / "memory.hpp").read_bytes())


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
