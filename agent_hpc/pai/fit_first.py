"""Same observed HPC2N states. Use AccaSim to check the second tenant's head before asking."""

import sys
from pathlib import Path

from audit import read, save
from negotiate import proposals, tenant
from redirect import SimulatorBase, hpc_allocator, hpc_placer


def inspect(x):
    validate = hpc_placer(x)
    allocate = hpc_allocator(x)

    def place(ids, skip=False):
        return [i for i, _ in allocate(ids, skip=skip)]

    jobs = [j[0] for j in x["queue"]]
    ref = x["strategies"]["adaptive"]
    a, b = ref["pair"]
    first = [j[0] for j in ref["reply_a"]]
    offered = ref["selected"]
    assert place(offered) == [i for i, _ in ref["firstfit"]]
    both = place(offered)
    active = None
    if place(first) != first:
        status = "A_unplaceable"
    else:
        for u, v in proposals(x["queue"], x["capacity"], "pressure"):
            if u[0] != a[0]:
                continue
            test = first + [v[1][0]]
            if place(test) == test:
                active = v
                break
        status = (
            "no_B_fits"
            if active is None
            else ("same" if active[0] == b[0] else "redirect")
        )
    if active:
        own = [j for j in x["queue"] if j[1] == active[0]]
        second = tenant.invoke(
            {"private": own, "cap": ref["query_b"], "must": [active[1][0]]}
        )["reply"]
        chosen = first + second
        assert place(chosen)[: len(first) + 1] == first + [active[1][0]]
    else:
        chosen = first
    return {
        "month": x["month"],
        "a": a[0],
        "b": b[0],
        "target": active[0] if active else "",
        "status": status,
        "base_pair": len(both),
        "fit_pair": len(place(chosen)),
        "base_all": len(validate(offered)),
        "fit_all": len(validate(chosen)),
        "fifo_skip": len(place(list(jobs), True)),
    }


if __name__ == "__main__":
    SimulatorBase._define_trace_logger(None)
    root = Path(sys.argv[1])
    rows = [inspect(x) for x in read(root / "hpc/hpc2n.jsonl")]
    save(root / "firstfit.csv", rows)
    from collections import Counter

    print(Counter(x["status"] for x in rows))
    print(
        {
            k: sum(x[k] for x in rows)
            for k in ["base_pair", "fit_pair", "base_all", "fit_all", "fifo_skip"]
        }
    )
