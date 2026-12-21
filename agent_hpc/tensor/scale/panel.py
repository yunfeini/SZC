"""Can a real cluster LLM choose between two forecast-compatible bundles? Randomize both orders."""

import csv
import json
import random
import sys
from pathlib import Path

from agents import backend, choice
from inputs import D, draw

cfg = json.loads(Path("design.json").read_text())

PROMPT = (
    "Select one action for this HPC batch. The first priority is more predicted extra completed requests after matching, "
    "then fewer probes, then a shorter predicted preparation. Do not use agent count as the objective. "
    "Both bundles passed admission checks. No actual probe outcomes have been observed."
)


def keys(r, mode):
    if not r[mode + "_keys"]:
        return []
    return [tuple(map(int, x.split("@"))) for x in r[mode + "_keys"].split("|")]


def panel(folder, root):
    rng = random.Random(7789)
    catalog = json.loads((root / "catalog.json").read_text())
    cases = []
    for n in [16, 32, 64]:
        with (folder / f"wide-{n}.csv").open() as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 1000
        for m in [2, 5]:
            visible = [
                r
                for r in rows
                if int(r["menu"]) == m and int(r["joint_pred"]) > int(r["greedy_pred"])
            ]
            for r in rng.sample(visible, 4):
                e = int(r["epoch"])
                templates, _, _, _ = draw(D["seeds"][e // 100], e % 100, n, "wide")

                def obs(mode, r=r, m=m, templates=templates):
                    ids = keys(r, mode)
                    c = [
                        catalog[(0 if m == 2 else 39) + 3 * templates[i] + q][
                            "forecast"
                        ]
                        for i, q in ids
                    ]
                    return {
                        "predicted_extra_completions": int(r[mode + "_pred"]),
                        "probes": len(ids),
                        "predicted_seconds": round(max(c, default=0), 4),
                    }

                for a, b in [("joint", "greedy"), ("greedy", "joint")]:
                    cases.append(
                        (
                            {"n": n, "menu": m, "epoch": e, "A": a, "B": b},
                            {
                                "agents": n,
                                "baseline": int(r["base"]),
                                "A": obs(a),
                                "B": obs(b),
                            },
                        )
                    )
    rng.shuffle(cases)
    return cases


def run(root, folder):
    from kernel import emit

    cases = panel(folder, root)
    out = root / "panel"
    out.mkdir()
    with backend(out, cfg) as port:
        for condition, features in cases:
            answer, rec = choice(
                port, cfg, "HPC", features, {"bundle": ["A", "B"]}, PROMPT
            )
            emit(
                out / "calls.jsonl",
                dict(condition=condition, features=features, answer=answer, **rec),
            )


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2] if len(sys.argv) > 2 else sys.argv[1]))
