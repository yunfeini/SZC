"""Reconcile menu reachability, negative controls, and observations on a different device."""

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from assess import put
from challenge import matches
from kernel import cfg, read
from plan import bounds


def check(root):
    primary = read(root / "planning/offers.jsonl")
    backup = read(root / "conservative/offers.jsonl")
    fixed = read(root / "fixed.jsonl")
    cap = bounds(fixed)
    generated = {r["hash"]: r for r in read(root / "executed.jsonl")}
    repeated = {r["hash"]: r for r in read(root / "repeat.jsonl")}
    challenge = read(root / "challenge.jsonl")
    library = json.loads((root / "library.json").read_text())
    mkeys = {p["hash"] for x in library for p in x["library"].values()}
    unmatched = matches(root)
    assert {v["hash"] for _, v, _ in unmatched} == set(generated) - mkeys
    assert {v["hash"] for v in challenge} == {
        q["hash"] for _, p, s in unmatched for q in [p, s]
    }
    assert len(repeated) == len(read(root / "repeat.jsonl"))
    picked = {
        x["plans"][x[actor]]["hash"]
        for x in primary + backup
        for actor in ("model", "rule")
        if x[actor] in x["plans"]
    }
    assert picked == set(repeated)
    for x in list(repeated.values()) + challenge:
        err = abs(complex(*x["value"]) - complex(*x["ref"])) / abs(complex(*x["ref"]))
        assert (
            x["rel"] == err
            and x["ok"] == (err <= cfg["rtol"][x["dtype"]])
            and x["seconds"] > 0
        )
        if x["hash"] in generated:
            assert generated[x["hash"]]["ref"] == x["ref"]
    diffs = []
    for key, r in repeated.items():
        p = generated[key]
        diffs.append(
            {
                "case": r["case"],
                "hash": key,
                "device3_s": p["seconds"],
                "device1_s": r["seconds"],
                "device3_bytes": p["peak"],
                "device1_bytes": r["peak"],
                "same_eligibility": int(
                    all((p["peak"] <= v) == (r["peak"] <= v) for v in cap.values())
                ),
                "both_ok": int(r["ok"] and p["ok"]),
            }
        )
    put(root / "device_check.csv", diffs)
    pairs = defaultdict(dict)
    for x in primary + backup:
        pairs[x["case"], x["scenario"]][x["arm"]] = x
    matrix = []
    for (name, scenario), arms in sorted(pairs.items()):
        residual = cap[scenario]
        for signal in ("live", "masked", "guard"):
            for actor in ("rule", "model"):
                r = arms[signal]
                option = r[actor]
                p = r["plans"].get(option)
                plan_id = p["hash"] if p else None
                measured = generated.get(plan_id)
                second = repeated.get(plan_id)
                valid = bool(p and measured["ok"] and measured["peak"] <= residual)
                slow = bool(p and second["ok"] and second["peak"] <= residual)
                matrix.append(
                    {
                        "case": name,
                        "scenario": scenario,
                        "signal": signal,
                        "actor": actor,
                        "choice": option,
                        "count": len(r["plans"]),
                        "slices": p["slices"] if p else 0,
                        "known": int(plan_id in mkeys),
                        "hash": plan_id or "",
                        "ok": int(valid),
                        "second": int(slow),
                        "quota": residual,
                        "peak": measured["peak"] if p else 0,
                        "reason": "no_offer"
                        if not p
                        else "numeric"
                        if not measured["ok"]
                        else "quota"
                        if not valid
                        else "fits",
                    }
                )
    put(root / "admission.csv", matrix)
    z = {}

    def count(rows):
        return {
            "choices": len(rows),
            "valid": sum(x["ok"] for x in rows),
            "repeat": sum(x["second"] for x in rows),
            "reason": Counter(x["reason"] for x in rows),
            "known": sum(x["known"] for x in rows),
        }

    for actor in ["model", "rule"]:
        for arm in ["live", "masked", "guard"]:
            z[actor + "_" + arm] = count(
                [x for x in matrix if x["actor"] == actor and x["signal"] == arm]
            )
    z["library_hits"] = len(set(generated) & mkeys)
    z["generated"] = len(generated)
    z["repeated"] = len(diffs)
    z["consistent_quota"] = sum(d["same_eligibility"] for d in diffs)
    z["consistent_numeric"] = sum(d["both_ok"] for d in diffs)
    z["primary_calls"] = sum(r["model_s"] > 0 for r in primary)
    z["conservative_calls"] = sum(r["model_s"] > 0 for r in backup)
    for role in ["model", "rule"]:
        for ref in ["masked", "guard"]:
            hits = Counter()
            for key, arms in pairs.items():
                a, b = arms["live"], arms[ref]
                ha, hb = [r["plans"].get(r[role], {}).get("hash") for r in [a, b]]
                if a["obs"] == b["obs"]:
                    hits["same_input"] += 1
                if a["obs"] == b["obs"] and ha != hb:
                    hits["noise"] += 1
                if ha != hb:
                    if not ha or not hb:
                        hits["abstention_change"] += 1
                    elif a[role] == b[role]:
                        hits["same_method_new_graph"] += 1
                    else:
                        hits["different_method"] += 1
            z[role + "_vs_" + ref] = hits
    # Information affects the chosen action only if the observation differs. Decompose paired scores.
    data = list(csv.DictReader((root / "delivery.csv").open()))
    cells = {(x["case"], x["A"], x["method"]): x for x in data}
    contrasts = []
    for left, right in [
        ("model_live", "model_masked"),
        ("model_live", "model_guard"),
        ("model_live_equal", "model_masked_equal"),
        ("rule_live", "rule_masked"),
        ("rule_live", "rule_guard"),
        ("model_live", "rule_live"),
        ("model_live", "plus8"),
        ("rule_live", "plus8"),
        ("rule_hybrid5", "plus8"),
    ]:
        for f in ["fit"] + ["by_" + str(t) for t in cfg["deadlines"]]:
            wins = loss = unchanged = 0
            for key in pairs:
                a, b = cells[(*key, left)], cells[(*key, right)]
                diff = int(a[f]) - int(b[f])
                wins += int(diff > 0)
                loss += int(diff < 0)
                unchanged += int(diff != 0 and a["hash"] == b["hash"])
            contrasts.append(
                {
                    "left": left,
                    "right": right,
                    "criterion": f,
                    "wins": wins,
                    "losses": loss,
                    "net": wins - loss,
                    "changes_same_hash": unchanged,
                }
            )
    put(root / "contrasts.csv", contrasts)
    (root / "effects.json").write_text(json.dumps(z, indent=2) + "\n")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
