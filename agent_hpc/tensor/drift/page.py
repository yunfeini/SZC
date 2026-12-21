import json
import sys
from pathlib import Path

from catalog import HERE, read

root = Path(sys.argv[1])
data = {
    name: read(root / f"{name}.csv")
    for name in ["summary", "latency", "factorial", "effects"]
}
(root / "explore.html").write_text(
    (HERE / "view.html")
    .read_text()
    .replace("__DATA__", json.dumps(data, separators=(",", ":")))
)
