"""Independent physical control. Every unfinished pilot gets the full extension."""

import json
import sys
from itertools import product
from pathlib import Path
from statistics import median

from measure import inputs

from collect import a_session, write
from execute import read
from results import save


def collect(root):
    cfg = json.loads((root / "refined/config.json").read_text())
    state = {c: inputs(c) for c in cfg["cases"]}
    path = root / "rule_a.jsonl"
    assert not path.exists()
    for i, (c, prec) in enumerate(product(cfg["cases"], cfg["preconditioners"])):

        def rule(role, context, fields, prompt, idx):
            ok = context["solver_status"] == 0 and context["relative_residual"] <= 1e-7
            return {"action": "publish" if ok else "extend"}, None, 0.0

        write(path, a_session(state, cfg, rule, c, prec, i))


def compare(root):
    cfg = json.loads((root / "refined/config.json").read_text())
    prior = json.loads((root / "refined/prior.json").read_text())
    original = read(root / "refined/a.jsonl")
    baseline = read(root / "rule_a.jsonl")
    defaults = {
        (r["case"], r["seq"], r["lane"]): r
        for r in read(root / "refined/actual.jsonl")
        if r["src"] == "default"
    }
    assert len(baseline) == len(original) == 12
    rows = []
    for src, data in [("rule", baseline), ("model", original)]:
        for a in data:
            c = a["case"]
            check = a["extension"] or a["test"]
            assert a["released"] == (
                a["valid"] and check["info"] == 0 and check["residual"] <= 1e-7
            )
            other = next(
                v for v in original if v["case"] == c and v["prec"] == a["prec"]
            )
            assert a["test"]["ok"] == other["test"]["ok"]
            rep = cfg["preconditioners"].index(a["prec"])
            for b, t, d in product(cfg["cases"], cfg["opening_s"], cfg["service_s"]):
                if c == b:
                    continue
                done = a["released"] and a["elapsed_s"] + cfg["confirmation_s"] <= t
                ea = 0 if done else prior[c]["cpu"]
                gpu = max(ea, prior[b]["gpu"]) < ea + prior[b]["cpu"]
                pa = defaults[c, rep, "cpu"]
                pb = defaults[b, rep, "gpu" if gpu else "cpu"]
                ta = 0 if done else pa["seconds"]
                tb = pb["seconds"] + (0 if gpu else ta)
                result = int((done or pa["pass"]) and ta <= d + 1e-9) + int(
                    pb["pass"] and tb <= d + 1e-9
                )
                rows.append(
                    {
                        "actor": src,
                        "a": c,
                        "prec": a["prec"],
                        "b": b,
                        "opening": t,
                        "window": d,
                        "released": int(done),
                        "gpu": int(gpu),
                        "result": result,
                    }
                )
        print(
            src,
            "extended",
            sum(bool(a["extension"]) for a in data),
            "released",
            sum(a["released"] for a in data),
            "median s",
            median(a["elapsed_s"] for a in data),
            "delivered",
            sum(r["result"] for r in rows if r["actor"] == src),
        )
    assert (
        sum(r["result"] for r in rows if r["actor"] == "model")
        == json.loads((root / "refined/summary.json").read_text())["result"][
            "gpu_ahead_delivered"
        ]
    )
    save(root / "rule_a.csv", rows)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    if "--collect" in sys.argv:
        collect(root)
    compare(root)
