import json
import sys
from pathlib import Path

from catalog import load, read

root = Path(sys.argv[1])
data = {
    k: read(root / (k + ".csv"))
    for k in ["summary", "effects", "joint", "paths", "coverage", "pairs"]
}
data["cases"] = load(root / "cases.json")
html = Path(__file__).with_name("view.html").read_text()
(root / "explore.html").write_text(
    html.replace("__DATA__", json.dumps(data, separators=(",", ":")))
)
