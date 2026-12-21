import json
import sys
from pathlib import Path

from freeze import HERE, read

root = Path(sys.argv[1])
data = {k: read(root / (k + ".csv")) for k in ["summary", "effects"]}
data["runs"] = [
    [
        x[k]
        for k in (
            "source",
            "period",
            "rotation",
            "policy",
            "served",
            "paid",
            "registration",
            "retries",
            "expanded",
        )
    ]
    for x in read(root / "runs.csv")
    if x["policy"] in ["hint", "refresh", "refresh_step", "static8"]
    and x["ttl"] == ("0" if x["policy"] == "static8" else "-1")
]
data["stress"] = read(HERE / "stress/summary.csv")
data["stress_cases"] = [x for x in read(HERE / "stress/runs.csv") if x["offset"] == "0"]
(root / "explore.html").write_text(
    (HERE / "view.html")
    .read_text()
    .replace("__DATA__", json.dumps(data, separators=(",", ":")))
)
