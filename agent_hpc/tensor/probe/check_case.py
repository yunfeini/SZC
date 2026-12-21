import json
import sys
from pathlib import Path

from experiment import MB, Test, read, write
from witness import layout

from kernel import Task, cfg


def run(root):
    test = Test(root)
    out = root / "witness"
    w = json.loads((out / "case.json").read_text())
    assert read(root / "groups.jsonl")[18] == w
    assert len(set(json.loads((out / "gpu.json").read_text()))) == 2
    tasks = {n: Task(n, False) for n in w["tenants"]}

    def numeric(z):
        t = tasks[z["case"]]
        assert complex(*z["ref"]) == t.check and z["ok"] and z["dtype"] == t.dtype
        assert (
            abs(complex(*z["value"]) - t.check) / abs(t.check)
            == z["rel"]
            <= cfg["rtol"][t.dtype]
        )

    trials = read(out / "prepare.jsonl")
    values = read(out / "service.jsonl")
    assert len(trials) == 3
    order = []
    outcomes = []
    for rep, x in enumerate(trials):
        assert x["rep"] == rep
        grants = {int(k): v for k, v in x["grants"].items()}
        for u, q in [(0, 1023), (2, 3327)]:
            z = grants[u]
            numeric(z)
            assert z["case"] == w["tenants"][u] and z["q"] == q
            offer = test.offers[z["case"], q]
            assert all(z[k] == v for k, v in offer["menu"][offer["choice"]].items())
            assert (
                0
                <= z["start"]
                <= z["measured"]
                < z["end"]
                <= z["receipt"]
                <= z["ready"]
            )
            assert z["measured"] + z["seconds"] <= z["end"] + 1e-6
        assert max(z["start"] for z in grants.values()) < min(
            z["end"] for z in grants.values()
        )
        for mask, arm in enumerate(x["arms"]):
            g = {
                k: grants[k]
                for j, k in enumerate([0, 2])
                if mask & (1 << j) and grants[k]["peak"] <= grants[k]["q"] * MB
            }
            assert arm == [list(z) for z in layout(test, w, g)]
        served = {}
        for mask in x["service_order"]:
            hits = 0
            for i, j, h in x["arms"][mask]:
                record = values[len(order)]
                order.append((rep, mask, i, j, h))
                assert [record[k] for k in ("rep", "arm", "job", "slot", "hash")] == [
                    rep,
                    mask,
                    i,
                    j,
                    h,
                ]
                assert record["case"] == w["tenants"][w["owner"][i]]
                numeric(record)
                mem, s = w["slots"][j]
                assert record["fit"] == (
                    record["peak"] <= mem * MB and record["seconds"] <= s
                )
                hits += record["fit"]
            served[mask] = hits
        for mask in (1, 2):
            if mask not in served:
                assert x["arms"][mask] == x["arms"][0]
                served[mask] = served[0]
        for limit in [4, 8, 16]:
            mask = sum(
                1 << j for j, k in enumerate([0, 2]) if grants[k]["ready"] <= limit
            )
            outcomes.append(
                {
                    "rep": rep,
                    "limit": limit,
                    "first": grants[0]["ready"],
                    "second": grants[2]["ready"],
                    "received_mask": mask,
                    "base": served[0],
                    "only_first": served[1],
                    "only_second": served[2],
                    "both_unlimited": served[3],
                    "by_limit": served[mask],
                }
            )
    assert len(order) == len(values)
    write(out / "results.csv", outcomes)
    print(
        "Verified 6 probe calibrations and",
        len(values),
        "separately timed service calls",
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
