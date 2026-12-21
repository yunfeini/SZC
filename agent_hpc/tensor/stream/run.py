import gzip
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from input import D

SPEC = "source,period,slots,rotation,priority,policy,rate"
STAT = (
    SPEC
    + ",submitted,served,paid,p95,ticks,multi,peak,asks,confirmed,late,replaced,negotiated,shortage,local_gain,complement,hit,possible,strict"
)
USERS = SPEC + ",uid,done,expired"


def run(root, work, additional=False):
    work.mkdir(exist_ok=True)
    outdir = root / "controls" if additional else root
    outdir.mkdir(exist_ok=True)
    jobs = [
        (src, p, k, r) for r in range(D["rotations"]) for src, p, k in D["scenarios"]
    ]

    def execute(args):
        src, p, k, r = args
        prefix = work / f"{src}{p}-{r}"
        subprocess.run(
            [
                work / "sim",
                root,
                src,
                str(p),
                str(k),
                str(r),
                prefix,
                *(["extra"] if additional else []),
            ],
            check=True,
        )
        assert len(prefix.with_suffix(".csv").read_text().splitlines()) == (
            9 if additional else 38
        )
        print(prefix.name, flush=True)
        return prefix

    with ThreadPoolExecutor(max_workers=5) as pool:
        prefixes = list(pool.map(execute, jobs))
    for ext, head, name in [
        (".csv", STAT, "runs.csv"),
        (".users", USERS, "tenants.csv.gz"),
        (".log", "", "decisions.csv.gz"),
    ]:
        if ext == ".log" and additional:
            continue
        with (outdir / name).open("wb") as raw:
            out = (
                gzip.GzipFile(
                    filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=5
                )
                if name.endswith(".gz")
                else raw
            )
            if head:
                out.write((head + "\n").encode())
            for base in prefixes:
                if ext == ".log" and base.name != "pai60-0":
                    continue
                with base.with_suffix(ext).open("rb") as f:
                    shutil.copyfileobj(f, out)
            if out is not raw:
                out.close()


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]), len(sys.argv) > 3)
