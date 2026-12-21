"""Freeze matched probes, simulate actual executions, and retain costs of invalid offers."""

import csv
import itertools
import json
import math
import subprocess
import sys
from pathlib import Path

from protocol import ARMS, Offer, schedule

HERE = Path(__file__).resolve().parent


def read(path):
    with path.open() as stream:
        for line in stream:
            yield json.loads(line)


def probes(root, rep):
    offers = {}
    for x in read(root / "observations.jsonl"):
        if x["rep"] != rep:
            continue
        key = x["case"], x["lane"], x["mode"]
        assert key not in offers
        offers[key] = Offer(
            *key,
            x["plan_id"],
            x["status"],
            x["request_s"],
            (x["call"] or {}).get("elapsed_s", 0.0),
        )
    decisions = {
        x["occupied"]: (
            (x["answer"] or {}).get("direction", "decline"),
            x["call"]["elapsed_s"],
        )
        for x in read(root / "requests.jsonl")
        if x["rep"] == rep
    }
    outcomes = {
        (x["case"], x["lane"], x["mode"]): x
        for x in read(root / "executions.jsonl")
        if x["rep"] == rep
    }
    assert set(outcomes) == {k for k, v in offers.items() if v.status == "offered"}
    return offers, decisions, outcomes


def run_simgrid(exe, inputs):
    records = list(dict.fromkeys(inputs))
    result = {}
    for i in range(0, len(records), 512):
        chunk = records[i : i + 512]
        payload = (
            str(len(chunk))
            + "\n"
            + "".join(" ".join(map(str, c)) + "\n" for c in chunk)
        )
        lines = subprocess.run(
            [str(exe), str(HERE / "platform.xml")],
            input=payload,
            text=True,
            stdout=subprocess.PIPE,
            check=True,
        ).stdout.splitlines()
        for desc, line in zip(chunk, lines, strict=True):
            o, la, da, lb, db, b_first = desc
            sa, fa, sb, fb = map(float, line.split())
            assert math.isclose(fa - sa, da, abs_tol=1e-7) and math.isclose(
                fb - sb, db, abs_tol=1e-7
            )
            assert math.isclose(
                sa, o + (db if la == lb and b_first else 0), abs_tol=1e-7
            )
            assert math.isclose(
                sb, o + (da if la == lb and not b_first else 0), abs_tol=1e-7
            )
            result[desc] = sa, fa, sb, fb
    return result


def rounds(root, cfg, rep):
    prior = json.loads((root / "prior.json").read_text())
    offers, decisions, outcomes = probes(root, rep)
    for (a, b), cluster, planner, menu, opening, window, arm in itertools.product(
        itertools.permutations(cfg["cases"], 2),
        cfg["roles"],
        cfg["roles"],
        cfg["trial_menus"],
        cfg["opening_s"],
        cfg["service_s"],
        ARMS,
    ):
        (pa, pb, bfirst), log = schedule(
            a,
            b,
            arm,
            menu,
            opening,
            window,
            offers,
            prior,
            cluster,
            planner,
            decisions,
            cfg,
        )
        # Reveal only the committed plans to the execution engine.
        x, y = [outcomes[p.case, p.lane, p.mode] for p in (pa, pb)]
        assert x["plan_id"] == pa.plan_id and y["plan_id"] == pb.plan_id
        desc = (
            opening,
            int(pa.lane == "gpu"),
            x["seconds"],
            int(pb.lane == "gpu"),
            y["seconds"],
            int(bfirst),
        )
        yield (
            desc,
            {
                "a": a,
                "b": b,
                "rep": rep,
                "cluster": cluster,
                "tenant": planner,
                "menu": menu,
                "opening": opening,
                "window": window,
                "arm": arm,
                "a_lane": pa.lane,
                "b_lane": pb.lane,
                "a_mode": pa.mode,
                "b_mode": pb.mode,
                "b_first": int(bfirst),
                "a_pass": int(x["pass"]),
                "b_pass": int(y["pass"]),
                "a_s": x["seconds"],
                "b_s": y["seconds"],
                "gpu_s": desc[1] * desc[2] + desc[3] * desc[4],
                **log,
            },
        )


def main(root, cfg):
    with (
        (root / "rounds.csv").open("w") as f,
        (root / "events.jsonl").open("w") as audit,
    ):
        writer = None
        seq = 0
        for rep in range(cfg["repetitions"]):
            records = rounds(root / "probes", cfg, rep)
            while batch := list(itertools.islice(records, 5000)):
                simulated = run_simgrid(root / "simgrid", [d for d, _ in batch])
                for d, row in batch:
                    sa, fa, sb, fb = simulated[d]
                    due = row["opening"] + row["window"]
                    a = int(row["a_pass"] and fa <= due + 1e-9)
                    b = int(row["b_pass"] and fb <= due + 1e-9)
                    print(
                        json.dumps(
                            {"id": seq, "events": row.pop("events")},
                            separators=(",", ":"),
                        ),
                        file=audit,
                    )
                    row.update(
                        id=seq,
                        a_start=sa,
                        a_finish=fa,
                        b_start=sb,
                        b_finish=fb,
                        a_on_time=a,
                        b_on_time=b,
                        delivered=a + b,
                        all_on_time=a * b,
                        wait_s=sa + sb - 2 * row["opening"],
                        makespan_s=max(fa, fb) - row["opening"],
                    )
                    if writer is None:
                        writer = csv.DictWriter(f, list(row), lineterminator="\n")
                        writer.writeheader()
                    writer.writerow(row)
                    seq += 1
    print("SimGrid paired decisions", seq)


if __name__ == "__main__":
    main(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text()))
