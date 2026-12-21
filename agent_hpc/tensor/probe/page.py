"""Offline inspection of the specific two-tenant counterexample and aggregate settings."""

import json
import sys
from pathlib import Path

from diagnostic import entries
from experiment import MB, Test, edges, graph, read, solve


def run(root):
    test = Test(root)
    w = read(root / "groups.jsonl")[18]
    # Reconstruct all four counterfactual menus regardless of whether the selected case succeeds again.
    views = []
    for mask in range(4):
        rows = []
        for j, k in enumerate(w["owner"]):
            n = w["tenants"][k]
            menu = test.menu(n, 5)
            if k in (0, 2) and mask & (1 if k == 0 else 2):
                plan, cost = test.open(n, 1023 if k == 0 else 3327, menu)
                if plan and cost <= 8:
                    menu.append(plan)
            rows.append(edges(menu, w["slots"], w["windows"][j]))
        picked = solve(rows)
        ok = sum(
            test.real[h]["seconds"] <= w["slots"][j][1]
            and test.real[h]["peak"] <= w["slots"][j][0] * MB
            for i, j, h in picked
        )
        views.append(
            {
                "mask": mask,
                "allowed": graph(rows),
                "picked": {j: i for i, j, h in picked},
                "done": ok,
            }
        )
    data = {
        "case": w,
        "views": views,
        "results": entries(root / "results.csv"),
        "real": entries(root / "witness/results.csv"),
        "groups": entries(root / "groups.csv"),
    }
    view = Path(__file__).with_name("view.html").read_text()
    (root / "explore.html").write_text(
        view.replace("/*DATA*/", json.dumps(data, separators=(",", ":")))
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
