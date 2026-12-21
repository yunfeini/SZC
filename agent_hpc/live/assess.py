"""Independent link checks, signed feedback gate, and queue-wide effects."""

import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median

from correction import best
from event_queue import BASE, csvrows, read, run
from pilot import PLANS
from results import process, save


def put(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def verify_calls(folder):
    rows = read(folder / "calls.jsonl")
    for r in rows:
        key = hashlib.sha256(
            json.dumps(r["request"], sort_keys=True).encode()
        ).hexdigest()
        assert key == r["hash"] and r["elapsed_s"] > 0
        if r["answer"] is not None:
            assert r["done"] == "stop" and json.loads(r["raw"]) == r["answer"]
            assert r["input_tokens"] > 0 and r["output_tokens"] > 0
    total = sum(
        "POST" in line and '"/api/chat"' in line
        for line in (folder / "ollama.log").read_text().splitlines()
    )
    assert total == len(rows) + 1, (folder, total, len(rows))
    return rows


def scientific(root):
    for src in ["trial", "assisted", "refined"]:
        process(root, src, root / "simgrid")
        verify_calls(root / src)
    ref = root / "refined"
    cfg = json.loads((ref / "config.json").read_text())
    priors = json.loads((ref / "prior.json").read_text())
    calls = verify_calls(ref)
    fixes = verify_calls(root / "feedback_numeric")
    corrected = {c["original_seq"]: c for c in fixes}
    errors = {
        x["seq"]
        for x in calls
        if x["role"] != "A"
        and (x["answer"] or {}).get("recipe" if x["role"] == "B" else "decision")
        != best(x)
    }
    assert errors == set(corrected) and len(fixes) == len(errors)
    for i, x in corrected.items():
        field = "recipe" if x["role"] == "B" else "decision"
        assert x["valid"] == ((x["answer"] or {}).get(field) == best(calls[i - 1]))
    retry = {x["seq"]: x for x in read(root / "feedback_numeric/actual.jsonl")}
    assert set(retry) == {
        i for i, c in corrected.items() if c["role"] == "B" and c["valid"]
    }
    for i, x in retry.items():
        assert x["plan"] == PLANS[best(calls[i - 1])] and x["pass"] == (
            x["residual"] is not None and x["residual"] <= 1e-7
        )
    trials = read(ref / "actions.jsonl")
    sessions = read(ref / "a.jsonl")
    actual = read(ref / "actual.jsonl")
    default = {
        (x["case"], x["seq"], x["lane"]): x for x in actual if x["src"] == "default"
    }
    full = {x["seq"]: x for x in actual if x["src"] == "refined"}
    # Audit that the two measured pilots really yielded the fields in the model prompt.
    for x in trials:
        if "gpu_pilots" not in x:
            continue
        ctx = calls[x["b_seq"] - 1]["context"]
        for recipe in PLANS:
            block = [k for k in x["gpu_pilots"] if k["recipe"] == recipe]
            assert len(block) == 2 and ctx[recipe]["all_passed"] == all(
                k["pass"] for k in block
            )
            assert ctx[recipe]["median_us"] == round(
                median(k["seconds"] for k in block) * 1e6
            )
            if ctx[recipe]["all_passed"]:
                assert ctx[recipe]["error_units"] == round(
                    median(k["residual"] for k in block) * 1e17
                )
    rows = []
    quality = Counter()
    for x in trials:
        a = sessions[x["session"]]
        h = x["hpc_seq"]
        b = x.get("b_seq")
        # Count all sunk first-round costs even for an invalid HPC request.
        served = x["offered"]
        wait = a["elapsed_s"] + x["decision_s"]
        infer = a["model_s"] + x["model_s"]
        core = full.get(b)
        for key in (h, b):
            if key in corrected:
                fix = corrected[key]
                wait += fix["elapsed_s"]
                infer += fix["elapsed_s"]
                if not fix["valid"]:
                    served = False
                elif key == b:
                    core = retry[b]
                else:
                    served = served and best(calls[h - 1]) == "ask"
        if served:
            assert core["case"] == x["b"] and core["plan"] == PLANS[best(calls[b - 1])]
            quality[(x["arm"] + "_" + best(calls[b - 1]))] += 1
        rep = cfg["preconditioners"].index(a["prec"])
        pa = default[x["a"], rep, "cpu"]
        pb = default[x["b"], rep, "cpu"]
        for t in cfg["opening_s"]:
            done = a["released"] and a["elapsed_s"] + cfg["confirmation_s"] <= t
            ta = 0 if done else pa["seconds"]
            est = 0 if done else priors[x["a"]]["cpu"]
            p = priors[x["b"]]
            use = (
                served
                and wait + cfg["confirmation_s"] <= t
                and max(est, p["gpu"]) < est + p["cpu"]
            )
            tb = core["seconds"] if use else ta + pb["seconds"]
            for d in cfg["service_s"]:
                score = int((done or pa["pass"]) and ta <= d) + int(
                    (core if use else pb)["pass"] and tb <= d
                )
                rows.append(
                    {
                        "session": a["id"],
                        "b": x["b"],
                        "arm": x["arm"],
                        "opening": t,
                        "window": d,
                        "authorized": int(served),
                        "rejected": int(h in corrected and not corrected[h]["valid"]),
                        "gpu_used": int(use),
                        "full_model_s": infer,
                        "ready": wait,
                        "makespan": max(ta, tb),
                        "delivered": score,
                    }
                )
    save(root / "verified.csv", rows)
    assert len(rows) == 3600
    metrics = {
        "raw_hpc_invalid": sum(k["role"] == "HPC" for k in fixes),
        "raw_B_invalid": sum(k["role"] == "B" for k in fixes),
        "retry_http": len(fixes),
        "retry_valid": sum(k["valid"] for k in fixes),
        "retry_pass": sum(t["pass"] for t in retry.values()),
        "verified_recipes": quality,
        "num_physical_pilots": sum(len(x.get("gpu_pilots", [])) for x in trials),
    }
    for arm in ("live", "masked"):
        subset = [r for r in rows if r["arm"] == arm]
        metrics[arm] = {
            "verified_delivery_sum": sum(v["delivered"] for v in subset),
            "gpu_used": sum(v["gpu_used"] for v in subset),
            "windows": len(subset),
            "charged_model_s_all_pairs": sum(v["full_model_s"] for v in subset) / 30,
        }
    aligned = defaultdict(dict)
    for r in rows:
        aligned[r["session"], r["b"], r["opening"], r["window"]][r["arm"]] = r[
            "delivered"
        ]
    metrics["paired_delta_histogram"] = Counter(
        x["live"] - x["masked"] for x in aligned.values()
    )
    metrics["split_by_pilot"] = {
        r["case"]: {
            x["prec"]: x["released"] for x in sessions if x["case"] == r["case"]
        }
        for r in sessions
    }
    metrics["warm_history_hits"] = sum(
        x["released"] == y["released"]
        and x["case"] == y["case"]
        and x["prec"] == y["prec"]
        for x, y in zip(read(root / "assisted/a.jsonl"), sessions, strict=True)
    )
    put(root / "verified_summary.json", metrics)
    print("numerical gate", metrics)


def analyze(root):
    # The same upstream job and duration must complete exactly once in every arm.
    source = csvrows(BASE / "jobs.csv")
    fifo = {int(j["job_id"]): j for j in source}
    base = {}
    summary = []
    effects = []
    modes = {
        "fifo": BASE / "jobs.csv",
        "sjgg": BASE.parent / "sjgg/jobs.csv",
        **{k: root / "pai" / k / "jobs.csv" for k in ("00", "01", "10", "11")},
        "paid": root / "online/paid.csv",
        "instant": root / "online/instant.csv",
        "conditional": root / "feedback/conditional.csv",
    }
    cases = ("rr", "mr", "rm", "strict")
    modes.update({k: root / "contrast" / (k + ".csv") for k in cases})
    partial = ("conditional", "rr", "mr", "rm")
    for m, path in modes.items():
        entries = csvrows(path)
        waits = defaultdict(list)
        assert len(entries) == len(fifo) == len({x["job_id"] for x in entries}) == 20000
        starts = {}
        for x in entries:
            i = int(x["job_id"])
            assert all(
                fifo[i][k] == x[k]
                for k in ("user", "duration", "num_cpu", "num_gpu", "submit_time")
            )
            w = int(x["jct"]) - int(x["duration"])
            assert w >= 0
            waits[x["user"]].append(w)
            starts[i] = int(x["submit_time"]) + w
        assert len(waits) == 245
        base[m] = waits
        reference = "00" if m in ("10", "11", "01") else "fifo"
        changes = []
        for u, v in sorted(waits.items()):
            diff = mean(v) - mean(base[reference][u])
            effects.append(
                {
                    "mode": m,
                    "user": u,
                    "n": len(v),
                    "wait": mean(v),
                    "ref": reference,
                    "change": diff,
                }
            )
            changes.append(diff)
        delays = sorted(d for block in waits.values() for d in block)
        summary.append(
            {
                "mode": m,
                "n": len(entries),
                "users": len(waits),
                "mean_jct": mean(int(x["jct"]) for x in entries),
                "mean_wait": mean(delays),
                "p95_wait": delays[18999],
                "reference": reference,
                "better": sum(d < 0 for d in changes),
                "worse": sum(d > 0 for d in changes),
                "worst_wait_increase": max(changes),
            }
        )
        if m in ("paid", "instant", "conditional", *cases):
            records = read(path.with_suffix(".jsonl"))
            for r in records:
                assert (
                    len(set(r["selected"])) == len(r["selected"]) and r["a"] != r["b"]
                )
                assert all(
                    fifo[i]["user"] in (r["a"], r["b"])
                    and int(fifo[i]["submit_time"]) <= r["start"]
                    for i in r["selected"]
                )
                assert r["received"] == r["start"] + (
                    0 if m == "instant" else math.ceil(r["elapsed"])
                )
                if m in partial:
                    assert set(r["applied"]) <= set(r["selected"])
                    assert all(
                        starts[i] == r["at"] >= r["received"] for i in r["applied"]
                    )
                elif r["valid"]:
                    assert all(starts[i] == r["received"] for i in r["selected"])
            # Independent event replay checks the same actual launch times.
            inbox = {r["start"]: {**r, "applied": []} for r in records}
            verified, _ = run(
                lambda t, q, c, inbox=inbox: inbox.get(t), m == "instant", m in partial
            )
            assert verified == starts
    save(root / "cluster.csv", summary)
    save(root / "users.csv", effects)
    stats = {}
    for m in ["paid", "instant", "conditional", *cases]:
        path = modes[m]
        calls = [r for r in verify_calls(path.parent) if r["mode"] == m]
        rows = read(path.with_suffix(".jsonl"))
        assert all(c["elapsed_s"] > 0 for c in calls)
        rules = read(path.parent / (m + ".rules.jsonl")) if m in cases else []
        actions = calls + rules
        if m in cases or m == "conditional":
            for r in actions:
                role = r["role"]
                obs = r["observation"]
                if role == "HPC":
                    gaps = [
                        a - b
                        for a, b in zip(
                            obs["after_A_gpu_cpu"],
                            obs["published_B_gpu_cpu"],
                            strict=True,
                        )
                    ]
                    assert list(obs["remaining_if_reuse"].values()) == gaps
                    expected = "replan" if min(gaps) < 0 else "reuse"
                else:
                    excess = [
                        (a - b) / max(1, b)
                        for a, b in zip(
                            obs["total_gpu_cpu"], obs["free_gpu_cpu"], strict=True
                        )
                    ]
                    assert list(obs["excess_percent"].values()) == [
                        round(x * 100, 3) for x in excess
                    ]
                    expected = (
                        "fifo"
                        if max(excess) <= 0
                        else "save_gpu"
                        if excess[0] >= excess[1]
                        else "save_cpu"
                    )
                assert expected == r["expected"]
                if "answer" in r:
                    assert r["valid"] == (
                        (r["answer"] or {}).get("tool" if role == "HPC" else "method")
                        == expected
                    )
                assert ("answer" in r) == (
                    m in ("conditional", "strict")
                    or m[0 if role == "HPC" else 1] == "m"
                )

            assert all(r["decision"] == r["expected"] for r in rows)
            for x in rows:
                for role, key in [
                    ("A", "tool_a"),
                    ("B", "tool_b"),
                    ("HPC", "decision"),
                ]:
                    assert any(
                        r["role"] == role
                        and r["t"] == x["start"]
                        and r.get("valid", True)
                        and x[key] == r["expected"]
                        for r in actions
                    )
        stats[m] = {
            "calls": len(calls),
            "rules": len(rules),
            "total_epochs_called": len({c["t"] for c in actions}),
            "tools": {
                k: dict(Counter(r[k] for r in rows))
                for k in ["tool_a", "tool_b", "decision"]
            },
            "returned": len(rows),
            "route_correct": sum(r["decision"] == r["expected"] for r in rows),
            "intact": sum(r["valid"] for r in rows),
            "median_s": median(r["elapsed"] for r in rows) if rows else None,
            "applied": sum(
                bool(r.get("applied")) if m in partial else r["valid"] for r in rows
            ),
            "actual_ids": sum(
                len(r.get("applied", []))
                if m in partial
                else len(r["selected"]) * r["valid"]
                for r in rows
            ),
            "fail_check": sum(not r.get("valid", True) for r in calls),
        }
    put(root / "online_summary.json", stats)
    ledger = []
    for name in (
        "trial",
        "assisted",
        "refined",
        "feedback_numeric",
        "online",
        "feedback",
        "contrast",
    ):
        calls = verify_calls(root / name)
        resident = json.loads((root / name / "resident.json").read_text())["models"][0]
        for group in sorted({(r.get("mode", name), r["role"]) for r in calls}):
            block = [r for r in calls if (r.get("mode", name), r["role"]) == group]
            answers = Counter(json.dumps(r["answer"], sort_keys=True) for r in block)
            ledger.append(
                {
                    "folder": name,
                    "mode": group[0],
                    "role": group[1],
                    "calls": len(block),
                    "parsed": sum(r["answer"] is not None for r in block),
                    "distinct_inputs": len({r["hash"] for r in block}),
                    "distinct_answers": len(answers),
                    "median_s": median(r["elapsed_s"] for r in block),
                    "total_s": sum(r["elapsed_s"] for r in block),
                    "digest": resident["digest"],
                    "responses": dict(answers),
                }
            )
    save(root / "requests.csv", ledger)
    snapshots = read(root / "hpc/hpc2n.jsonl")
    old = read(BASE.parent / "hpc/hpc2n.jsonl")
    assert len(old) == len(snapshots) == 41
    for x, y in zip(old, snapshots, strict=True):
        for record in (x, y):
            for v in record["strategies"].values():
                v.pop("elapsed_s", None)
        assert x == y
    print("Full queues, online decisions and 41 monthly placements verified.", stats)


if __name__ == "__main__":
    base = Path(sys.argv[1]).resolve()
    if "--queue-only" not in sys.argv:
        scientific(base)
    if "--science-only" not in sys.argv:
        analyze(base)
