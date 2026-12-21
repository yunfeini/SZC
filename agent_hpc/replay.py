"""Compare identical start-order service samples with and without node boundaries."""
import csv
import math
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "dbs_allocation_sim"
sys.path.insert(0, str(OLD))
import sched_framework as fw


def simulate(exe, platform, nodes, policy, trace):
    p = subprocess.run([exe, platform, str(nodes), "35", policy], input=trace,
                       text=True, check=True, stdout=subprocess.PIPE)
    count, peak, hits, busy, end = map(float, p.stdout.split())
    elapsed = max(fw.HORIZON_S, end)
    return dict(jobs=int(count), peak=int(peak), on_time=hits/count,
                reserved=busy/(1024*elapsed), elapsed_h=elapsed/3600)


def main(exe):
    with (OLD / "sched_gain_repro_1024_a.csv").open() as f:
        old = {(int(r["seed"]), r["policy"]): r for r in csv.DictReader(f)
               if float(r["loadx"]) == 64}
    mode = fw.FDS_MODES[2, 32]
    assert mode["passed"] and mode["cores"] == 35
    rows = []
    with tempfile.TemporaryDirectory() as folder:
        for nodes in (1, 16):
            platform = Path(folder) / "cluster.xml"
            hosts = "".join(f'<host id="n{i}" speed="1Gf" core="{1024//nodes}"/>'
                            for i in range(nodes))
            platform.write_text('<?xml version="1.0"?>\n'
                                '<!DOCTYPE platform SYSTEM "https://simgrid.org/simgrid.dtd">\n'
                                '<platform version="4.1"><zone id="cluster" routing="Full">'
                                + hosts + '</zone></platform>\n')
            for load in (32, 64):
                for seed in fw.SEEDS:
                    jobs = fw.jobs_fds_hetero(load, seed)
                    rng = np.random.default_rng(seed)
                    trace = "".join(f"{j.arrival} {j.deadline} {mode['wall'] * rng.lognormal(0, fw.JITTER_SIGMA['fds'])}\n"
                                    for j in jobs)
                    for policy, label in (("fcfs", "static_2_32"), ("edf", "cheap")):
                        out = simulate(exe, platform, nodes, policy, trace)
                        assert out["jobs"] == len(jobs) and out["peak"] <= nodes*((1024//nodes)//35)
                        if nodes == 1 and load == 64:
                            ref = old[seed, label]
                            assert float(ref["mean_width"]) == 35
                            for metric, col in (("on_time", "qos_own"), ("reserved", "util"),
                                                ("elapsed_h", "elapsed_h")):
                                assert math.isclose(out[metric], float(ref[col]), abs_tol=1e-8), (out, ref)
                        rows.append(dict(nodes=nodes, load=load, policy=policy, seed=seed, **out))
    with (HERE / "placement.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    for key in sorted(set((r["nodes"], r["load"], r["policy"]) for r in rows)):
        group = [r for r in rows if (r["nodes"], r["load"], r["policy"]) == key]
        print(key, {k: round(statistics.mean(r[k] for r in group), 5)
                    for k in ("peak", "on_time", "reserved", "elapsed_h")})


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
