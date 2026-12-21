"""Actual sparse QR probes on a principal subproblem. Never expose the full outcomes."""

import random
from statistics import median

import numpy as np
from measure import execute

PLANS = {
    "native": {"method": "qr", "permutation": "native", "scaling": "none"},
    "equilibrated": {"method": "qr", "permutation": "rcm", "scaling": "row_max"},
}
PROMPT = "You are B's numerical agent. Two real GPU probes were run on a leading principal subproblem only. Choose a recipe with all probes passing. If both pass, prefer the smaller measured residual (integer units of 1e-17); break ties by lower median runtime. Decline if neither passed. Full solve will be checked against the original A,b."


def sample(a, b, cfg, seq):
    n = min(len(b) // 2, 512)
    sub = a[:n, :n].tocsr()
    rhs = b[:n]
    if np.linalg.norm(rhs) == 0:
        idx = np.argsort(-np.abs(b), kind="stable")[:n]
        sub = a[idx, :][:, idx].tocsr()
        rhs = b[idx]
    order = list(PLANS) * 2
    random.Random(cfg["seed"] + seq).shuffle(order)
    logs = []
    for name in order:
        x = execute(sub, rhs, PLANS[name], "gpu", cfg)
        logs.append({"recipe": name, **x})
    features = {"pilot_dimension": n}
    for key in PLANS:
        selected = [x for x in logs if x["recipe"] == key]
        ok = all(x["pass"] for x in selected)
        features[key] = {
            "all_passed": ok,
            "error_units": round(median(v["residual"] for v in selected) * 1e17)
            if ok
            else None,
            "median_us": round(median(x["seconds"] for x in selected) * 1e6),
        }
    return features, logs
