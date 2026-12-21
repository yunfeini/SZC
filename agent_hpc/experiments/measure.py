"""Paired physical trials. A separate execution record is hidden from the policy."""

import csv
import hashlib
import json
import os
import random
import sys
from pathlib import Path
from time import perf_counter

from agents import ROOT, backend, cluster, tenant

sys.path.insert(0, str(ROOT / "datasets"))
import numpy as np
import public
import scipy
import scipy.sparse.linalg as sla
from scipy.sparse.csgraph import reverse_cuthill_mckee


def inputs(case):
    matrix, rhs = public.load(case)
    scale = np.asarray(abs(matrix).max(axis=1).toarray()).ravel()
    evidence = {
        "n": matrix.shape[0],
        "nnz": matrix.nnz,
        "zero_diagonal": int(np.sum(matrix.diagonal() == 0)),
        "row_norm_range": [float(scale.min()), float(scale.max())],
    }
    return matrix, rhs, evidence


def compile_plan(a, b, plan, lane):
    if (
        set(plan) != {"method", "permutation", "scaling"}
        or plan["method"] not in (["lu", "ilu"] if lane == "cpu" else ["qr"])
        or plan["scaling"] not in ("none", "row_max")
        or plan["permutation"] not in ("native", "rcm")
    ):
        raise ValueError("unauthorized solver plan")
    p = reverse_cuthill_mckee(a) if plan["permutation"] == "rcm" else np.arange(len(b))
    m = a[p, :][:, p].tocsr()
    v = b[p]
    if plan["scaling"] == "row_max":
        d = np.asarray(abs(m).max(axis=1).toarray()).ravel()
        if np.any(d == 0):
            raise ValueError("zero row")
        m = m.multiply((1 / d)[:, None]).tocsr()
        v = v / d
    m.sort_indices()
    if not np.isfinite(m.data).all() or not np.isfinite(v).all():
        raise ValueError("invalid transformed system")
    return m, v, p


def execute(a, b, plan, lane, cfg):
    t = perf_counter()
    err = info = None
    failure = ""
    try:
        m, v, p = compile_plan(a, b, plan, lane)
        if plan["method"] == "ilu":
            ilu = sla.spilu(m.tocsc())
            pre = sla.LinearOperator(m.shape, matvec=ilu.solve, dtype=m.dtype)
            y, info = sla.bicgstab(
                m, v, M=pre, maxiter=cfg["max_iterations"], rtol=public.TOL, atol=0.0
            )
        else:
            y, info = public.run("gpu_qr" if lane == "gpu" else "cpu_lu", m, v)
        x = np.empty_like(b)
        x[p] = y
        err = public.residual(a, b, x)
    except (ArithmeticError, ValueError, RuntimeError, MemoryError) as exc:
        failure = str(exc)[:200]
    return {
        "seconds": perf_counter() - t,
        "pass": not failure
        and info in (0, None)
        and err is not None
        and err <= public.TOL,
        "residual": err,
        "info": info,
        "failure": failure,
    }


def trial(case, lane, mode, cfg, port):
    a, b, evidence = inputs(case)
    t = perf_counter()
    call = None
    if mode == "model":
        plan, call = tenant(port, cfg, lane, evidence)
    else:
        plan = {
            "method": "lu" if lane == "cpu" else "qr",
            "scaling": "none",
            "permutation": "native",
        }
        if mode == "rule":
            plan["permutation"] = "rcm"
            lo, hi = evidence["row_norm_range"]
            if hi > 1e4 * lo and lo > 0:
                plan["scaling"] = "row_max"
    status = "declined"
    if plan and plan["method"] != "decline":
        try:
            compile_plan(a, b, plan, lane)
            status = "offered"
        except (ArithmeticError, ValueError, RuntimeError):
            status = "invalid"
    elapsed = perf_counter() - t
    key = hashlib.sha256(
        json.dumps([case, plan, cfg["validator"]], sort_keys=True).encode()
    ).hexdigest()
    return {
        "case": case,
        "lane": lane,
        "mode": mode,
        "plan": plan,
        "plan_id": key,
        "request_s": elapsed,
        "call": call,
        "status": status,
    }


def main(out, cfg):
    out.mkdir()
    public.sources(out)
    import cupy as cp

    props = cp.cuda.runtime.getDeviceProperties(0)
    assert cfg["validator"] == "relative_residual_1e-7" and public.TOL == 1e-7
    (out / "device.json").write_text(
        json.dumps(
            {
                "gpu": props["name"].decode(),
                "device": os.environ["CUDA_VISIBLE_DEVICES"],
                "cupy": cp.__version__,
                "numpy": np.__version__,
                "scipy": scipy.__version__,
                "cuda": cp.cuda.runtime.runtimeGetVersion(),
                "python": sys.version,
                "tol": public.TOL,
            },
            indent=2,
        )
    )
    rng = random.Random(cfg["seed"])
    with (
        backend(out, cfg) as port,
        (out / "requests.jsonl").open("w") as requests,
        (out / "observations.jsonl").open("w") as observations,
    ):
        for rep in range(cfg["repetitions"]):
            if port is not None:
                for state in ("unknown", "cpu", "gpu"):
                    answer, call = cluster(port, cfg, state)
                    print(
                        json.dumps(
                            {
                                "rep": rep,
                                "occupied": state,
                                "answer": answer,
                                "call": call,
                            }
                        ),
                        file=requests,
                        flush=True,
                    )
            batch = [
                (case, lane, mode)
                for case in cfg["cases"]
                for lane in ("cpu", "gpu")
                for mode in ["published", *cfg["roles"]]
            ]
            rng.shuffle(batch)
            for case, lane, mode in batch:
                rec = trial(case, lane, mode, cfg, port)
                rec["rep"] = rep
                print(json.dumps(rec), file=observations, flush=True)
    # Execution is a distinct holdout phase. No outcomes are passed to either planner.
    a, b, _ = inputs("HB/sherman1")
    warm = []
    for lane, method in [("cpu", "lu"), ("gpu", "qr")]:
        warm.append(
            execute(
                a,
                b,
                {"method": method, "scaling": "none", "permutation": "native"},
                lane,
                cfg,
            )
        )
    (out / "warmup.json").write_text(json.dumps(warm, indent=2))
    assert all(x["pass"] for x in warm)
    with (out / "executions.jsonl").open("w") as f:
        for line in (out / "observations.jsonl").read_text().splitlines():
            rec = json.loads(line)
            if rec["status"] != "offered":
                continue
            a, b, _ = inputs(rec["case"])
            record = {k: rec[k] for k in ("plan_id", "case", "lane", "mode", "rep")}
            record.update(execute(a, b, rec["plan"], rec["lane"], cfg))
            print(json.dumps(record), file=f, flush=True)
    # Only past profiles are available before this run, never timings from this run.
    with (ROOT / "datasets/results/by_case.csv").open() as src:
        prior = {c: {} for c in cfg["cases"]}
        for r in csv.DictReader(src):
            if (
                r["case"] in prior
                and r["plan"] in ("cpu_lu", "gpu_qr")
                and int(r["passed"]) == 3
            ):
                prior[r["case"]][r["plan"][:3]] = float(r["median_s"])
    assert all(set(x) == {"cpu", "gpu"} for x in prior.values())
    (out / "prior.json").write_text(json.dumps(prior, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text()))
