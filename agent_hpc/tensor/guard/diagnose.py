"""Cost and opportunity diagnostics, only on observed A histories."""

import csv
import json
import sys
from collections import Counter
from itertools import groupby
from pathlib import Path
from statistics import median


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def save(p, rows):
    with p.open("w") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def run(root):
    totals = []
    for folder in ("online", "middle"):
        out = root / folder
        raw = [json.loads(s) for s in (out / "runs.jsonl").read_text().splitlines()]
        groups = read(out / "windows.csv")

        def key(x):
            return (int(x["n"]), x["actor"])

        for (n, actor), subset in groupby(sorted(groups, key=key), key):
            rows = list(subset)
            calls = [
                c
                for x in raw
                if x["actor"] == actor and x["n"] == n
                for c in x["info"]["calls"]
            ]
            why = Counter(x["why"] for x in rows)
            possible = sum(int(x["after_B_possible"]) for x in rows)
            assert all(not int(x["insert"]) or int(x["after_B_possible"]) for x in rows)
            totals.append(
                dict(
                    batch=n,
                    actor=actor,
                    count=len(rows),
                    calls=len(calls),
                    B_correct=sum(int(x["b_valid"]) for x in rows),
                    hpc_correct=sum(int(x["hpc_valid"] or "0") for x in rows)
                    if actor == "model"
                    else "",
                    feasible_once=sum(int(x["feasible_count"]) > 0 for x in rows),
                    feasible_at_1=sum(
                        x["marks"][0]["feasible"]
                        for x in raw
                        if x["actor"] == actor and x["n"] == n
                    ),
                    valid_offer_in_window=possible,
                    permit=sum(int(x["permit"]) for x in rows),
                    **{k: why[k] for k in ("insert", "expired", "rejected", "recheck")},
                    negotiation_median=median(float(x["latency_s"]) for x in rows),
                    B_median=median(float(x["b_duration_s"]) for x in rows),
                    summed_http_s=sum(c["elapsed_s"] for c in calls),
                    input_tokens=sum(c["input_tokens"] or 0 for c in calls),
                    output_tokens=sum(c["output_tokens"] or 0 for c in calls),
                )
            )
    save(root / "durations.csv", sorted(totals, key=lambda x: x["batch"]))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
