"""Run supplied A and b from SuiteSparse. Reuse SZC's independent residual check."""

import csv
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = Path(os.environ.get("SZC_DATA_CACHE", Path.home() / ".cache/szc-sparse"))
sys.path.insert(0, str(ROOT.parent / "plan_lab"))
from solvers import TOL, residual  # isort: skip

import numpy as np
import scipy.io
import scipy.sparse.linalg as la

NAMES = [f"HB/sherman{i}" for i in range(1, 6)] + ["Schmid/thermal1"]
REV = "b90828953bd0c235cc418ab2d3f8776dfd4e4cc9"


def load(key):
    path = CACHE / (key.replace("/", "_") + ".mat")
    obj = scipy.io.loadmat(path, squeeze_me=True, struct_as_record=False)["Problem"]
    assert obj.name == key
    A = obj.A.tocsr()
    A.sort_indices()
    b = np.asarray(obj.b).ravel()
    assert A.shape == (len(b), len(b)) and A.dtype == b.dtype == np.float64
    assert np.isfinite(A.data).all() and np.isfinite(b).all() and np.linalg.norm(b) > 0
    return A, b


def sources(folder):
    import subprocess

    entries = []
    for key in NAMES:
        urls = {
            "https://sparse.tamu.edu/mat/" + key + ".mat": key.replace("/", "_")
            + ".mat"
        }
        for device in ("V100_SXM2/cuda", "Xeon_Gold_6230/omp"):
            path = "data/" + device + "/SuiteSparse/" + key + ".json"
            urls[
                "https://raw.githubusercontent.com/ginkgo-project/ginkgo-data/"
                + REV
                + "/"
                + path
            ] = path
        for url, file in urls.items():
            target = CACHE / file
            if not target.exists():
                target.parent.mkdir(exist_ok=True, parents=True)
                tmp = target.with_suffix(".part")
                subprocess.run(
                    [
                        "curl",
                        "--retry",
                        "3",
                        "--max-time",
                        "90",
                        "-fsSL",
                        url,
                        "-o",
                        str(tmp),
                    ],
                    check=True,
                )
                tmp.replace(target)
            row = {
                "case": key,
                "file": file,
                "url": url,
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            }
            A, _ = load(key)
            row.update(dimension=A.shape[0], nnz=A.nnz)
            if file.endswith(".json"):
                obj = json.loads(target.read_text())[0]
                assert (
                    obj["problem"]["name"] == key.split("/")[1]
                    and obj["problem"]["rows"] == A.shape[0]
                )
                row.update(
                    spmv=len(obj.get("spmv", {})), solver=len(obj.get("solver", {}))
                )
            entries.append(row)
    original = ROOT / "results/sources.json"
    if original.exists():
        assert entries == json.loads(original.read_text()), "Source files changed"
    (folder / "sources.json").write_text(json.dumps(entries, indent=2) + "\n")


def run(method, A, b):
    if method == "cpu_lu":
        return la.splu(A.tocsc()).solve(b), 0
    if method == "cpu_ilu_bicgstab":
        ilu = la.spilu(A.tocsc())
        M = la.LinearOperator(A.shape, matvec=ilu.solve, dtype=A.dtype)
        return la.bicgstab(A, b, M=M, rtol=TOL, atol=0.0)
    if method == "gpu_qr":
        import cupy as cp
        import cupyx.scipy.sparse as sp
        from cupyx.scipy.sparse.linalg import lsqr

        x = lsqr(sp.csr_matrix(A), cp.asarray(b))[0]
        answer = cp.asnumpy(x)
        cp.cuda.get_current_stream().synchronize()
        return answer, None
    raise ValueError(method)


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    sources(folder)
    import cupy as cp

    versions = {
        "python": sys.version.split()[0],
        "scipy": scipy.__version__,
        "numpy": np.__version__,
        "cupy": cp.__version__,
        "gpu": cp.cuda.runtime.getDeviceProperties(0)["name"].decode(),
        "cuda": cp.cuda.runtime.runtimeGetVersion(),
        "tol": TOL,
    }
    (folder / "device.json").write_text(json.dumps(versions, indent=2) + "\n")
    with (folder / "solves.csv").open("w") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(
            [
                "case",
                "plan",
                "repeat",
                "time_s",
                "relative_residual",
                "info",
                "passed",
                "exception",
            ]
        )
        for key in NAMES:
            A, b = load(key)
            for method in ("cpu_lu", "cpu_ilu_bicgstab", "gpu_qr"):
                for rep in range(1, 4):
                    a = A.copy()
                    rhs = b.copy()
                    start = time.perf_counter()
                    note = ""
                    try:
                        x, info = run(method, a, rhs)
                        elapsed = time.perf_counter() - start
                        err = residual(A, b, x)
                    except (RuntimeError, ValueError, ArithmeticError) as exc:
                        elapsed = time.perf_counter() - start
                        note = str(exc).splitlines()[0][:180]
                        err = info = None
                    ok = err is not None and err <= TOL and info in (0, None)
                    out.writerow([key, method, rep, elapsed, err, info, int(ok), note])
                    f.flush()
                print(key, method, round(elapsed, 5), err, info, ok, note, flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
