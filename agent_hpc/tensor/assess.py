"""Link offers to fresh model requests and physical path measurements, then make paired comparisons."""

import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import median

from data import load
from execute import contracts
from kernel import MiB, Task, cfg, cohort, read
from plan import PROMPT, bounds, observe, options, rule


def put(p, rows):
    with p.open("w") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def audit(root, check_graphs):
    fixed = read(root / "fixed.jsonl")
    chosen = []
    for prefix, offset in [("planning", 0), ("conservative", 60)]:
        entries = read(root / prefix / "offers.jsonl")
        assert len(entries) == (60 if offset == 0 else 30)
        assert all((r["arm"] == "guard") == (offset == 60) for r in entries)
        chosen.extend([{**r, "seq": r["seq"] + offset} for r in entries])
    calls = read(root / "planning/calls.jsonl") + [
        {**r, "seq": r["seq"] + 60} for r in read(root / "conservative/calls.jsonl")
    ]
    assert read(root / "cohort.jsonl") == list(cohort())
    names = [
        k["name"] for k in cohort() if k["eligible"] and k["name"] != cfg["anchor"]
    ]
    cap = bounds(fixed)
    inputs = {c["seq"]: c for c in calls}
    assert {r["seq"] for r in chosen if r["plans"]} == set(inputs)
    assert len(calls) == len(inputs)
    http = sum(
        "POST" in s and '"/api/chat"' in s
        for folder in ("planning", "conservative")
        for s in (root / folder / "ollama.log").read_text().splitlines()
    )
    assert http == 2 + len(calls)
    assert {r["seq"] for r in chosen} == set(range(90))
    assert len(chosen) == 90 and len(names) == 15
    idx = {(r["case"], r["scenario"], r["arm"]): r for r in chosen}
    assert len(idx) == 90
    for row in chosen:
        assert (
            row["capacity"] == cap[row["scenario"]]
            and row["offered"]
            == cap[
                row["scenario"]
                if row["arm"] == "live"
                else ("size1" if row["arm"] == "guard" else "size4")
            ]
        )
        task = Task(row["case"], reside=False)
        assert row["rule"] == rule(row["plans"])
        assert row["obs"] == observe(row["plans"], task, row["offered"])
        if check_graphs:
            assert options(task, row["offered"]) == row["plans"]
        if not row["plans"]:
            assert row["model"] == "decline" and row["model_s"] == 0
            continue
        call = inputs[row["seq"]]
        req = call["request"]
        assert (
            hashlib.sha256(json.dumps(req, sort_keys=True).encode()).hexdigest()
            == call["hash"]
        )
        assert req["messages"][0]["content"] == PROMPT + "\n" + json.dumps(
            row["obs"], sort_keys=True
        )
        assert req["format"]["properties"]["recipe"]["enum"] == list(row["plans"])
        assert row["model_s"] == call["elapsed_s"] > 0 and req["model"] == cfg["model"]
        if call["answer"] is not None:
            assert call["done"] == "stop" and json.loads(call["raw"]) == call["answer"]
            assert (
                row["model"] == call["answer"]["recipe"]
                and row["model"] in row["plans"]
            )
        else:
            assert row["model"] == "decline"
    menus = {(x["case"], x["mode"]): x for x in fixed}
    assert len(menus) == len(fixed) == 80
    measured = read(root / "executed.jsonl")
    jobs = contracts(root)
    actual = {r["hash"]: r for r in measured}
    assert len(actual) == len(measured) and set(jobs) == set(actual)
    for key, (name, p) in jobs.items():
        assert (
            all(actual[key][k] == v for k, v in p.items())
            and actual[key]["case"] == name
        )
    for row in fixed + measured:
        if "error" in row:
            assert not row["ok"]
            continue
        check = complex(load(row["case"])[-1])
        assert check == complex(*row["ref"])
        err = abs(complex(*row["value"]) - check) / abs(check)
        assert err == row["rel"] and row["ok"] == (err <= cfg["rtol"][row["dtype"]])
        assert row["peak"] > 0 and row["seconds"] > 0
        if check_graphs and "mode" in row:
            t = Task(row["case"], False)
            k = row["mode"]
            p = t.describe(k[:-1], t.build(k[:-1], slices=int(k[-1])))
            assert all(v == row[x] for x, v in p.items())
    pairs = []
    detail = []
    # All strategies use a measurement for the chosen concrete plan. No credit for an unselected alternative.
    for name in names:
        allfixed = [menus[name, m] for m in cfg["fixed"]]
        for profile, limit in cap.items():
            live, masked, guard = [
                idx[name, profile, arm] for arm in ("live", "masked", "guard")
            ]

            def chosen_hash(r, actor):
                return r["plans"].get(r[actor], {}).get("hash")

            same_obs = live["obs"] == masked["obs"]
            assert same_obs == (profile == "size4")
            line = {
                "case": name,
                "A": profile,
                "available_MiB": limit / MiB,
                "same_obs": int(same_obs),
            }
            for actor in ["model", "rule"]:
                line[actor + "_change"] = int(
                    chosen_hash(live, actor) != chosen_hash(masked, actor)
                )
            line["model_token_change"] = int(live["model"] != masked["model"])

            def record(
                label, r, paid, limit=limit, name=name, profile=profile, line=line
            ):
                ok = bool(r and r["ok"])
                fit = bool(ok and r["peak"] <= limit)
                seconds = r.get("seconds", 0) if r else 0
                row = {
                    "case": name,
                    "A": profile,
                    "method": label,
                    "contract_mib": limit / MiB,
                    "hash": r["hash"] if r else "",
                    "slices": r.get("slices", 0) if r else 0,
                    "peak_mib": r.get("peak", 0) / MiB if r else 0,
                    "correct": int(ok),
                    "fit": int(fit),
                    "plan_s": paid,
                    "service_s": seconds,
                    "total_s": paid + seconds,
                }
                for d in cfg["deadlines"]:
                    row["by_" + str(d)] = int(fit and paid + seconds <= d)
                detail.append(row)
                line[label] = int(fit)

            def best(records, limit=limit):
                eligible = [r for r in records if r["ok"] and r["peak"] <= limit]
                return min(eligible, key=lambda a: a["seconds"], default=None)

            for label, menu in [
                ("public", allfixed[:2]),
                ("plus4", allfixed[:4]),
                ("plus8", allfixed),
            ]:
                record(label, best(menu), 0)
            for r in allfixed:
                record(r["mode"], r, 0)
            for actor in ("model", "rule"):
                charges = [
                    s["plan_s"] + (s["model_s"] if actor == "model" else 0)
                    for s in (live, masked, guard)
                ]
                for obs, charge in zip((live, masked, guard), charges, strict=True):
                    key = chosen_hash(obs, actor)
                    selected = actual.get(key)
                    label = actor + "_" + obs["arm"]
                    record(label, selected, charge)
                    record(label + "_equal", selected, max(charges))
                    line[label + "_slices"] = selected["slices"] if selected else 0
                    line[label + "_new"] = int(
                        bool(selected) and key not in {r.get("hash") for r in allfixed}
                    )
                    line[label + "_choice"] = obs[actor]
            # Fixed preference with no model call still uses the private resource-conditioned generator.
            for actor in ["model", "rule"]:
                for length in (2, 5):
                    fallback = best(allfixed[:length])
                    if fallback:
                        record(actor + "_hybrid" + str(length), fallback, 0)
                    else:
                        record(
                            actor + "_hybrid" + str(length),
                            actual.get(chosen_hash(live, actor)),
                            live["plan_s"]
                            + (live["model_s"] if actor == "model" else 0),
                        )
            for base in ["work_normal", "size_normal"]:
                item = live["plans"].get(base, next(iter(live["plans"].values()), {}))
                record(base, actual.get(item.get("hash")), live["plan_s"])
            candidates = [actual[p["hash"]] for p in live["plans"].values()]
            record("dynamic_oracle", best(candidates), live["plan_s"])
            pairs.append(line)
    put(root / "pairs.csv", pairs)
    put(root / "delivery.csv", detail)
    summaries = []
    for label in dict.fromkeys(r["method"] for r in detail):
        group = [r for r in detail if r["method"] == label]
        assert len(group) == 30
        summaries.append(
            dict(
                method=label,
                n=len(group),
                peak_ok=sum(r["fit"] for r in group),
                tight=sum(r["fit"] for r in group if r["A"] == "size1"),
                loose=sum(r["fit"] for r in group if r["A"] == "size4"),
                **{
                    str(d) + "s": sum(r["by_" + str(d)] for r in group)
                    for d in cfg["deadlines"]
                },
                paid_median_s=median(r["plan_s"] for r in group),
            )
        )
    put(root / "summary.csv", summaries)
    stats = {
        "HTTP": len(calls),
        "parsed": sum(c["answer"] is not None for c in calls),
        "distinct_requests": len({c["hash"] for c in calls}),
        "responses": Counter(r["model"] for r in chosen),
        "choices": Counter(r["model"] for r in chosen if len(r["plans"]) > 1),
        "no_candidates": sum(not r["plans"] for r in chosen),
        "agreement": sum(
            r["model"] == r["rule"] for r in chosen if len(r["plans"]) > 1
        ),
        "inference_s": median(r["elapsed_s"] for r in calls),
        "http_total_s": sum(r["elapsed_s"] for r in calls),
        "physical": {
            "fixed": len(fixed),
            "fixed_ok": sum(r["ok"] for r in fixed),
            "generated": len(measured),
            "generated_ok": sum(r["ok"] for r in measured),
        },
    }
    for field in ["model", "rule"]:
        stats[field] = {
            "changed": sum(x[field + "_change"] for x in pairs),
            "changed_negative": sum(
                x[field + "_change"] for x in pairs if x["same_obs"]
            ),
            "wins": sum(x[field + "_live"] > x[field + "_masked"] for x in pairs),
            "losses": sum(x[field + "_live"] < x[field + "_masked"] for x in pairs),
            "new": sum(x[field + "_live_new"] for x in pairs),
            "extra_vs_public": sum(x[field + "_live"] > x["public"] for x in pairs),
            "extra_vs_plus8": sum(x[field + "_live"] > x["plus8"] for x in pairs),
        }
    stats["groups"] = {}
    for label, group in [("main", chosen[:60]), ("guard", chosen[60:])]:
        stats["groups"][label] = {
            "queries": sum(bool(x["plans"]) for x in group),
            "presentation_only": sum(len(x["plans"]) == 1 for x in group),
            "nontrivial": Counter(x["model"] for x in group if len(x["plans"]) > 1),
            "agree": sum(x["model"] == x["rule"] for x in group if len(x["plans"]) > 1),
            "seconds": median(x["model_s"] for x in group if x["model_s"] > 0),
        }
    stats["model_token_change"] = sum(x["model_token_change"] for x in pairs)
    stats["same_plan_delta"] = sum(
        x["model_live"] != x["model_masked"] for x in pairs if not x["model_change"]
    )
    stats["unchanged_menu_rule_agreement"] = sum(
        x["rule_live_choice"] == x["model_live_choice"] for x in pairs
    )
    (root / "checks.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(stats, flush=True)


if __name__ == "__main__":
    audit(Path(sys.argv[1]), "--deep" in sys.argv)
