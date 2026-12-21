"""Run live, paired decision experiments. No saved response is consulted."""

import hashlib
import json
import random
import sys
import time
from pathlib import Path

from agents import backend, choice
from measure import inputs, np, public, sla

from tools_v2 import B_PROMPT, HPC_PROMPT, inspect_sparse, schedules

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
now = time.perf_counter
NATIVE = {"method": "lu", "permutation": "native", "scaling": "none"}


def write(path, record):
    with path.open("a") as stream:
        stream.write(json.dumps(record, allow_nan=False) + "\n")


def a_session(state, cfg, call, case, prec, idx):
    a, b, meta = state[case]
    began = now()
    if prec == "ilu":
        apply = sla.spilu(a.tocsc()).solve
    else:
        diag = a.diagonal()
        diag[diag == 0] = 1.0

        def apply(v):
            return v / diag

    M = sla.LinearOperator(a.shape, matvec=apply, dtype=a.dtype)

    def attempt(limit, x0):
        history = []
        x, info = sla.bicgstab(
            a,
            b,
            x0=x0,
            M=M,
            rtol=public.TOL,
            atol=0.0,
            maxiter=limit,
            callback=lambda y: history.append(public.residual(a, b, y)),
        )
        res = public.residual(a, b, x)
        return x, {
            "trace": history,
            "info": int(info),
            "residual": res,
            "ok": bool(info == 0 and res is not None and res <= public.TOL),
        }

    x, test = attempt(cfg["pilot_steps"], None)
    pilot = now() - began
    evidence = {
        "n": meta["n"],
        "nnz": meta["nnz"],
        "preconditioner": prec,
        "limit": cfg["pilot_steps"],
        "relative_residual": test["residual"],
        "history": test["trace"],
        "solver_status": test["info"],
        "pilot_s": round(pilot, 6),
    }
    ans, seq_a, model_s = call(
        "A",
        evidence,
        {"action": ["publish", "extend", "fallback"]},
        "Act for application A after an actual preconditioned BiCGSTAB trial. Return publish only for solver_status=0 AND residual <= 1e-7. Otherwise decide whether to extend the iterative solve for at most 24 more steps if convergence looks promising, or request a direct CPU LU fallback for stagnation, instability or likely insufficient progress.",
        idx,
    )
    action = ans.get("action", "error")
    valid = action != "error" and ((action == "publish") == test["ok"])
    extension = None
    if action == "extend" and not test["ok"] and np.isfinite(x).all():
        x, extension = attempt(cfg["extension_steps"], x)
    verified = (extension or test)["ok"]
    # A false success cannot release an unverified call. Malformed answers fall back.
    released = valid and verified
    return {
        "id": idx,
        "case": case,
        "prec": prec,
        "pilot_s": pilot,
        "test": test,
        "extension": extension,
        "model_s": model_s,
        "seq": seq_a,
        "action": action,
        "valid": valid,
        "released": released,
        "elapsed_s": now() - began,
        "x_sha": hashlib.sha256(x.tobytes()).hexdigest() if released else None,
    }


