import hashlib
import json
import sys
from pathlib import Path
from statistics import median

from check import Independent, decode
from inputs import BASE, Test
from panel import PROMPT, cfg, panel
from report import read, write


def run(root, folder):
    out = root / "panel"
    result = []
    catalog = Test(BASE)
    model = json.loads((out / "resident.json").read_text())["models"][0]
    assert model["name"] == cfg["model"] and model["size_vram"] > 0
    calls = list(map(json.loads, (out / "calls.jsonl").read_text().splitlines()))
    assert (
        len(calls) == 48
        and sum(
            "POST" in s and '"/api/chat"' in s
            for s in (out / "ollama.log").read_text().splitlines()
        )
        == 49
    )
    rows = {n: read(folder / f"wide-{n}.csv") for n in [16, 32, 64]}
    for x, (c, f) in zip(calls, panel(folder, root), strict=True):
        assert x["condition"] == c and x["features"] == f
        req = x["request"]
        assert (
            req["model"] == cfg["model"]
            and x["hash"]
            == hashlib.sha256(json.dumps(req, sort_keys=True).encode()).hexdigest()
        )
        assert req["messages"] == [
            {"role": "user", "content": PROMPT + "\n" + json.dumps(f, sort_keys=True)}
        ]
        assert (
            x["done"] == "stop"
            and json.loads(x["raw"]) == x["answer"]
            and x["elapsed_s"] > 0
        )
        n, m, e = c["n"], c["menu"], c["epoch"]
        r = rows[n][e * 2 + (m == 5)]
        assert int(r["menu"]) == m and int(r["epoch"]) == e
        y = Independent(catalog, n, e, "wide", m)
        chosen = c[x["answer"]["bundle"]]
        keys = decode(r[chosen + "_keys"])
        v = y.gain(keys)
        lag = x["elapsed_s"]
        assert v == int(r[chosen + "_gain"])
        result.append(
            {
                "n": n,
                "menu": m,
                "epoch": e,
                "position": c["A"],
                "selected": chosen,
                "seconds": lag,
                "greedy": int(r["greedy_gain"]),
                "joint": int(r["joint_gain"]),
                "picked": v,
                "delayed": y.gain(keys, lag),
                "joint_delayed": y.gain(decode(r["joint_keys"]), lag),
            }
        )
    write(out / "decisions.csv", result)
    stats = []
    for n in [0, 16, 32, 64]:
        a = [x for x in result if not n or x["n"] == n]
        stats.append(
            dict(
                n=n,
                requests=len(a),
                choose_joint=sum(x["selected"] == "joint" for x in a),
                median_s=median(x["seconds"] for x in a),
                **{
                    k: sum(x[k] for x in a)
                    for k in ("greedy", "joint", "picked", "delayed", "joint_delayed")
                },
            )
        )
    write(out / "summary.csv", stats)
    print(stats[0])


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2] if len(sys.argv) > 2 else sys.argv[1]))
