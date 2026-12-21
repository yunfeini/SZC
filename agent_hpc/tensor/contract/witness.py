"""Follow a strict joint augmentation until the extra completion disappears."""

import csv
import gzip
import sys
from collections import defaultdict
from pathlib import Path

sys.path[:0] = [str(Path(d).resolve()) for d in ("stream", "drift")]
from audit import mix, pairs
from catalog import write


def case(root):
    traces = defaultdict(dict)
    with gzip.open(root / "log20.csv.gz", "rt") as f:
        for x in csv.DictReader(f):
            if x["rule"] in ("dynamic/adaptive", "dynamic/step"):
                traces[x["rule"].split("/")[1]][int(x["tick"])] = x
    a, b = traces["adaptive"], traces["step"]
    assert a.keys() == b.keys()
    first = next(
        t
        for t in a
        if any(a[t][k] != b[t][k] for k in ("assignment", "chosen", "action", "cost"))
    )
    assert first == 3827 and a[first]["action"] == "VD" and b[first]["action"] == "off"
    slots = [mix(first * 1000003 + i) % 18 for i in range(5)]
    assert slots == [5, 2, 1, 7, 1]
    owners = [
        int(x.split()[1])
        for x in Path("stream/evidence/pai.txt").read_text().splitlines()
    ]
    assert owners[19575:19581] == [159, 18, 29, 7, 159, 159]
    done = [set(), set()]
    rows = []
    tied = False
    paid = 0
    for t in a:
        sets = []
        for i, trace in enumerate((a, b)):
            ids = {j for j, slot in pairs(trace[t]["assignment"]) if slot >= 0}
            assert not ids & done[i]
            done[i] |= ids
            sets.append(ids)
        paid += float(a[t]["cost"]) - float(b[t]["cost"])
        if tied:
            assert sets[0] == sets[1]
        if t >= first and not tied:
            rows.append(
                {
                    "tick": t,
                    "joint": len(sets[0]),
                    "step": len(sets[1]),
                    "ahead": "|".join(map(str, sorted(done[0] - done[1]))),
                    "behind": "|".join(map(str, sorted(done[1] - done[0]))),
                    "lead": len(done[0]) - len(done[1]),
                    "extra_paid": round(paid, 7),
                    "joint_slots": a[t]["assignment"],
                    "step_slots": b[t]["assignment"],
                }
            )
            tied = done[0] == done[1]
    assert tied and len(done[0]) == 61995 and [x["lead"] for x in rows] == [1, 1, 1, 0]
    write(root / "witness.csv", rows)


if __name__ == "__main__":
    case(Path(sys.argv[1]))
