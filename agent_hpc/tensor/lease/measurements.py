"""Measured outcomes and paired replay. Never mix independent physical executions in one endpoint."""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

from protocol import D, authorized, permits


def save(path, rows):
    with path.open("w") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def score(r, a, b, serial, c, insert):
    return {
        "a_s": a,
        "b_s": b,
        "A": int(a <= r["da"]),
        "B": int(b <= r["db"]),
        "both": int(a <= r["da"] and b <= r["db"]),
        "miss": int(serial <= r["da"] < a),
        "recovered": int(a <= r["da"] < serial),
        "over": int(insert and c > r["budget"]),
        "delayed_s": a - serial,
        "service_s": c,
        "total": a + b,
    }


def group(rows):
    paid = [z["request_s"] for z in rows if z["asked"]]
    return dict(
        n=len(rows),
        **{
            k: sum(x[k] for x in rows)
            for k in [
                "asked",
                "hits",
                "invalid",
                "insert",
                "A",
                "B",
                "both",
                "miss",
                "recovered",
                "over",
            ]
        },
        paid_s=sum(paid),
        median_s=median(paid) if paid else 0,
        avg_jct_pair=mean(x["total"] for x in rows),
    )


def calc(root):
    runs = list(map(json.loads, (root / "runs.jsonl").read_text().splitlines()))
    idx = {(x["actor"], x["e"], x["i"]): x for x in runs}
    assert len(runs) == len(idx) == 108
    measured = []
    for x in runs:
        mode, e, i = x["actor"], x["e"], x["i"]
        r = x["contract"]
        info = x["info"]
        base = idx["serial", e, i]["history"][-1]["end"]
        c = x["B"]["end"] - x["B"]["start"]
        ready = info["ready"] if info else 0
        old = x["old"]
        stale = old is not None and not x["hit"]
        measured.append(
            dict(
                epoch=e,
                index=i,
                actor=mode,
                slack=r["slack"],
                path=r["path"],
                a_deadline=r["da"],
                b_deadline=r["db"],
                budget=r["budget"],
                hits=int(x["hit"]),
                stale=int(stale),
                revoked=int(stale and old["path"] not in r["access"]),
                asked=int(info is not None),
                invalid=int(info is not None and not info["valid"]),
                request_s=info["elapsed_s"] if info else 0,
                ready_s=ready,
                possible=int(any(z["fit"] for z in x["marks"])),
                insert=int(x["insert"]),
                j=len(x["marks"]) if x["insert"] else 0,
                **score(
                    r, x["history"][-1]["end"], x["B"]["end"], base, c, x["insert"]
                ),
            )
        )
    save(root / "actual.csv", measured)
    totals = []
    for e in ["all", 0, 1, 2]:
        for m in D["actors"]:
            rows = [
                x
                for x in measured
                if x["actor"] == m and (e == "all" or x["epoch"] == e)
            ]
            totals.append(
                dict(
                    epoch=e,
                    actor=m,
                    stale=sum(x["stale"] for x in rows),
                    revoked=sum(x["revoked"] for x in rows),
                    **group(rows),
                )
            )
    save(root / "summary.csv", totals)
    replay = []
    for factor in D["factor"]:
        for mode in ["serial", "rule", "fresh", "reuse", "selective"]:
            cache = {}
            for x in runs:
                if x["actor"] != "serial":
                    continue
                e, i = x["e"], x["i"]
                r = x["contract"]
                hist = x["history"]
                t = hist[0]["end"]
                obs = idx["fresh", e, i]["info"]
                key = r["b"]
                hit = mode in ("reuse", "selective") and authorized(r, cache.get(key))
                ask = mode in ("fresh", "reuse", "selective") and not hit
                # Two bounds cannot improve at later A boundaries.
                if mode == "selective" and factor * r["c"] > min(
                    r["budget"], r["db"] - t
                ):
                    ask = False
                if ask and obs["valid"]:
                    cache[key] = obs["ticket"]
                approved = mode == "rule" or hit or (ask and obs["valid"])
                ready = (
                    t + (obs["ready"] - idx["fresh", e, i]["marks"][0]["t"])
                    if ask
                    else t
                )
                j = next(
                    (
                        j
                        for j, h in enumerate(hist[:-1], 1)
                        if approved
                        and h["end"] >= ready
                        and permits(r, j, h["end"], factor)
                    ),
                    0,
                )
                c = x["B"]["end"] - x["B"]["start"]
                base = hist[-1]["end"]
                a = base + c if j else base
                b = hist[j - 1]["end"] + c if j else x["B"]["end"]
                replay.append(
                    dict(
                        factor=factor,
                        actor=mode,
                        epoch=e,
                        index=i,
                        j=j,
                        asked=int(ask),
                        hits=int(hit),
                        request_s=obs["elapsed_s"] if ask else 0,
                        invalid=int(ask and not obs["valid"]),
                        insert=int(bool(j)),
                        **score(r, a, b, base, c, bool(j)),
                    )
                )
    save(root / "replay.csv", replay)
    groups = defaultdict(list)
    for x in replay:
        groups[x["factor"], x["actor"]].append(x)
    curves = [dict(factor=f, actor=m, **group(rows)) for (f, m), rows in groups.items()]
    save(root / "curves.csv", curves)
    frontier = []
    for risk in ["miss", "over"]:
        for cap in range(28):
            for m in ["rule", "fresh", "reuse", "selective"]:
                pool = [
                    x for x in curves if x["actor"] in (m, "serial") and x[risk] <= cap
                ]
                z = max(
                    pool,
                    key=lambda x: (
                        x["both"],
                        -x[risk],
                        -x["asked"],
                        -x["avg_jct_pair"],
                    ),
                )
                frontier.append(
                    {
                        "risk": risk,
                        "cap": cap,
                        "protocol": m,
                        "which": z["actor"],
                        "factor": z["factor"],
                        "both": z["both"],
                        "miss": z["miss"],
                        "over": z["over"],
                        "asked": z["asked"],
                    }
                )
    save(root / "frontier.csv", frontier)


if __name__ == "__main__":
    calc(Path(sys.argv[1]))
