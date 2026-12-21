"""Retrospective information limits. Hide private slack independently from A's speed."""

import csv
import json
import sys
from collections import defaultdict
from itertools import product
from pathlib import Path


def bounds(blocks, profiles, a, b):
    # The action must be identical for every row in an observable equivalence class.
    groups = defaultdict(list)
    for (idx, seed, slack), obs in blocks.items():
        item = profiles[idx]
        key = (item["a"], slack if a else None, item["b"] if b else None)
        groups[key].append(obs)
    # For each possible number of new misses maximize joint successes, exactly.
    dp = {0: 0}
    for outcomes in groups.values():
        next_dp = {}
        for action in ("serial", "gap"):
            cost = sum(int(r[action]["new_miss"]) for r in outcomes)
            gain = sum(int(r[action]["both"]) for r in outcomes)
            for m, g in dp.items():
                next_dp[m + cost] = max(next_dp.get(m + cost, -1), g + gain)
        dp = next_dp
    return len(groups), dp


def run(root):
    profiles = json.loads((root / "frozen.json").read_text())
    design = json.loads((root / "design.json").read_text())
    with (root / "blocks.csv").open() as f:
        rows = [r for r in csv.DictReader(f) if r["controller"] in ("serial", "gap")]
    output = []
    hold = []
    for d in design["deadline_fraction"]:
        blocks = defaultdict(dict)
        for r in rows:
            if float(r["deadline"]) == d:
                blocks[int(r["index"]), int(r["seed"]), float(r["slack"])][
                    r["controller"]
                ] = r
        assert len(blocks) == 144 and all(len(x) == 2 for x in blocks.values())
        # Exploratory leave-one-round-out fit. Ties revert to serial.
        for a, b in product((0, 1), repeat=2):
            groups = defaultdict(list)
            for (idx, seed, slack), obs in blocks.items():
                item = profiles[idx]
                key = (item["a"], slack if a else None, item["b"] if b else None)
                groups[key].append((seed, obs))
            for test in design["seeds"]:
                chosen = []
                train_misses = 0
                for group in groups.values():
                    train = [obs for seed, obs in group if seed != test]

                    def score(mode, train=train):
                        return sum(int(o[mode]["both"]) for o in train)

                    use = not any(int(o["gap"]["new_miss"]) for o in train) and score(
                        "gap"
                    ) > score("serial")
                    action = "gap" if use else "serial"
                    train_misses += sum(int(o[action]["new_miss"]) for o in train)
                    chosen.extend(obs[action] for seed, obs in group if seed == test)
                assert len(chosen) == 48 and train_misses == 0
                hold.append(
                    dict(
                        deadline=d,
                        A=a,
                        B=b,
                        test=test,
                        n=len(chosen),
                        insert=sum(r["action"] == "gap" for r in chosen),
                        **{
                            k: sum(int(o[k]) for o in chosen)
                            for k in ("both", "new_miss")
                        },
                    )
                )
        curves = {
            (a, b): bounds(blocks, profiles, a, b) for a, b in product((0, 1), repeat=2)
        }
        ceiling = sum(
            max(int(r["both"]) for r in obs.values()) for obs in blocks.values()
        )
        for cap in range(1 + len(blocks)):
            item = {
                "deadline": d,
                "cap": cap,
                "contracts": len(blocks),
                "free_oracle": ceiling,
            }
            for (a, b), (k, dp) in curves.items():
                score = max(g for m, g in dp.items() if m <= cap)
                item[f"v{a}{b}"] = score
                item[f"groups{a}{b}"] = k
            assert (
                item["v00"]
                <= min(item["v01"], item["v10"])
                <= max(item["v01"], item["v10"])
                <= item["v11"]
                <= ceiling
            )
            item["joint_minus_best_single"] = item["v11"] - max(
                item["v10"], item["v01"]
            )
            item["interaction"] = item["v11"] - item["v01"] - item["v10"] + item["v00"]
            output.append(item)
        # Exhaustive cross-check for the smallest interface (only four A identities).
        for cap in (0, 1, 5, 10, 144):
            feasible = []
            for choices in product(("serial", "gap"), repeat=len(design["A"])):
                byname = dict(zip(design["A"], choices, strict=True))
                selected = [
                    obs[byname[profiles[i]["a"]]] for (i, s, l), obs in blocks.items()
                ]
                if sum(int(r["new_miss"]) for r in selected) <= cap:
                    feasible.append(sum(int(r["both"]) for r in selected))
            assert output[cap - 145]["v00"] == max(feasible)
    with (root / "holdout.csv").open("w") as f:
        w = csv.DictWriter(f, list(hold[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(hold)
    with (root / "contracts.csv").open("w") as f:
        w = csv.DictWriter(f, list(output[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(output)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
