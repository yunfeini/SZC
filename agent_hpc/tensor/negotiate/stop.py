"""Independent submitter-only veto after the same CPU planning, no replacement and no second barrier."""

import sys
from pathlib import Path

import numpy as np
from catalog import PREV, load
from check import decode, rank
from report import read, write


def run(root):
    public = np.array(
        [x["base"] for x in load(PREV / "catalog.json") if x["menu"] == 5][::3]
    )
    messages = {
        (int(z["trial"]), int(z["task"]), int(z["q"])): z
        for z in read(root / "messages.csv")
        if z["menu"] == "5"
    }
    output = []
    for mode in ["local", "fresh", "omit4"]:
        lines = (
            ((PREV if mode == "local" else root) / f"{mode}-128.txt")
            .read_text()
            .splitlines()
        )
        cached = {}
        for x in read(root / "runs" / f"{mode}-128.csv"):
            if (x["phase"], x["horizon"], x["rtt"], x["menu"]) != (
                "direct",
                "8",
                "0",
                "5",
            ):
                continue
            epoch, t = int(x["epoch"]), int(x["trial"])
            key = (mode, epoch, t, x["initial"])
            if key not in cached:
                v = np.fromstring(lines[epoch], sep=" ", dtype=int)
                e, n, r, k = v[:4]
                profiles, owners, slots, w = np.split(v[4:], (n, n + r, n + r + k))
                j = np.arange(k)
                bits = (1 << slots) * ((w[::2, None] <= j) & (j <= w[1::2, None]))
                graph = (public[profiles[owners], None] & bits) != 0
                paid = 0.0
                accepted = late = 0
                for u, q in decode(x["initial"]):
                    a = messages[t, profiles[u], q]
                    used = float(a["cpu"])
                    ids = owners == u
                    # A submitter checks only its own requests and the announced slots.
                    if (
                        used + float(a["cpu_est"]) <= 8
                        and ((bits[ids] & int(a["cpu_mask"])) != 0).any()
                    ):
                        accepted += 1
                        used += float(a["first"]) + float(a["tail"])
                        if used <= 8:
                            graph[ids] |= (bits[ids] & int(a["extra"])) != 0
                        else:
                            late += 1
                    paid += min(8, used)
                g = rank(graph) - int(x["base"])
                assert 0 <= g <= int(x["gain"]) and paid <= float(x["paid_s"]) + 1e-7
                cached[key] = {
                    "mode": mode,
                    "epoch": e,
                    "trial": t,
                    "initial": x["initial"],
                    "asks": accepted,
                    "late": late,
                    "gain": g,
                    "paid_s": round(paid, 9),
                }
            output.append(dict(solver=x["solver"], **cached[key]))
    assert len(output) == 9000
    write(root / "stop.csv", output)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
