"""Audit coverage with fixed solver menus and held-out ASlib folds."""

import csv
import hashlib
import itertools
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = (
    Path(os.environ.get("SZC_DATA_CACHE", Path.home() / ".cache/szc-sparse"))
    / "SAT12-INDU"
)
BASE = "https://raw.githubusercontent.com/coseal/aslib_data/551b22beef8df17de59286b4822ef720e0aa4d6f/SAT12-INDU/"


def records(name):
    with (CACHE / name).open() as stream:
        for line in stream:
            if line.strip().lower() == "@data":
                break
        yield from csv.reader(stream)


def main(out):
    CACHE.mkdir(exist_ok=True, parents=True)
    out.mkdir(exist_ok=True, parents=True)
    manifest = {}
    for file in (
        "algorithm_runs.arff",
        "cv.arff",
        "ground_truth.arff",
        "readme.txt",
        "description.txt",
    ):
        path = CACHE / file
        if not path.exists():
            subprocess.run(
                [
                    "curl",
                    "--retry",
                    "3",
                    "--max-time",
                    "90",
                    "-fsSL",
                    BASE + file,
                    "-o",
                    str(path) + ".part",
                ],
                check=True,
            )
            Path(str(path) + ".part").replace(path)
        manifest[file] = {
            "url": BASE + file,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    original = ROOT / "results/aslib_sources.json"
    if original.exists():
        assert manifest == json.loads(original.read_text())
    (out / "aslib_sources.json").write_text(json.dumps(manifest, indent=2) + "\n")
    folds = {}
    for case, rep, fold in records("cv.arff"):
        assert rep == "1" and case not in folds
        folds[case] = int(fold)
    truth = dict(records("ground_truth.arff"))
    assert set(truth) == set(folds) and set(folds.values()) == set(range(1, 11))
    times = {case: {} for case in folds}
    for case, rep, solver, seconds, status in records("algorithm_runs.arff"):
        assert rep == "1" and solver not in times[case] and status in ("ok", "timeout")
        times[case][solver] = float(seconds) if status == "ok" else None
    names = sorted(next(iter(times.values())))
    assert all(sorted(row) == names for row in times.values())
    hits = {s: {c for c, row in times.items() if row[s] is not None} for s in names}
    pairs = {p: hits[p[0]] | hits[p[1]] for p in itertools.combinations(names, 2)}
    # Sort ties by solver name. Neither coverage nor solver selection uses test rows for fitting.
    stats = {
        "instances": len(times),
        "solvers": len(names),
        "runs": len(times) * len(names),
        "ok_runs": sum(map(len, hits.values())),
        "known_labels": sum(v != "?" for v in truth.values()),
        "any_ok": len(set.union(*hits.values())),
        "two_or_more_ok": sum(
            sum(t is not None for t in r.values()) >= 2 for r in times.values()
        ),
        "best_fixed_one_in_sample": max(map(len, hits.values())),
        "best_fixed_pair_in_sample": max(map(len, pairs.values())),
        "cv_one": 0,
        "cv_pair": 0,
        "cv_pair_faster_elsewhere": 0,
        "cv_oracle_extra": 0,
        "cv_pair_adds_over_one": 0,
        "cv_pair_loses_vs_one": 0,
    }
    with (out / "aslib_folds.csv").open("w") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            [
                "fold",
                "test_n",
                "single",
                "pair_a",
                "pair_b",
                "single_ok",
                "pair_ok",
                "any_ok",
                "other_solver_strictly_faster_on_pair_covered",
            ]
        )
        for fold in range(1, 11):
            test = {c for c, k in folds.items() if k == fold}
            train = set(times) - test
            one = max(hits, key=lambda s: len(hits[s] & train))
            pair = max(pairs, key=lambda p: len(pairs[p] & train))
            a = hits[one] & test
            b = pairs[pair] & test
            any_ok = test & set.union(*hits.values())
            faster = sum(
                min(t for t in times[c].values() if t is not None)
                < min(times[c][s] for s in pair if times[c][s] is not None)
                for c in b
            )
            stats["cv_pair_faster_elsewhere"] += faster
            stats["cv_one"] += len(a)
            stats["cv_pair"] += len(b)
            stats["cv_pair_adds_over_one"] += len(b - a)
            stats["cv_pair_loses_vs_one"] += len(a - b)
            stats["cv_oracle_extra"] += len(any_ok - b)
            w.writerow(
                [fold, len(test), one, *pair, len(a), len(b), len(any_ok), faster]
            )
    assert stats["cv_pair"] + stats["cv_oracle_extra"] == stats["any_ok"]
    print(stats)
    (out / "aslib_summary.json").write_text(json.dumps(stats, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
