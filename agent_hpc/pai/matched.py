"""Hold the queue fixed to test whether A's reply changes B's input, plan and admissions."""

import json
import sys
from pathlib import Path

from negotiate import reorder


def run(source, out, ranks):
    with open(out, "w") as f:
        for row in Path(source).read_text().splitlines():
            x = json.loads(row)
            for rank in ranks:
                strategies = {
                    m: reorder(x["queue"], x["capacity"], rank + "_" + m)[1]
                    for m in ("parallel", "adaptive", "menu")
                }
                p, a, c = strategies.values()
                rec = {
                    "t": x["t"],
                    "rank": rank,
                    "status": p["status"],
                    "strategies": strategies,
                }
                if p["status"] == "ok":
                    assert (
                        p["pair"] == a["pair"] == c["pair"]
                        and p["reply_a"] == a["reply_a"]
                    )
                    assert len(c["selected"]) >= max(
                        len(a["selected"]), len(p["selected"])
                    )
                    rec.update(
                        changed_request=p["query_b"] != a["query_b"],
                        changed_reply=p["reply_b"] != a["reply_b"],
                        changed_selected=set(p["selected"]) != set(a["selected"]),
                        launches=[len(y["selected"]) for y in strategies.values()],
                    )
                print(x["t"], rank, rec.get("launches"), flush=True)
                print(json.dumps(rec, separators=(",", ":")), file=f, flush=True)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], sys.argv[3:])
