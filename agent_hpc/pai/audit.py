"""Audit paired decisions and test whether feedback adds any unavailable jobs."""

import csv
import json
import sys
from pathlib import Path

from negotiate import fits, proposals, remaining, solve, use


def read(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


def check_match(source, record, model_calls):
    x = record["strategies"]
    p, a, c = x["parallel"], x["adaptive"], x["menu"]
    if p["status"] == "no_pair":
        assert not list(proposals(source["queue"], source["capacity"], "fifo"))
        assert all(not s["selected"] for s in x.values())
        return
    assert p["pair"] == a["pair"] == c["pair"]
    one, two = a["pair"]
    assert one[0] != two[0]
    assert a["query_a"] == p["query_a"] == remaining(a["cap"], [two[1]])
    assert a["reply_a"] == p["reply_a"]
    assert p["query_b"] == remaining(a["cap"], [one[1]])
    assert a["query_b"] == remaining(a["cap"], a["reply_a"])
    lookup = {j[0]: j for j in source["queue"]}
    for s in x.values():
        assert s["cap"] == source["capacity"]
        assert all(j[4] <= source["t"] for j in source["queue"])
        chosen = [lookup[i] for i in s["selected"]]
        assert len(chosen) == len(set(s["selected"])) and fits(use(chosen), s["cap"])
        assert all(j[1] in (one[0], two[0]) for j in chosen)
        assert one[1] in chosen and two[1] in chosen
        if s["mode"] != "menu":
            for side, u in zip("ab", [one, two]):
                rows = s["reply_" + side]
                assert all(lookup[j[0]] == j and j[1] == u[0] for j in rows)
                assert u[1] in rows and fits(use(rows), s["query_" + side])
            assert set(s["selected"]) <= {j[0] for j in s["reply_a"] + s["reply_b"]}
        if s["rank"] == "qwen":
            for k in ("llm", "inference_a", "inference_b"):
                if k in s:
                    assert model_calls[s[k]["hash"]]["tool"] == s[k]["tool"]
    # Strong control: an offline bound if B authorizes any subset of its original batch.
    # A remains fixed, B cannot add jobs outside its first reply. No further communication.
    subset = solve({"private": p["reply_b"], "cap": a["query_b"], "must": [two[1][0]]})[
        "reply"
    ]
    assert set(subset) <= {r[0] for r in p["reply_b"]}
    repacked = [j[0] for j in a["reply_a"]] + subset
    assert fits(use([lookup[i] for i in repacked]), a["cap"])
    assert (
        len(p["selected"]) <= len(repacked) <= len(a["selected"]) <= len(c["selected"])
    )
    return {
        "rank": a["rank"],
        "t": source["t"],
        "changed_query": int(a["query_b"] != p["query_b"]),
        "changed_reply": int(a["reply_b"] != p["reply_b"]),
        "extra_ids": len({r[0] for r in a["reply_b"]} - {r[0] for r in p["reply_b"]}),
        "changed_selected": int(set(p["selected"]) != set(a["selected"])),
        "parallel": len(p["selected"]),
        "repacked": len(repacked),
        "adaptive": len(a["selected"]),
        "central": len(c["selected"]),
    }


def summarize(folder):
    calls = {r["hash"]: r for r in read(folder / "calls.jsonl")}
    base = {x["t"]: x for x in read(folder / "observe/arrivals.jsonl")}
    allocated = {(x["rank"], x["t"]): x for x in read(folder / "admission.jsonl")}
    assert len(base) == 20
    output = []
    for item in read(folder / "fifo.jsonl") + read(folder / "qwen.jsonl"):
        result = check_match(base[item["t"]], item, calls)
        if not result:
            continue
        admission = allocated[(item["rank"], item["t"])]
        result.update(
            {
                m + "_all": admission[m]["starts"]
                for m in ("parallel", "adaptive", "menu")
            }
        )
        output.append(result)
    assert len(output) == len(allocated)
    for rank in ("fifo", "pressure", "qwen"):
        rows = [r for r in output if r["rank"] == rank]
        print(
            rank,
            len(rows),
            {k: sum(r[k] for r in rows) for k in rows[0] if k not in ("rank", "t")},
        )
    save(folder / "matched.csv", output)
    if (folder / "hpc/metadata.json").exists():
        rows = []
        for item in read(folder / "hpc/hpc2n.jsonl"):
            result = check_match(item, item, calls)
            result.update(month=item["month"])
            result.update(
                {
                    m + "_placed": len(d["firstfit"])
                    for m, d in item["strategies"].items()
                }
            )
            for d in item["strategies"].values():
                assert [j[0] for j in d["firstfit"]] == d["selected"][
                    : len(d["firstfit"])
                ]
            rows.append(result)
        assert len(rows) == len(
            json.loads((folder / "hpc/metadata.json").read_text())["months"]
        )
        print(
            "HPC2N",
            len(rows),
            {
                k: sum(r[k] for r in rows)
                for k in rows[0]
                if k not in ("rank", "t", "month")
            },
        )
        save(folder / "hpc2n.csv", rows)


def save(path, rows):
    with path.open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    summarize(Path(sys.argv[1]))