def run(out, cfg):
    rng = random.Random(cfg["seed"])
    out.mkdir()
    (out / "config.json").write_text(json.dumps(cfg, indent=2))
    public.sources(out)
    prior = json.loads(
        (ROOT / "experiments/evidence/cross/probes/prior.json").read_text()
    )
    (out / "prior.json").write_text(json.dumps(prior, indent=2))
    assert set(prior) == set(cfg["cases"])
    state = {c: inputs(c) for c in cfg["cases"]}
    assisted = cfg.get("tools", False)
    pilot_mode = cfg.get("pilot_mode", False)
    start = now()
    seq = 0
    with backend(out, cfg) as port:

        def call(role, context, fields, prompt, ref):
            nonlocal seq
            seq += 1
            sent = now() - start
            ans, record = choice(port, cfg, role, context, fields, prompt)
            write(
                out / "calls.jsonl",
                {
                    "seq": seq,
                    "context": context,
                    "ref": ref,
                    "sent": sent,
                    "received": now() - start,
                    "answer": ans,
                    **record,
                },
            )
            return ans or {}, seq, record["elapsed_s"]

        sessions = [(a, p) for a in cfg["cases"] for p in cfg["preconditioners"]]
        rng.shuffle(sessions)
        for i, (a, prec) in enumerate(sessions):
            rec = a_session(state, cfg, call, a, prec, i)
            write(out / "a.jsonl", rec)
            print("A", i, a, prec, rec["action"], rec["released"], flush=True)
            partners = [b for b in cfg["cases"] if a != b]
            rng.shuffle(partners)
            for b in partners:
                pair = f"{i}/{b}"
                arms = ["live", "masked"]
                rng.shuffle(arms)
                for arm in arms:
                    occupancy = (
                        0 if arm == "live" and rec["released"] else prior[a]["cpu"]
                    )
                    features = {
                        "cpu_work_before_B_s": round(occupancy, 7),
                        "B_CPU_s": round(prior[b]["cpu"], 7),
                        "B_GPU_estimate_s": round(prior[b]["gpu"], 7),
                        "gpu_busy_s": 0,
                    }
                    # Role receives only the resource summary; no truth labels or policy names.
                    if assisted:
                        features.update(schedules(occupancy, prior[b]))
                    dec, k, dur = call(
                        "HPC",
                        features,
                        {"decision": ["keep", "ask"]},
                        HPC_PROMPT
                        if assisted
                        else "Minimize the time until both sessions finish. B can queue on CPU after the remaining CPU work or use a free GPU in parallel. Compare cpu_work_before_B_s + B_CPU_s with max(cpu_work_before_B_s, B_GPU_estimate_s). Ask for a new GPU plan only if the latter is strictly lower. Otherwise keep the published CPU plan. No action can preempt existing work.",
                        pair + "/" + arm,
                    )
                    request = dec.get("decision", "error")
                    item = {
                        "session": i,
                        "a": a,
                        "b": b,
                        "arm": arm,
                        "pair": pair,
                        "hpc_seq": k,
                        "decision": request,
                        "model_s": dur,
                        "forecast": occupancy,
                        "decision_s": dur,
                        "requested": request == "ask",
                        "offered": False,
                    }
                    if request == "ask":
                        mat, rhs, meta = state[b]
                        began = now()
                        row = meta["row_norm_range"]
                        extra = inspect_sparse(mat) if assisted else {}
                        if pilot_mode:
                            from pilot import PLANS, PROMPT, sample

                            attributes, probes = sample(mat, rhs, cfg, seq)
                            item["gpu_pilots"] = probes
                            ans, s, elapsed = call(
                                "B",
                                attributes,
                                {"recipe": [*PLANS, "decline"]},
                                PROMPT,
                                pair + "/" + arm,
                            )
                            chosen = ans.get("recipe", "error")
                            item["recipe"] = chosen
                            reply = (
                                PLANS[chosen]
                                if chosen in PLANS and attributes[chosen]["all_passed"]
                                else {}
                            )
                        else:
                            reply, s, elapsed = call(
                                "B",
                                {
                                    **meta,
                                    **extra,
                                    "cpu_delay_s": features["cpu_work_before_B_s"],
                                    "gpu_s": features["B_GPU_estimate_s"],
                                    "row_ratio": row[1] / max(row[0], 1e-30),
                                },
                                {
                                    "method": ["qr", "decline"],
                                    "permutation": ["native", "rcm"],
                                    "scaling": ["none", "row_max"],
                                },
                                B_PROMPT
                                if assisted
                                else "Application B: generate a GPU FP64 sparse QR plan for your square system with a registered cuSOLVER tool. Choose whether to apply symmetric reverse Cuthill-McKee ordering and row equilibration from the supplied statistics. Very uneven row norms may benefit from scaling. Decline if infeasible. Original residual <= 1e-7 is mandatory.",
                                pair + "/" + arm,
                            )
                        item.update(b_seq=s, plan=reply, model_s=dur + elapsed)
                        if reply.get("method") == "qr":
                            from measure import compile_plan

                            try:
                                compile_plan(mat, rhs, reply, "gpu")
                                item["offered"] = True
                            except (ArithmeticError, ValueError, RuntimeError) as exc:
                                item["invalid"] = str(exc)
                        item["decision_s"] += now() - began
                    write(out / "actions.jsonl", item)
            print("session done", i, "HTTP calls", seq, flush=True)
    print("inference finished", seq, flush=True)


if __name__ == "__main__":
    cfg = json.loads((HERE / "design.json").read_text())
    cfg["tools"] = "--tools" in sys.argv
    cfg["pilot_mode"] = "--pilot" in sys.argv
    run(Path(sys.argv[1]), cfg)
