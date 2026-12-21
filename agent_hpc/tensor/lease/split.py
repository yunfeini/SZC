"""Exploratory randomized same-observation check of delegating path comparison."""

import random
import sys
from pathlib import Path

from agents import backend, choice
from protocol import PROMPT

from kernel import cfg, emit, read

GRANT = (
    "Act for B. Return the complete set of permitted registered paths. Include every path whose allowed flag is true. "
    "If both flags are true choose both. If neither is true choose neither. The scheduler will rank paths by time."
)


def pairs(root):
    rng = random.Random(914)
    rows = [x for x in read(root / "runs.jsonl") if x["actor"] == "fresh"]
    rng.shuffle(rows)
    for x in rows:
        order = ["direct", "grant"]
        rng.shuffle(order)
        for role in order:
            r = x["contract"]
            if role == "direct":
                specification = (
                    {"path": ["size", "work", "decline"]},
                    PROMPT,
                    r["path"],
                )
            else:
                specification = (
                    {"paths": ["size", "work", "both", "neither"]},
                    GRANT,
                    "both" if len(r["access"]) == 2 else r["path"],
                )
            yield x, role, specification


def run(root):
    out = root / "split"
    out.mkdir()
    with backend(out, cfg) as port:
        for x, role, (field, prompt, expected) in pairs(root):
            answer, rec = choice(port, cfg, "B", x["contract"]["obs"], field, prompt)
            emit(
                out / "calls.jsonl",
                dict(
                    rid=x["id"],
                    task=role,
                    answer=answer,
                    expected=expected,
                    valid=answer == {next(iter(field)): expected},
                    **rec,
                ),
            )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
