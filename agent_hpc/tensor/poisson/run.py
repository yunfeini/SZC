import gzip
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from catalog import TR, build, load

KEY = "source,period,slots,rotation,policy"
HEADER = (
    KEY
    + ",submitted,served,paid,p95,ticks,rounds,choices,late,changed,failed,local_gain,complement,hit,possible,strict"
)


def run(root, work):
    build(root)
    cfg = load(TR / "design.json")
    scenarios = [(src, p, k, r) for r in range(13) for src, p, k in cfg["scenarios"]]
    for name, file in [("primary", "tables.txt"), ("shape", "shape.txt")]:
        tmp = work / name
        tmp.mkdir()
        shutil.copyfile(root / file, tmp / "tables.txt")
        out = root / name
        out.mkdir(exist_ok=True)

        def execute(job, tmp=tmp, name=name):
            src, p, k, r = job
            prefix = tmp / f"{src}{p}-{r}"
            subprocess.run(
                [work / "solver", tmp, src, str(p), str(k), str(r), prefix], check=True
            )
            assert len(prefix.with_suffix(".csv").read_text().splitlines()) == 12
            print(name, prefix.name, flush=True)
            return prefix

        with ThreadPoolExecutor(max_workers=5) as pool:
            prefixes = list(pool.map(execute, scenarios))
        for ext, head, target in [
            (".csv", HEADER, "runs.csv"),
            (".users", KEY + ",uid,done,expired", "users.csv.gz"),
            (".log", "", "decisions.csv.gz"),
        ]:
            with (out / target).open("wb") as raw:
                z = (
                    gzip.GzipFile(
                        filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=4
                    )
                    if target.endswith(".gz")
                    else raw
                )
                if head:
                    z.write((head + "\n").encode())
                for p in prefixes:
                    if ext == ".log" and p.name != "pai60-0":
                        continue
                    with p.with_suffix(ext).open("rb") as f:
                        shutil.copyfileobj(f, z)
                if z is not raw:
                    z.close()


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
