import gzip
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from catalog import TR, D, make

KEY = "source,period,slots,rotation,gpu,cooldown,span,condition,policy"
HEAD = (
    KEY
    + ",submitted,served,p95,paid,ticks,rounds,tests,late,exposed,failed,revoked,reopened,probe_ok,by_test,immediate_failed,local_gain,complement,pre_done,pre_miss,mid_done,mid_miss,post_done,post_miss,miss2,test2,miss6,test6,miss11,test11"
)


def run(root, tmp):
    make(root)
    scenes = json.loads((TR / "design.json").read_text())["scenarios"]
    jobs = [
        (s, p, k, r, g) for r in range(13) for s, p, k in scenes for g in D["cards"]
    ]

    def solve(args):
        s, p, k, r, g = args
        base = tmp / f"{s}{p}-{r}-{g}"
        subprocess.run(
            [
                tmp / "sim",
                root,
                s,
                str(p),
                str(k),
                str(r),
                base,
                str(g),
                str(D["cooldown"]),
                str(D["phase_ticks"]),
            ],
            check=True,
        )
        assert len(base.with_suffix(".csv").read_text().splitlines()) == 16
        print(base.name, flush=True)
        return base

    with ThreadPoolExecutor(max_workers=6) as pool:
        outputs = list(pool.map(solve, jobs))
    for ext, header, target in [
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
            if header:
                z.write((header + "\n").encode())
            for p in outputs:
                if ext == ".log" and p.name != "pai60-0-3":
                    continue
                with p.with_suffix(ext).open("rb") as f:
                    shutil.copyfileobj(f, z)
            if z is not raw:
                z.close()


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
