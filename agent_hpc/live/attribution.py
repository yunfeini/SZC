"""Separate the effect of a changed request from execution variation within one request."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from correction import best
from event_queue import csvrows, read
from results import save


def audit(root):
    ref = root / "refined"
    calls = read(ref / "calls.jsonl")
    anchors = read(ref / "a.jsonl")
    by = {(r["session"], r["b"], r["arm"]): r for r in read(ref / "actions.jsonl")}
    labels = {}
    for p in csvrows(ref / "pairs.csv"):
        i, b = int(p["session"]), p["b"]
        x, y = (by[i, b, k] for k in ["live", "masked"])
        a = anchors[i]
        same = calls[x["hpc_seq"] - 1]["hash"] == calls[y["hpc_seq"] - 1]["hash"]
        assert same == (not a["released"])
        labels[i, b] = (
            "unchanged" if same else "changed",
            "flip" if p["flipped"] == "1" else "same",
            int(p["both_correct"]),
        )
    assert len(labels) == 60
    output = []
    for case, path in [
        ("first", ref / "replay.csv"),
        ("with_retry", root / "verified.csv"),
    ]:
        blocks = defaultdict(dict)
        for r in csvrows(path):
            if r["arm"] in ("live", "masked"):
                blocks[int(r["session"]), r["b"], r["opening"], r["window"]][
                    r["arm"]
                ] = r
        assert len(blocks) == 1800
        for label, num in sorted(Counter(labels.values()).items()):
            data = [v for k, v in blocks.items() if labels[k[:2]] == label]
            assert len(data) == 30 * num
            changes = [
                int(v["live"]["delivered"]) - int(v["masked"]["delivered"])
                for v in data
            ]
            output.append(
                {
                    "stage": case,
                    "observation": label[0],
                    "action": label[1],
                    "both_correct": label[2],
                    "pairs": num,
                    "blocks": len(data),
                    "wins": changes.count(1) + changes.count(2),
                    "losses": changes.count(-1) + changes.count(-2),
                    "net": sum(changes),
                }
            )
    save(root / "attribution.csv", output)
    b = [r for r in calls if r["role"] == "B"]
    stats = {
        "pilot_target": dict(Counter(best(x) for x in b)),
        "pilot_policy_agree": sum(
            (x["answer"] or {}).get("recipe") == best(x) for x in b
        ),
        "distinct_b": len({x["hash"] for x in b}),
        "median_gpu_probes_s": median(
            sum(k["seconds"] for k in x["gpu_pilots"])
            for x in by.values()
            if "gpu_pilots" in x
        ),
        "first_model_s": sum(x["elapsed_s"] for x in calls),
    }
    for arm in ["live", "masked"]:
        z = [r for r in by.values() if r["arm"] == arm]
        stats[arm] = {}
        for t in json.loads((ref / "config.json").read_text())["opening_s"]:
            sent = [
                x
                for x in z
                if x["requested"]
                and anchors[x["session"]]["elapsed_s"]
                + calls[x["hpc_seq"] - 1]["elapsed_s"]
                < t
            ]
            stats[arm][t] = {
                "sent": len(sent),
                "ready": sum(
                    x["offered"]
                    and anchors[x["session"]]["elapsed_s"] + x["decision_s"] + 0.001
                    <= t
                    for x in sent
                ),
            }
    (root / "latency.json").write_text(json.dumps(stats, indent=2) + "\n")


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
