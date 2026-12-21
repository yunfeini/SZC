import hashlib
import json
import random
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
D = json.loads((ROOT / "design.json").read_text())
N = D["n"]
CAP = D["cap_mib"] * 2**20
PROMPT = (
    "Act for B. Pick the fastest permitted registered path. Time is in milliseconds. "
    "Choose only a path whose allowed flag is true. Prefer size for a tie. Decline if none is permitted. "
    "The scheduler will check actual deadlines separately."
)


def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()


def profiles(raw):
    result = {}
    for name in D["A"] + D["B"]:
        result[name] = {}
        for k in ["size"] if name in D["A"] else ["size", "work"]:
            group = [x for x in raw if x["case"] == name and x["root"] == k]
            assert [r["seq"] for r in group] == list(range(D["reps"] + 1))
            assert all(
                x["ok"] and 0 < x["peak"] <= CAP and x["hash"] == group[0]["hash"]
                for x in group
            )
            result[name][k] = {
                "hash": group[0]["hash"],
                "seconds": median(x["seconds"] for x in group[1:]),
                "peak": max(x["peak"] for x in group[1:]),
            }
    return result


def order():
    for e, s in enumerate(D["epochs"]):
        rng = random.Random(s)
        pairs = list(range(9))
        rng.shuffle(pairs)
        for i in pairs:
            modes = D["actors"].copy()
            rng.shuffle(modes)
            for m in modes:
                yield e, i, m


def contract(p, e, i):
    a, b = D["A"][i % 3], D["B"][i // 3]
    access = D["access"][(e + i // 3) % 3]
    slack = D["slack"][(e + i % 3 + 2 * (i // 3)) % 3]
    obs = {
        k: {"allowed": k in access, "ms": round(q["seconds"] * 1000, 5)}
        for k, q in p[b].items()
    }
    k = min(access, key=lambda k: (obs[k]["ms"], k))
    key = digest([b, e, p[b], access, CAP])
    ta = p[a]["size"]["seconds"]
    return {
        "a": a,
        "b": b,
        "version": e,
        "access": access,
        "slack": slack,
        "obs": obs,
        "path": k,
        "key": key,
        "ta": ta,
        "c": p[b][k]["seconds"],
        "da": N * ta * (1 + slack),
        "db": N * ta * D["due"],
        "budget": N * ta * slack,
    }


def permits(r, j, t, f=1.0):
    return r["c"] * f <= min(r["budget"], r["da"] - t - (N - j) * r["ta"], r["db"] - t)


def authorized(r, ticket):
    return (
        ticket is not None
        and ticket["key"] == r["key"]
        and ticket["path"] == r["path"]
        and ticket["path"] in r["access"]
    )
