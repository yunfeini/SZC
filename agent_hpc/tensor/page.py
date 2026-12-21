"""Write a self-contained local view of the observed paired measurements."""

import csv
import json
import sys
from pathlib import Path


def build(out):
    with (out / "delivery.csv").open() as f:
        records = list(csv.DictReader(f))
    with (out / "admission.csv").open() as f:
        labels = {
            (x["case"], x["scenario"], x["actor"] + "_" + x["signal"]): x
            for x in csv.DictReader(f)
        }
    index = {}
    for r in records:
        label = labels.get((r["case"], r["A"], r["method"]), {})
        if not label and r["method"] not in (
            "work1",
            "size1",
            "size2",
            "size4",
            "size8",
        ):
            continue
        item = index.setdefault(r["case"], {}).setdefault(r["A"], {})
        item[r["method"]] = {
            "fit": int(r["fit"]),
            "ok": int(r["correct"]),
            "quota": float(r["contract_mib"]),
            "mib": float(r["peak_mib"]),
            "s": float(r["total_s"]),
            "plan": float(r["plan_s"]),
            "cuts": int(r["slices"]),
            "id": r["hash"][:10],
            "choice": label.get("choice", ""),
        }
    html = (
        Path("view.html.in")
        .read_text()
        .replace(
            "__EVIDENCE__", json.dumps(index, sort_keys=True).replace("</", "<\\/")
        )
    )
    with (out / "concurrent.csv").open() as f:
        rows = list(csv.DictReader(f))
    html = html.replace("__CONCURRENT__", json.dumps(rows, sort_keys=True))
    (out / "explore.html").write_text(html)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
