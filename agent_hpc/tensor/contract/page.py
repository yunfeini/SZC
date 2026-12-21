import csv
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
data = {}
for k in ("summary", "effects", "roles", "movement", "witness", "pressure"):
    with (root / (k + ".csv")).open() as f:
        data[k] = list(csv.DictReader(f))
(root / "explore.html").write_text(
    Path(__file__)
    .with_name("view.html")
    .read_text()
    .replace("__DATA__", json.dumps(data, separators=(",", ":")))
)
