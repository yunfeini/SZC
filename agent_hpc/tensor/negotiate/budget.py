"""Roll out a strict channel-seconds cap: reserve 2x8 seconds before asking, return unspent funds."""

import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from report import read, write


def panels(root, mode):
    result = defaultdict(list)
    for x in read(root / "runs" / f"{mode}-128.csv"):
        if (x["horizon"], x["rtt"], x["menu"]) == ("8", "0", "5"):
            result[int(x["trial"]), x["solver"], x["phase"]].append(
                (float(x["paid_s"]), int(x["gain"]))
            )
    for x in read(root / "stop.csv"):
        if x["mode"] == mode:
            result[int(x["trial"]), x["solver"], "stop"].append(
                (float(x["paid_s"]), int(x["gain"]))
            )
    return result


def budget(root):
    detail = []
    report = []
    orders = [random.Random(430001 + i).sample(range(500), 500) for i in range(100)]
    for mode in ["local", "fresh", "omit4"]:
        groups = panels(root, mode)
        # Calibrate the expected cost of protecting future requests on the original cohort.
        if mode == "local":
            reserve = {
                k: statistics.mean(
                    cost
                    for (_, s, p), arr in groups.items()
                    if p == "stop" and s == k
                    for cost, _ in arr
                )
                for k in ("joint", "greedy")
            }
        choices = {(k[1], k[2]) for k in groups}
        for k in ("joint", "greedy"):
            choices.add((k, "budget_cpu"))
            if mode != "local":
                choices.add((k, "budget_staticcpu"))
        for solver, phase in sorted(choices):
            for cap in (2000, 2500, 3000, 3500, 4000):
                values = []
                for trial in range(3):
                    adaptive = phase.startswith("budget_")
                    a = groups[trial, solver, phase.removeprefix("budget_")]
                    local_stop = groups[trial, solver, "stop"] if adaptive else None
                    assert len(a) == 500

                    def score(
                        order, a=a, cap=cap, fallback=local_stop, mean=reserve[solver]
                    ):
                        gain = 0
                        paid = 0
                        batches = 0
                        for i in order:
                            if cap - paid < 16:
                                break
                            # Choose the protocol before any cost or outcome of batch i is read.
                            scarce = cap - paid < 16 + mean * (499 - batches)
                            cost, g = (
                                fallback if fallback is not None and scarce else a
                            )[i]
                            assert 0 <= cost <= 16
                            paid += cost
                            gain += g
                            batches += 1
                        assert paid <= cap
                        return (gain, paid, batches)

                    original = score(range(500))
                    many = [score(order) for order in orders]
                    row = {
                        "mode": mode,
                        "solver": solver,
                        "phase": phase,
                        "cap": cap,
                        "trial": trial,
                        "original_gain": original[0],
                        "gain": statistics.mean(v[0] for v in many),
                        "paid": round(statistics.mean(v[1] for v in many), 4),
                        "served": statistics.mean(v[2] for v in many),
                    }
                    detail.append(row)
                    values.append(row)
                report.append(
                    dict(
                        mode=mode,
                        solver=solver,
                        phase=phase,
                        cap=cap,
                        **{
                            k: round(statistics.mean(r[k] for r in values), 4)
                            for k in ["original_gain", "gain", "paid", "served"]
                        },
                    )
                )
    write(root / "cap.csv", report)
    write(root / "cap_rounds.csv", detail)


if __name__ == "__main__":
    budget(Path(sys.argv[1]))
