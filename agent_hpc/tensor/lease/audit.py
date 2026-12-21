"""Audit timing, authorization history, numerical results and HTTP receipts offline."""

import json
import sys
from itertools import pairwise
from pathlib import Path

from protocol import CAP, PROMPT, D, N, authorized, contract, digest, order, profiles

from kernel import Task, cfg, read


def load(p):
    return json.loads(p.read_text())


def audit(root):
    assert load(root / "design.json") == D
    raw = read(root / "profile.jsonl")
    tasks = {n: Task(n, False) for n in D["A"] + D["B"]}
    desc = {
        (k, m): t.describe(m, t.build(m))
        for k, t in tasks.items()
        for m in (["size"] if k in D["A"] else ["size", "work"])
    }
    assert len(raw) == len(desc) * (D["reps"] + 1)

    def check(name, val, rel):
        task = tasks[name]
        assert abs(val - task.check) / abs(task.check) == rel <= cfg["rtol"][task.dtype]

    for z in raw:
        assert all(z[k] == v for k, v in desc[z["case"], z["root"]].items())
        assert complex(*z["ref"]) == tasks[z["case"]].check and z["seconds"] > 0
        check(z["case"], complex(*z["value"]), z["rel"])
    p = profiles(raw)
    assert p == load(root / "profiles.json")
    resident = load(root / "resident.json")["models"][0]
    assert resident["name"] == cfg["model"] and resident["size_vram"] > 0
    runs = read(root / "runs.jsonl")
    cache = {}
    calls = solved = 0
    for rid, (x, (e, i, mode)) in enumerate(zip(runs, order(), strict=True)):
        assert (x["id"], x["e"], x["i"], x["actor"]) == (rid, e, i, mode)
        r = contract(p, e, i)
        assert x["profiles"] == digest(p) and x["contract"] == r
        a, b = r["a"], r["b"]
        hist = x["history"]
        service = x["B"]
        assert x["ok"] and 0 < x["peak"] <= CAP and len(hist) == N
        assert all(l["end"] <= m["start"] for l, m in pairwise(hist))
        for name, v in [(a, v) for v in hist] + [(b, service)]:
            assert v["ok"] and 0 <= v["start"] < v["end"]
            check(name, complex(v["real"], v["imag"]), v["relative"])
            solved += 1
        prev = cache.get(b) if mode == "reuse" else None
        hit = prev is not None and prev["key"] == r["key"] and prev["path"] == r["path"]
        assert prev == x["old"] and hit == x["hit"] and hit == authorized(r, prev)
        req = x["info"]
        if mode == "fresh" or (mode == "reuse" and not hit):
            calls += 1
            assert (
                req["request"]["model"] == cfg["model"]
                and digest(req["request"]) == req["hash"]
            )
            assert req["request"]["messages"] == [
                {
                    "role": "user",
                    "content": PROMPT + "\n" + json.dumps(r["obs"], sort_keys=True),
                }
            ]
            assert (
                req["role"] == "B"
                and req["sent"] >= x["marks"][0]["t"]
                and req["ready"] >= req["sent"] + req["elapsed_s"] - 1e-6
            )
            if req["answer"] is not None:
                assert req["done"] == "stop" and json.loads(req["raw"]) == req["answer"]
                assert min(req["input_tokens"], req["output_tokens"]) > 0
            expected = {
                "key": r["key"],
                "path": (req["answer"] or {}).get("path"),
                "source": rid,
            }
            assert req["ticket"] == expected and req["valid"] == (
                expected["path"] == r["path"]
            )
            if req["valid"] and mode == "reuse":
                cache[b] = expected
        else:
            assert req is None
        used = False
        for j, z in enumerate(x["marks"], 1):
            t = z["t"]
            assert (
                j == z["j"] < N
                and hist[j - 1]["end"] <= t <= hist[j]["start"]
                and not used
            )
            fit = r["c"] <= min(
                r["budget"], r["da"] - t - (N - j) * r["ta"], r["db"] - t
            )
            assert fit == z["fit"]
            if mode == "rule" or hit:
                assert z["approved"]
            elif z["approved"]:
                assert req["valid"] and req["ready"] <= hist[j]["start"]
            if j > 1 and x["marks"][j - 2]["approved"]:
                assert z["approved"]
            used = fit and z["approved"]
            if used:
                assert t <= service["start"] < service["end"] <= hist[j]["start"]
                if req:
                    assert req["ready"] <= service["start"]
        assert used == x["insert"]
        if not used:
            assert service["start"] >= hist[-1]["end"] and len(x["marks"]) == (
                0 if mode == "serial" else N - 1
            )
    assert (
        sum(
            "POST" in l and '"/api/chat"' in l
            for l in (root / "ollama.log").read_text().splitlines()
        )
        == calls + 1
    )
    print(
        "Checked",
        len(raw),
        "calibrations",
        len(runs),
        "trials",
        solved,
        "complex outputs",
        calls,
        "HTTP choices",
    )


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
