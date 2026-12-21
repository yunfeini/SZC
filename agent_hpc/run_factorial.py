"""Generate paired, closed-loop PED workloads and invoke the SimGrid model."""
import csv
import hashlib
import io
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
with (HERE.parent / "schedule_plots/pedestrian_schedule.csv").open() as f:
    PED = list(csv.DictReader(f))
assert [int(r["cores"]) for r in PED] == [1, 2, 4, 8, 16, 24, 32, 48]
FIELDS = ("policy,n,required,started,slo,mean_s,p95_s,worst_s,slot_h,"
          "unused,mean_width,drain_h,p95_t0,p95_t1,p95_t2").split(",")
LOADS = (0.35, 0.75, 1.10)
SCENARIOS = ("mixed", "all", "small_noise", "no_bg", "first")
SEEDS = range(20)


def workload(seed, load, scenario):
    # At width 16 there are 8*4 + 8*1 launches available with 8 background jobs.
    # Keep identical arrivals when removing the background load.
    rate = load * 40 / (8 * 586)
    arrivals, owners, gates, service = [np.random.default_rng(s) for s in
                                        np.random.SeedSequence([20261215, seed]).spawn(4)]
    lines = []
    t = 0
    while True:
        t += arrivals.exponential(1 / rate)
        if t > 10 * 3600:
            break
        tenant = owners.choice(3, p=(.5,.25,.25))
        k = gates.choice([1, 2, 4], size=2)
        if scenario == "all":
            k[:] = 4
        if scenario == "first":
            k[:] = 1
        lines.append(" ".join(map(str, (t, tenant, *k, *service.normal(size=8)))))
    body = "\n".join(lines) + "\n"
    header = [f"{len(lines)} {0 if scenario == 'no_bg' else 8} {int(scenario == 'mixed')}"]
    for r in PED:
        t = float(r["wall_mean_s"])
        sigma = float(r["wall_stdev_s"])/t if scenario == "small_noise" else .1
        header.append(f"{r['cores']} {t} {sigma}")
    return "\n".join(header) + "\n" + body, hashlib.sha256(body.encode()).hexdigest()[:16]


def execute(args):
    exe, platform, scenario, load, seed = args
    data, key = workload(seed, load, scenario)
    result = subprocess.run([exe, platform], input=data, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError((scenario, load, seed, result.stderr[-1200:]))
    rows = list(csv.DictReader(io.StringIO(result.stdout), fieldnames=FIELDS))
    assert len(rows) == (19 if scenario == "mixed" else 5)
    assert len({(r["n"], r["required"]) for r in rows}) == 1
    if scenario == "all":
        values = {r["policy"]: tuple(r[f] for f in FIELDS[1:]) for r in rows}
        assert values["A16"] == values["C16"] and values["D"] == values["B"] == values["cap"]
    return [dict(scenario=scenario, load=load, seed=seed, trace=key, **r) for r in rows]


def main():
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp)/"nodes.xml"
        hosts = "".join(f'<host id="n{i}" speed="1Gf" core="64"/>' for i in range(16))
        xml.write_text('<?xml version="1.0"?>\n'
                       '<!DOCTYPE platform SYSTEM "https://simgrid.org/simgrid.dtd">\n'
                       '<platform version="4.1"><zone id="cluster" routing="Full">'
                       + hosts + '</zone></platform>\n')
        tasks = [(exe, xml, s, load, seed) for s in SCENARIOS for load in LOADS for seed in SEEDS]
        rows = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            for i, batch in enumerate(pool.map(execute, tasks), 1):
                rows.extend(batch)
                if i % len(SEEDS) == 0:
                    print(i, batch[0]["scenario"], batch[0]["load"], flush=True)
        with (HERE/"factorial_runs.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
