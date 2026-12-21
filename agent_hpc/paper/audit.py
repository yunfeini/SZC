"""Read-only audit of archived matched rounds and the current placement objective."""

import csv
import io
import json
import sys
from collections import Counter
from itertools import groupby, permutations, product
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent / "experiments"
sys.path.insert(0, str(EXP))
from protocol import ARMS, Offer, score, select

KEY = ("a", "b", "rep", "cluster", "tenant", "menu", "opening", "window")


def observed(folder):
    out = Counter()
    with (folder / "rounds.csv").open() as f, (folder / "events.jsonl").open() as log:

        def blocks():
            for row, event in zip(csv.DictReader(f), map(json.loads, log), strict=True):
                assert int(row["id"]) == event["id"]
                yield tuple(row[k] for k in KEY), row, event["events"]

        for _, batch in groupby(blocks(), key=lambda x: x[0]):
            arms = {r["arm"]: (r, events) for _, r, events in batch}
            assert tuple(arms) == ARMS
            r, events = arms["11"]
            mask, masked_events = arms["masked"]
            assert events[0] == masked_events[0]
            out["blocks"] += 1
            out["first_" + events[0]["status"]] += 1
            out["both_ask_b"] += int(len(events) == len(masked_events) == 2)
            out["different_b_target"] += int(r["direction"] != mask["direction"])
            out["new_b_used"] += int(r["used_new_b"])
            out["new_b_cpu_used"] += int(r["used_new_b"]) * (r["b_lane"] == "cpu")
            for tag in ("01", "masked", "anticipate_gpu", "all_known"):
                d = int(r["delivered"]) - int(arms[tag][0]["delivered"])
                out[tag + "_wins"] += int(d > 0)
                out[tag + "_losses"] += int(d < 0)
    return dict(out)


def counterfactuals(folder):
    """Hold service priors fixed. Only vary menu exposure, not actual trial outcomes."""
    cfg = json.loads((folder / "config.json").read_text())
    prior = json.loads((folder / "probes/prior.json").read_text())
    for (a, b), window, menu in product(
        permutations(cfg["cases"], 2), cfg["service_s"], cfg["trial_menus"]
    ):

        def offer(case, lane, mode="published"):
            return Offer(case, lane, mode, f"{case}/{lane}/{mode}", "offered", 0.0)

        bs = [offer(b, "cpu")]
        if menu == "both":
            bs.append(offer(b, "gpu"))
        row = {"a": a, "b": b, "window_s": window, "menu": menu}
        for state in ("absent", "present"):
            aa = [offer(a, "cpu")]
            if state == "present":
                aa.append(offer(a, "gpu", "additional"))
            values = {}
            for action in ("stop", "cpu", "gpu"):
                bb = bs if action == "stop" else bs + [offer(b, action, "additional")]
                choice = select([aa, bb], prior, window)
                values[action] = score(*choice, prior, window)
                row[f"{state}_{action}"] = values[action][0]
            assert values["cpu"] == values["stop"] and values["gpu"] >= values["stop"]
            if menu == "both":
                assert values["gpu"] == values["stop"]
            row[state + "_better_score"] = int(values["gpu"] > values["stop"])
            row[state + "_more_deliveries"] = int(values["gpu"][0] > values["stop"][0])
        yield row


def emit(path, content):
    if "--check" in sys.argv:
        assert path.read_text() == content, path
    else:
        path.write_text(content)


def main():
    root = EXP / "evidence"
    results = {k: observed(root / k) for k in ("smoke", "cross")}
    records = list(counterfactuals(root / "cross"))
    assert len(records) == 300
    # Earliest finish of both calls under each visible menu. No replay clock used here.
    prior = json.loads((root / "cross/probes/prior.json").read_text())
    assert all(t["cpu"] < t["gpu"] for t in prior.values())
    intervals = []
    for a, b in permutations(prior, 2):
        x, y = prior[a], prior[b]
        base = x["cpu"] + y["cpu"]
        a_only = min(base, max(x["gpu"], y["cpu"]))
        b_only = min(base, max(x["cpu"], y["gpu"]))
        both = min(a_only, b_only)
        intervals.append(
            {
                "a": a,
                "b": b,
                "cpu_s": base,
                "add_a_gpu_s": a_only,
                "add_b_gpu_s": b_only,
                "both_s": both,
                "gain_s": base - both,
                "b_saves_if_no_a_gpu": base - b_only,
                "b_saves_if_a_gpu": a_only - both,
            }
        )
    buf = io.StringIO()
    w = csv.DictWriter(buf, list(intervals[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(intervals)
    emit(HERE / "intervals.csv", buf.getvalue())
    assert all(
        len({v for k, v in r.items() if k.endswith(("_stop", "_gpu", "_cpu"))}) == 1
        for r in records
    )
    results["prior_intervals"] = {
        "ordered_pairs": len(intervals),
        "can_finish_earlier": sum(r["gain_s"] > 0 for r in intervals),
        "max_time_saved_s": max(r["gain_s"] for r in intervals),
        "b_gain_changes": sum(
            r["b_saves_if_no_a_gpu"] != r["b_saves_if_a_gpu"] for r in intervals
        ),
    }
    assert results["prior_intervals"]["can_finish_earlier"] == 28
    assert results["prior_intervals"]["b_gain_changes"] == 0
    cfg = json.loads((root / "cross/config.json").read_text())
    assert len(cfg["service_s"]) == 5
    payload = json.dumps(
        {"data": intervals, "prior": prior, "windows": cfg["service_s"]}
    )
    emit(
        HERE / "figure.html",
        (HERE / "figure.tpl").read_text().replace("__DATA__", payload),
    )
    stats = {}
    for key in ("better_score", "more_deliveries"):
        stats[key] = dict(
            Counter(
                f"{r['absent_' + key]}->{r['present_' + key]}"
                for r in records
                if r["menu"] == "cpu"
            )
        )
    results["hypothetical_menu_exposure"] = stats
    buf = io.StringIO()
    w = csv.DictWriter(buf, list(records[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(records)
    emit(HERE / "menu.csv", buf.getvalue())
    emit(HERE / "audit.json", json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
