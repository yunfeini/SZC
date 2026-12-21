"""Construct time-separated messages. Only public masks enter the first decision."""

import hashlib
import json
import sys
from pathlib import Path

from inputs import BASE, CATS, MB, Q, Test
from report import write

HERE = Path(__file__).resolve().parent
PREV = Path("scale/evidence")
D = json.loads((HERE / "design.json").read_text())


def load(p):
    return json.loads(p.read_text())


def cases():
    for mode in D["modes"]:
        for n in D["agents"]:
            yield mode, n


def words(b, q, mem, t):
    if mem > q * MB:
        return 0
    return (
        sum(1 << j for j, (cap, dur) in enumerate(CATS) if cap * MB >= mem and dur >= t)
        & ~b
    )


def cpu_message(plan, menu, b, q):
    if not plan or any(p["hash"] == plan["hash"] for p in menu):
        return 0, 0.0
    direct = next(x for x in menu if x["mode"] == plan["root"] + "1")
    seconds = direct["seconds"] * plan["ops"] / direct["ops"]
    return words(b, q, plan["largest"] * 3, seconds), seconds


def head_message(plan, b, q, first, peak):
    total = first * plan["slices"]
    return words(b, q, peak, total), total - first


def compile_table(root):
    old = Test(BASE)
    trials = list(map(json.loads, (root / "trials.jsonl").read_text().splitlines()))
    public = load(PREV / "catalog.json")
    expected = {(z["name"], z["quota"]) for z in public if z["pred"]}
    rec = {(x["trial"], x["name"], x["q"]): x for x in trials}
    assert (
        len(rec) == len(trials) == len(expected) * D["trials"]
        and load(root / "design.json") == D
    )
    assert load(root / "device.json")["cases"] == len(expected)
    for (i, n, q), x in rec.items():
        p = x["plan"]
        o = old.offers[n, q]
        assert p == o["menu"].get(o["choice"]) and x["cpu"] > 0
        if not p:
            continue
        assert 0 < x["first"] < x["full"] and 0 < x["head_peak"] <= x["peak"]
        ref = complex(*x["ref"])
        assert ref == complex(*old.real[p["hash"]]["ref"])
        assert (
            abs(complex(*x["value"]) - ref) / abs(ref)
            == x["rel"]
            <= {"complex64": 1e-4, "complex128": 1e-8}[x["dtype"]]
        )
    rows = []
    for i in range(D["trials"]):
        for z in public:
            n, q, b, m = z["name"], z["quota"], z["base"], z["menu"]
            x = rec.get((i, n, q))
            if not z["pred"]:
                assert not z["extra"]
                continue
            assert x
            plan = x["plan"]
            menu = old.menu(n, m)
            cm, ct = cpu_message(plan, menu, b, q)
            status = (
                "absent"
                if not plan
                else "duplicate"
                if any(p["hash"] == plan["hash"] for p in menu)
                else "new"
            )
            first = full = remain = 0.0
            sm = actual = bad = 0
            if status == "new":
                first, full = x["first"], x["full"]
                sm, remain = head_message(plan, b, q, first, x["head_peak"])
                cal = words(b, q, x["peak"], full)
                service = old.real[plan["hash"]]
                assert service["ok"]
                actual = cal & words(b, q, service["peak"], service["seconds"])
                bad = (cal & ~actual).bit_count()
            rows.append(
                {
                    "trial": i,
                    "menu": m,
                    "task": old.names.index(n),
                    "q": Q.index(q),
                    "status": status,
                    "cpu": x["cpu"],
                    "cpu_mask": cm,
                    "cpu_est": ct,
                    "first": first,
                    "slice_mask": sm,
                    "slice_est": remain,
                    "tail": full - first,
                    "extra": actual,
                    "unsafe": bad,
                }
            )
    write(root / "messages.csv", rows)
    with (root / "messages.txt").open("w") as f:
        for r in rows:
            print(
                r["trial"],
                int(r["menu"] == 5),
                r["task"],
                r["q"],
                int(r["status"] == "new"),
                *(
                    r[k]
                    for k in (
                        "cpu",
                        "cpu_mask",
                        "cpu_est",
                        "first",
                        "slice_mask",
                        "slice_est",
                        "tail",
                        "extra",
                    )
                ),
                file=f,
            )
    sources = [
        PREV / "catalog.txt",
        PREV / "catalog.json",
        PREV / "SHA256SUMS",
        BASE / "SHA256SUMS",
        Path("evidence/fixed.jsonl"),
        Path("scale/search.cpp"),
        Path("scale/bounded.cpp"),
    ]
    (root / "inputs.json").write_text(
        json.dumps(
            {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    compile_table(Path(sys.argv[1]))
