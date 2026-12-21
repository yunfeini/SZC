"""Check measured scalars, frozen profiles, call order and all commits with no GPU or model calls."""

import hashlib
import json
import random
import sys
from collections import defaultdict
from itertools import pairwise, product
from pathlib import Path
from statistics import median

from online import B_PROMPT, CFG, H_PROMPT, MID, b_request, h_request, jobs
from setup_lab import CAP, ROOT, C, tree

from kernel import Task, cfg, read
from plan import options, rule


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def loadj(f):
    return json.loads(f.read_text())


class Audit:
    def __init__(self, root):
        self.root = root
        self.items = loadj(root / "frozen.json")
        self.sig = sha(root / "frozen.json")
        self.tasks = {n: Task(n, False) for n in C["A"] + C["B"]}
        self.profiles = {}
        self.calls = 0
        self.solved = 0

    def scalar(self, name, x):
        t = self.tasks[name]
        value = complex(x["real"], x["imag"])
        err = abs(value - t.check) / abs(t.check)
        assert x["relative"] == err and x["ok"] == (err <= cfg["rtol"][t.dtype])
        assert 0 <= x["start"] < x["end"]
        self.solved += 1

    def frozen(self):
        assert C == loadj(self.root / "design.json")
        assert sha(ROOT / "config.json") == loadj(self.root / "env.json")["config_sha"]
        assert len(self.items) == len(C["A"]) * len(C["B"])
        rows = defaultdict(list)
        for r in read(self.root / "profile.jsonl"):
            t = self.tasks[r["case"]]
            assert complex(*r["ref"]) == t.check and r["ok"] and r["dtype"] == t.dtype
            assert (
                r["rel"]
                == abs(complex(*r["value"]) - t.check) / abs(t.check)
                <= cfg["rtol"][t.dtype]
            )
            assert r["seconds"] > 0 and 0 < r["peak"] <= CAP
            rows[r["hash"]].append(r)
        for key, group in rows.items():
            assert [x["seq"] for x in group] == list(range(C["reps"] + 1))
            t = self.tasks[group[0]["case"]]
            p = t.describe(group[0]["root"], tree(t, group[0]))
            assert all(
                all(x[k] == v for k, v in p.items()) and x["case"] == t.name
                for x in group
            )
            self.profiles[key] = dict(
                case=t.name,
                **p,
                peak=max(r["peak"] for r in group[1:]),
                seconds=median(r["seconds"] for r in group[1:]),
            )
        for row, (b, a) in zip(self.items, product(C["B"], C["A"]), strict=True):
            assert (row["a"], row["b"]) == (a, b)
            for k in ("ap", "direct", "compact"):
                assert row[k] == self.profiles[row[k]["hash"]]
            assert (
                row["ap"]["case"] == a
                and row["ap"]["slices"] == 1
                and row["ap"]["root"] == "size"
            )
            pool = self.private(b)
            assert pool[0] == row["direct"]
            space = CAP - row["ap"]["peak"]
            p = options(self.tasks[b], space)
            assert row["private"] == p and row["search_s"] >= 0
            if p:
                pool.append(self.profiles[p[rule(p)]["hash"]])
            assert (
                min((x for x in pool if x["peak"] <= space), key=lambda x: x["seconds"])
                == row["compact"]
            )
        print(
            "Checked isolated profiles and private candidates:", len(rows), flush=True
        )

    def private(self, b):
        return sorted(
            [x for x in self.profiles.values() if x["case"] == b and x["slices"] == 1],
            key=lambda x: (x["seconds"], x["root"]),
        )

    def measurement(self, x, n):
        r = self.items[x["index"]]
        h = x["history"]
        assert len(h) == n and self.sig == x["inputs"] and x["peak"] > 0
        for z in h:
            self.scalar(r["a"], z)
        self.scalar(r["b"], x["B"])
        assert x["B"]["end"] == x["b_end"] and h[-1]["end"] == x["a_end"]
        assert x["ok"] == (all(v["ok"] for v in h + [x["B"]]) and x["peak"] <= CAP)
        assert all(l["end"] <= m["start"] for l, m in pairwise(h))

    def trials(self):
        modes = []
        for s in C["seeds"]:
            rng = random.Random(s)
            idx = list(range(len(self.items)))
            rng.shuffle(idx)
            for i in idx:
                actions = C["modes"].copy()
                rng.shuffle(actions)
                modes.extend((i, s, m) for m in actions)
        rows = read(self.root / "trials.jsonl")
        for x, (i, seed, m) in zip(rows, modes, strict=True):
            assert (
                (x["index"], x["seed"], x["mode"]) == (i, seed, m)
                and x["requested"] == m
                and x["count"] == C["batch"]
            )
            self.measurement(x, C["batch"])
            h = x["history"]
            b = x["B"]
            assert b["start"] >= h[0]["end"]
            if m == "serial":
                assert b["start"] >= x["a_end"]
            elif m == "gap":
                assert b["end"] <= h[1]["start"]
            assert x["overlap"] == (
                b["start"] < x["a_end"] and b["end"] > h[1]["start"]
            )
        print(
            "Checked action runs:",
            len(rows),
            "actual overlaps",
            sum(r["overlap"] for r in rows),
            flush=True,
        )

    def http(self, x, role, obs, prompt):
        req = x["request"]
        assert x["obs"] == obs and x["role"] == role and req["model"] == cfg["model"]
        assert req["messages"] == [
            {"role": "user", "content": prompt + "\n" + json.dumps(obs, sort_keys=True)}
        ]
        assert (
            hashlib.sha256(json.dumps(req, sort_keys=True).encode()).hexdigest()
            == x["hash"]
        )
        assert x["received"] >= x["sent"] + x["elapsed_s"] - 1e-6 and x["elapsed_s"] > 0
        if x["answer"] is not None:
            assert x["done"] == "stop" and json.loads(x["raw"]) == x["answer"]
            assert x["output_tokens"] > 0 and x["input_tokens"] > 0
        self.calls += 1

    def online(self, mid=False):
        self.calls = 0
        out = self.root / ("middle" if mid else "online")
        resident = loadj(out / "resident.json")["models"]
        assert (
            len(resident) == 1
            and resident[0]["name"] == cfg["model"]
            and resident[0]["size_vram"] > 0
        )
        assert (
            resident[0]["digest"]
            == loadj(self.root / "online" / "resident.json")["models"][0]["digest"]
        )
        assert loadj(out / "config.json") == (MID if mid else CFG)
        menus = loadj(out / "menus.json")
        for b, menu in menus.items():
            assert menu == [
                {"root": x["root"], "seconds": x["seconds"]} for x in self.private(b)
            ]
        for x, (i, n, m) in zip(read(out / "runs.jsonl"), jobs(mid), strict=True):
            assert (x["index"], x["n"], x["actor"]) == (i, n, m)
            self.measurement(x, n)
            r = self.items[i]
            h = x["history"]
            t = r["ap"]["seconds"]

            def limits(j, at, t=t, n=n):
                return (
                    n * t * (1 + CFG["A_slack"]) - at - (n - j) * t,
                    n * t * CFG["B_fraction"] - at,
                )

            info = x["info"]
            if m in ("one", "model"):
                assert len(info["calls"]) == (1 if m == "one" else 2)
                first = info["calls"][0]
                first_limit = min(limits(1, x["marks"][0]["t"]))
                self.http(first, "B", b_request(menus[r["b"]], first_limit), B_PROMPT)
                assert (
                    x["marks"][0]["t"]
                    <= first["sent"]
                    <= first["received"]
                    <= info["ready"]
                )
                b_pick = (first["answer"] or {}).get("path")
                offer = next((p for p in menus[r["b"]] if p["root"] == b_pick), None)
                assert info["b_valid"] == (
                    b_pick
                    == (
                        r["direct"]["root"]
                        if r["direct"]["seconds"] <= first_limit
                        else "decline"
                    )
                )
                if m == "one":
                    assert info["authorize"] == (info["b_valid"] and offer is not None)
                else:
                    second = info["calls"][1]
                    assert (
                        first["received"]
                        <= info["stamp"]
                        <= second["sent"]
                        < second["received"]
                        <= info["ready"]
                    )
                    assert (
                        1 <= info["completed"] <= n
                        and h[info["completed"] - 1]["end"] <= info["stamp"]
                    )
                    left = limits(info["completed"], info["stamp"])
                    self.http(second, "HPC", h_request(offer, left), H_PROMPT)
                    grant = offer is not None and offer["seconds"] <= min(left)
                    assert info["h_valid"] == (
                        (second["answer"] or {}).get("action")
                        == ("authorize" if grant else "serial")
                    )
                    assert info["authorize"] == (
                        info["b_valid"] and info["h_valid"] and grant
                    )
            else:
                assert info is None
            used = False
            for j, z in enumerate(x["marks"], 1):
                assert (
                    j == z["i"]
                    and not used
                    and h[j - 1]["end"] <= z["t"] <= h[j]["start"]
                )
                assert tuple(z["margin"]) == limits(j, z["t"]) and z["feasible"] == (
                    r["direct"]["seconds"] <= min(z["margin"])
                )
                if z["ready"]:
                    assert info is not None and info["ready"] <= h[j]["start"]
                    if z["used"]:
                        assert info["ready"] <= x["B"]["start"]
                if j > 1 and x["marks"][j - 2]["ready"]:
                    assert z["ready"]
                used = m == "gap" or (
                    z["feasible"]
                    and (m == "gate" or (z["ready"] and info["authorize"]))
                )
                assert z["used"] == used
                if used:
                    assert z["t"] <= x["B"]["start"] and x["B"]["end"] <= h[j]["start"]
            assert used == (x["why"] == "insert")
            if not used:
                assert x["B"]["start"] >= x["a_end"]
                assert len(x["marks"]) == (0 if m == "serial" else n - 1)
                reason = (
                    "serial"
                    if m == "serial"
                    else "insufficient"
                    if m == "gate"
                    else "expired"
                    if not x["marks"][-1]["ready"]
                    else "recheck"
                    if info["authorize"]
                    else "rejected"
                )
                assert x["why"] == reason
        assert (
            sum(
                "POST" in l and '"/api/chat"' in l
                for l in (out / "ollama.log").read_text().splitlines()
            )
            == self.calls + 1
        )
        print(
            "Online contracts, live requests and protected commits verified",
            self.calls,
            flush=True,
        )


if __name__ == "__main__":
    v = Audit(Path(sys.argv[1]))
    v.frozen()
    v.trials()
    if "--first" not in sys.argv:
        v.online()
        if "--initial" not in sys.argv:
            v.online(True)
    print("Verified original numerical outputs", v.solved)
