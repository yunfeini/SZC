import gzip
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from build import build

KEY = "source,period,rotation,gpu,split,policy,chances,access"
METRICS = "submitted,served,p95,paid,ticks,rounds,tests,direct,late,exposed,certified,failed,exhausted,complement,competitive"
EXTRA = "available,multi,largest,raw_pairs,visible_pairs,strict,gap,two_gap,many_gap,fifo_gap,hash_gap,wide_joint,wide_step"
HEAD = KEY + ",solver," + METRICS + "," + EXTRA
JOBS = KEY + ",job,joint_tick,step_tick"


def run(out, tmp):
    out.mkdir(exist_ok=True)
    build(tmp)
    jobs = [
        (s, p, r, g, l)
        for r in range(13)
        for s, p in [("pai", 60), ("hpc", 600)]
        for g in range(4)
        for l in range(3)
    ]

    def solve(job):
        p = tmp / "-".join(map(str, job))
        subprocess.run([tmp / "sim", job[0], p, *map(str, job[1:])], check=True)
        assert len(p.with_suffix(".csv").read_text().splitlines()) == 24
        return p

    outputs = []
    with ThreadPoolExecutor(max_workers=int(os.environ.get("WORKERS", "6"))) as pool:
        for f in pool.map(solve, jobs):
            outputs.append(f)
            if len(outputs) % 24 == 0:
                print(len(outputs), len(jobs), flush=True)
    for ext, target, header in [
        (".csv", "runs.csv", HEAD),
        (".jobs", "changes.csv.gz", JOBS),
        (".log", "decisions.csv.gz", ""),
    ]:
        with (out / target).open("wb") as f:
            stream = (
                gzip.GzipFile(
                    fileobj=f, filename="", mode="wb", compresslevel=4, mtime=0
                )
                if target.endswith(".gz")
                else f
            )
            if header:
                stream.write((header + "\n").encode())
            for p in outputs[:1] if ext == ".log" else outputs:
                with p.with_suffix(ext).open("rb") as fr:
                    shutil.copyfileobj(fr, stream)
            if stream is not f:
                stream.close()


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
