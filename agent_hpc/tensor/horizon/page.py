import csv
import json
import sys
from collections import Counter
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    with (root / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))


data = {k: read(k) for k in ("summary", "effects", "baseline", "witness")}
bins = Counter(
    (x["source"], x["policy"], x["restricted"], int(x["served"]))
    for x in read("blocks")
    if x["contrast"] == "interaction"
)
data["hist"] = [
    {"source": s, "policy": p, "restricted": r, "value": v, "count": n}
    for (s, p, r, v), n in sorted(bins.items())
]
(root / "explore.html").write_text(
    Path(__file__)
    .with_name("view.html")
    .read_text()
    .replace("__DATA__", json.dumps(data, separators=(",", ":")))
)
