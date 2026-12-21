import gzip
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from build import build

KEY = "source,period,rotation,gpu,reserve,cap,split,condition,policy"
HEAD = (
    KEY
    + ",submitted,served,p95,paid,ticks,rounds,tests,direct,late,exposed,certified,failed,exhausted,complement,competitive"
)
USERS = KEY + ",uid,role,done,expired,exposed,certified,failed,tests,direct,denied,paid"


def run(out, tmp):
    out.mkdir(exist_ok=True)
    build(tmp)
    jobs = [
        (s, p, r, g, h, b, l)
        for r in range(13)
        for s, p in [("pai", 60), ("hpc", 600)]
        for g in range(4)
        for h in (0, 20)
        for b in ((2, 1, 8) if s == "pai" else (2,))
        for l in range(3)
    ]

    def solve(job):
        s, b = job[0], job[5]
        prefix = tmp / "-".join(map(str, job))
        subprocess.run([tmp / "sim", s, prefix, *map(str, job[1:])], check=True)
        assert len(prefix.with_suffix(".csv").read_text().splitlines()) == (
            16 if b == 2 else 4
        )
        return prefix

    with ThreadPoolExecutor(max_workers=int(os.environ.get("WORKERS", "6"))) as pool:
        outputs = []
        for f in pool.map(solve, jobs):
            outputs.append(f)
            if len(outputs) % 96 == 0:
                print(len(outputs), len(jobs), flush=True)
    for ext, head, target in [
        (".csv", HEAD, "runs.csv"),
        (".users", USERS, "users.csv.gz"),
        (".log", "", "log0.csv.gz"),
        (".log", "", "log20.csv.gz"),
    ]:
        with (out / target).open("wb") as raw:
            z = (
                gzip.GzipFile(
                    filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=3
                )
                if target.endswith(".gz")
                else raw
            )
            if head:
                z.write((head + "\n").encode())
            for prefix in outputs:
                if ext == ".log" and prefix.name != f"pai-60-0-0-{target[3:-7]}-2-0":
                    continue
                with prefix.with_suffix(ext).open("rb") as f:
                    shutil.copyfileobj(f, z)
            if z is not raw:
                z.close()


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
