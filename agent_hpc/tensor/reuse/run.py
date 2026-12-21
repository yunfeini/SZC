import gzip
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from freeze import TR, freeze

KEY = "source,period,slots,rotation,policy,ttl"
HEAD = (
    KEY
    + ",submitted,served,paid,registration,p95,ticks,asks,confirmed,late,replaced,local_gain,complement,hit,positive,negative,cached,fresh,suppressed,retries,expanded"
)


def run(root, work):
    freeze(root)
    cfg = json.loads((TR / "design.json").read_text())
    jobs = [(s, p, k, r) for r in range(13) for s, p, k in cfg["scenarios"]]

    def execute(job):
        s, p, k, r = job
        prefix = work / f"{s}{p}-{r}"
        subprocess.run(
            [work / "sim", root, s, str(p), str(k), str(r), prefix], check=True
        )
        assert len(prefix.with_suffix(".csv").read_text().splitlines()) == 49
        print(prefix.name, flush=True)
        return prefix

    with ThreadPoolExecutor(max_workers=6) as pool:
        cases = list(pool.map(execute, jobs))
    for ext, head, target in [
        (".csv", HEAD, "runs.csv"),
        (".users", KEY + ",uid,done,expired", "users.csv.gz"),
        (".log", "", "decisions.csv.gz"),
    ]:
        with (root / target).open("wb") as raw:
            z = (
                gzip.GzipFile(
                    filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=4
                )
                if target.endswith(".gz")
                else raw
            )
            if head:
                z.write((head + "\n").encode())
            for p in cases:
                if ext == ".log" and p.name != "pai60-0":
                    continue
                with p.with_suffix(ext).open("rb") as f:
                    shutil.copyfileobj(f, z)
            if z is not raw:
                z.close()


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
