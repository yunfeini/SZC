"""Generate a standalone explorer. Only browser-visible, aggregated data are embedded."""

import json
import sys
from pathlib import Path

from report import read


def build(root):
    rows = []
    keys = [
        "n",
        "menu",
        "base",
        "raw_quota_pairs",
        "any_pair",
        "strict",
        "joint_strict_hit",
        "joint_comp",
        "second_helps",
        "best2",
        "local_gain",
        "separate_gain",
        "greedy_gain",
        "joint_gain",
        "greedy_wins",
        "greedy_losses",
        "joint_asks",
        "greedy_asks",
        "bounded_median_ms",
        "fast_greedy_median_ms",
        "bounded_p95_ms",
        "avg_examined",
        "avg_bounded_tests",
        "density",
    ]
    for a, c in zip(read(root / "summary.csv"), read(root / "clock.csv"), strict=True):
        assert all(a[k] == c[k] for k in ["n", "menu", "mode"])
        rows.append(
            dict(
                mode=a["mode"],
                one=int(c["single"]),
                **{k: json.loads(a[k]) for k in keys},
            )
        )
    page = Path(__file__).with_name("view.html").read_text()
    w = json.loads((root / "witness.json").read_text())
    panel = read(root / "panel/summary.csv")[0]
    for k, v in [("ROWS", rows), ("WITNESS", w), ("PANEL", panel)]:
        page = page.replace(
            "__" + k + "__", json.dumps(v, ensure_ascii=False, separators=(",", ":"))
        )
    (root / "explore.html").write_text(page)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
