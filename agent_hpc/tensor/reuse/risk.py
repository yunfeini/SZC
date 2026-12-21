"""Replay new measurements only for the plan behind the extra 2 s eligibility."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from freeze import HERE, TR, read, write
from retest import check
from stage import stage


def build(work):
    stage(work)
    p = work / "stream/sim.cpp"
    # Injection point is after assignment and before settlement, same as in poisson.
    src = p.read_text()
    assert src.count("bool ok = true;") == 1
    src = src.replace(
        "struct World : Memory {",
        "struct World : Memory {\n int tests=0,boundary=0,offset=-1;bool revoke=false;",
    )
    src = src.replace(
        "bool ok = true;",
        """bool ok = true;
        int box=z.slot[sl];
        if((mix(job.user+1931)%13+rotation)%13==6 && box<6){
          assert(box>=2);
          tests++;
          boundary+=box==2;
          if(offset>=0){
            int index=(mix(job.id+981713)%30+offset)%30;
            ok=holdout[index]<=0.5*(1<<box);
            if(!ok && revoke){
              auto& record=memo[job.user][0];
              // More than one job of this tenant can fail in the same committed round.
              int remove=(1<<(box+1))-1;
              record.mask&=~remove;
              record.suggest&=~remove;
            }
          }
        }
        """,
    )
    p.write_text(src)
    lib = Path(
        os.environ.get("SIMGRID_PREFIX", Path.home() / ".cache/szc-simgrid/3.24/usr")
    )
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O3",
            "-march=native",
            "-I" + str(work),
            "-isystem",
            lib / "include",
            HERE / "risk.cpp",
            "-L" + str(lib / "lib"),
            "-Wl,-rpath," + str(lib / "lib"),
            "-lsimgrid",
            "-o",
            work / "risk",
        ],
        check=True,
    )


def replay(root, work):
    check(root)
    records = [json.loads(s) for s in (root / "records.jsonl").read_text().splitlines()]
    (root / "seconds.txt").write_text(
        " ".join(str(x["seconds"]) for x in records if x["order"]) + "\n"
    )
    scenes = json.loads((TR / "design.json").read_text())["scenarios"]

    def execute(job):
        s, p, k, r = job
        out = work / f"{s}{p}-{r}"
        subprocess.run(
            [
                work / "risk",
                root,
                s,
                str(p),
                str(k),
                str(r),
                out,
                out.with_suffix(".detail"),
            ],
            check=True,
        )
        return out

    with ThreadPoolExecutor(max_workers=6) as pool:
        done = list(
            pool.map(execute, [(s, p, k, r) for r in range(13) for s, p, k in scenes])
        )
    (root / "runs.csv").write_text(
        "source,period,slots,rotation,offset,policy,submitted,served,paid,tests,boundary,failed,expanded\n"
        + "".join(x.read_text() for x in done)
    )
    (root / "case.csv").write_text(
        "offset,policy,uid,task,done,expired\n"
        + "".join(x.with_suffix(".detail").read_text() for x in done)
    )
    rows = read(root / "runs.csv")
    assert len(rows) == 52 * 4 * 8
    prev = {
        (x["source"], x["period"], x["rotation"], x["policy"]): x
        for x in read(HERE / "evidence/runs.csv")
        if x["ttl"] == "-1" or x["policy"] in ("static8", "warm0")
    }
    for x in rows:
        if x["offset"] == "-1":
            k = (
                "static8"
                if x["policy"] == "static_revoke"
                else x["policy"].replace("revoke", "refresh")
            )
            y = prev[x["source"], x["period"], x["rotation"], k]
            assert (x["served"], x["paid"], x["failed"]) == (
                y["served"],
                y["paid"],
                "0",
            )
    summary = []
    for s, p, k in scenes:
        for name in dict.fromkeys(x["policy"] for x in rows):
            group = [
                x
                for x in rows
                if x["source"] == s and int(x["period"]) == p and x["policy"] == name
            ]
            record = {"source": s, "period": p, "policy": name}
            for o in [-1, 0, 10, 20]:
                selected = [x for x in group if int(x["offset"]) == o]
                assert len(selected) == 13
                for field in ("served", "paid", "boundary", "failed"):
                    record[f"{field}_{o}"] = round(
                        mean(float(x[field]) for x in selected), 6
                    )
            summary.append(record)
    write(root / "summary.csv", summary)
    print("Verified 416 control trajectories, tested 3 index offsets.")


if __name__ == "__main__":
    root, work = map(Path, sys.argv[1:])
    build(work)
    replay(root, work)
