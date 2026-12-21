"""Validate a second real model session and isolate errors versus elapsed time."""

import json
import sys
from pathlib import Path
from statistics import median

from measurements import group, save, score
from protocol import authorized, digest, permits
from split import pairs

from kernel import read


def run(root):
    out = root / "split"
    rows = read(out / "calls.jsonl")
    resident = json.loads((out / "resident.json").read_text())["models"][0]
    assert (
        resident["digest"]
        == json.loads((root / "resident.json").read_text())["models"][0]["digest"]
        and resident["size_vram"] > 0
    )
    assert (
        sum(
            "POST" in j and '"/api/chat"' in j
            for j in (out / "ollama.log").read_text().splitlines()
        )
        == len(rows) + 1
    )
    checks = []
    idx = {}
    for rec, (x, role, (fields, prompt, expected)) in zip(
        rows, pairs(root), strict=True
    ):
        r = x["contract"]
        assert (rec["rid"], rec["task"], rec["expected"]) == (x["id"], role, expected)
        assert rec["hash"] == digest(rec["request"]) and rec["elapsed_s"] > 0
        assert rec["request"]["messages"] == [
            {
                "role": "user",
                "content": prompt + "\n" + json.dumps(r["obs"], sort_keys=True),
            }
        ]
        assert rec["request"]["model"] == resident["name"]
        if rec["answer"] is not None:
            assert rec["done"] == "stop" and json.loads(rec["raw"]) == rec["answer"]
        pick = (rec["answer"] or {}).get(next(iter(fields)), "error")
        assert (pick == expected) == rec["valid"]
        legal = pick in r["access"] if role == "direct" else pick == expected
        idx[x["e"], x["i"], role] = rec
        checks.append(
            {
                "e": x["e"],
                "i": x["i"],
                "task": role,
                "options": len(r["access"]),
                "expected": expected,
                "pick": pick,
                "conform": int(legal),
                "correct": int(rec["valid"]),
                "elapsed_s": rec["elapsed_s"],
            }
        )
    assert len(idx) == 54
    save(out / "validation.csv", checks)
    totals = []
    for role in ["direct", "grant"]:
        for k in [0, 1, 2]:
            sub = [
                x for x in checks if x["task"] == role and (not k or x["options"] == k)
            ]
            totals.append(
                {
                    "task": role,
                    "options": k,
                    "n": len(sub),
                    "conform": sum(x["conform"] for x in sub),
                    "correct": sum(x["correct"] for x in sub),
                    "median_s": median(x["elapsed_s"] for x in sub),
                }
            )
    save(out / "accuracy.csv", totals)
    results = []
    for time in ["measured", "paired_max"]:
        for role in ["direct", "grant"]:
            for policy in ["fresh", "reuse"]:
                cache = {}
                series = []
                for x in read(root / "runs.jsonl"):
                    if x["actor"] != "serial":
                        continue
                    r = x["contract"]
                    e, i = x["e"], x["i"]
                    req = idx[e, i, role]
                    cost = (
                        req["elapsed_s"]
                        if time == "measured"
                        else max(idx[e, i, k]["elapsed_s"] for k in ("direct", "grant"))
                    )
                    hit = policy == "reuse" and authorized(r, cache.get(r["b"]))
                    if req["valid"] and not hit:
                        cache[r["b"]] = {"key": r["key"], "path": r["path"]}
                    h = x["history"]
                    base = h[-1]["end"]
                    c = x["B"]["end"] - x["B"]["start"]
                    ready = h[0]["end"] + (0 if hit else cost)
                    j = next(
                        (
                            j
                            for j, z in enumerate(h[:-1], 1)
                            if (hit or req["valid"])
                            and z["end"] >= ready
                            and permits(r, j, z["end"])
                        ),
                        0,
                    )
                    a = base + (c if j else 0)
                    b = h[j - 1]["end"] + c if j else x["B"]["end"]
                    series.append(
                        dict(
                            asked=int(not hit),
                            hits=int(hit),
                            invalid=int(not hit and not req["valid"]),
                            insert=int(bool(j)),
                            request_s=0 if hit else cost,
                            **score(r, a, b, base, c, bool(j)),
                        )
                    )
                results.append(
                    dict(clock=time, task=role, policy=policy, **group(series))
                )
    save(out / "replay.csv", results)
    print(
        "Checked all 54 paired requests, two timing assumptions and two reuse policies"
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
