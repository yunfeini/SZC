"""Real CPU workloads, solver budget and independent residual verifier."""
import os
for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS"):
    os.environ[key] = "1"

from time import perf_counter as now, process_time
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as la

TOL = 1e-7
PLANS = [s + p for s in ("cg", "bicgstab", "gmres") for p in ("", "_jacobi")]
# All workloads and budgets are generated, not sampled from a production queue.
FAMILIES = {  # diagonal shift, upwind drift, diagonal scaling, full-run matvec cap
    "screened": (0.24, 0., 1., 86),
    "scaled": (0.14, 0., 25., 80),
    "transport": (0.25, 1.0, 6., 106),
    "poisson": (0., 0., 1., 42),
}
CASES = [(n, f) for n in (192, 352, 480) for f in FAMILIES]


def make(case):
    n, family = case
    shift, drift, scale, limit = FAMILIES[family]
    rng = np.random.default_rng(9000 + n + list(FAMILIES).index(family))
    def axis(v):
        return sp.diags([-1.-v, 2.+v, -1.], [-1,0,1], shape=(n,n))
    a = sp.kronsum(axis(drift), axis(0.), format="csr")
    a.setdiag(a.diagonal() + shift)
    if scale != 1:
        d = sp.diags(np.exp(rng.uniform(0, np.log(scale), n*n)))
        a = (d @ a @ d).tocsr()
    a.sort_indices()
    return a, rng.normal(size=n*n), dict(grid=n, family=family, spd=not drift,
        drift=drift, shift=shift, diagonal_ratio=round(float(np.ptp(a.diagonal()) /
        a.diagonal().min() + 1), 1), max_matvec=limit, relative_residual=TOL)


def residual(a, b, x):
    v = float(np.linalg.norm(a @ x - b) / np.linalg.norm(b))
    return v if np.isfinite(v) else None


class BudgetExceeded(Exception):
    pass


def run(data, choice, pilot=False, recipe=None):
    a, b, spec = data
    wall, cpu = now(), process_time()
    assert choice in PLANS
    method = choice.split("_")[0]
    count, status, error = 0, "incompatible", None
    def product(x):
        nonlocal count
        if count >= spec["max_matvec"]:
            raise BudgetExceeded
        count += 1
        return a @ x
    if method != "cg" or spec["spd"]:
        op = la.LinearOperator(a.shape, matvec=product, dtype=a.dtype)
        prec = None
        if choice.endswith("_jacobi"):
            inv = 1. / a.diagonal()
            prec = la.LinearOperator(a.shape, matvec=lambda x: inv*x, dtype=a.dtype)
        opts = dict(rtol=TOL, atol=0., M=prec, maxiter=5 if pilot else spec["max_matvec"])
        if recipe and recipe["sweeps"]:
            # Real weighted-Jacobi warm start, charged to the same matvec cap.
            x0 = np.zeros_like(b)
            factor = recipe["omega_pct"] / 100. / a.diagonal()
            for _ in range(recipe["sweeps"]):
                x0 += factor * (b - product(x0))
            opts["x0"] = x0
        if method == "gmres":
            opts.update(restart=5 if pilot else recipe["restart"] if recipe else 20)
            if pilot:
                opts["maxiter"] = 1
        try:
            x, info = getattr(la, method)(op, b, **opts)
            error = residual(a, b, x)
            status = ("pass" if error is not None and error <= TOL else
                      "breakdown" if info < 0 else "unfinished")
        except BudgetExceeded:
            status = "budget"
    return dict(choice=choice, status=status, rel=error, products=count,
                wall_s=now()-wall, cpu_s=process_time()-cpu)


def reference(pipe):
    # Separate process to avoid Python's GIL blocking the GPU client.
    while True:
        case = pipe.recv()
        if case is None:
            return
        a,b,_ = make(case)
        pipe.send("ready")
        pipe.recv()
        t, c = now(), process_time()
        x = la.spsolve(a, b, use_umfpack=False)
        err = residual(a, b, x)
        pipe.send((t, now(), err, process_time()-c))
        del a,b,x


def rule(spec):
    return ("cg" if spec["spd"] else "bicgstab") + (
           "_jacobi" if spec["diagonal_ratio"] > 1.1 else "")
