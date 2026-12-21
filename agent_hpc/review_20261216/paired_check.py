"""Paired CPU ablation on frozen, user-side solver proposals. No model calls."""
import argparse
import csv
import json
import random
import sys
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
LAB = HERE.parent / "plan_lab"
sys.path.insert(0, str(LAB))
from solvers import CASES, TOL, make, run


def load(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    indexed = {(r["spec"]["grid"], r["spec"]["family"]):r for r in rows}
    assert len(indexed) == len(rows) and set(indexed) == set(CASES)
    return indexed


def check():
    menus = load(LAB / "pilot01/menu.jsonl")
    models = load(LAB / "compose01/q9build.jsonl")
    rows = []
    cases = CASES.copy()
    random.Random(20261216).shuffle(cases)
    for case in cases:
        data = make(case)
        source = models[case]
        assert data[2] == source["spec"] == menus[case]["spec"]
        recipe = source["turns"][-1]["recipe"]
        # Post-hoc cached policy reproducing the final algorithm and preconditioner.
        choice = "cg_jacobi" if data[2]["spd"] else "gmres_jacobi"
        assert source["choice"] == choice
        assert recipe["sweeps"] == 12
        assert recipe["solver"] != "gmres" or recipe["restart"] == 20
        menu = {p["choice"]:p for p in menus[case]["plans"]}
        for rep in range(4):
            order = ["generated", "cached"]
            if rep % 2:
                order.reverse()
            for position, label in enumerate(order):
                params = recipe if label == "generated" else dict(recipe, sweeps=0)
                result = run(data, choice, recipe=params)
                archived = source["checked"] if label == "generated" else menu[choice]
                assert result["products"] == archived["products"]
                assert result["status"] == archived["status"]
                assert result["products"] <= data[2]["max_matvec"]
                if result["status"] == "pass":
                    assert result["rel"] <= TOL
                rows.append(dict(grid=case[0],family=case[1],rep=rep,position=position,
                                 policy=label,sweeps=params["sweeps"],**result))
        print(case, choice, flush=True)
    return rows


def summarize(rows):
    out = []
    for n,f in CASES:
        group = [r for r in rows if r["grid"] == n and r["family"] == f]
        s = dict(grid=n, family=f, choice=group[0]["choice"])
        for label in ("generated", "cached"):
            part = [r for r in group if r["policy"] == label]
            assert len(part) == 4 and sum(r['position'] for r in part) == 2
            assert len({(r["products"], r["status"]) for r in part}) == 1
            s[label+"_valid"] = int(part[0]["status"]=="pass")
            s[label+"_products"] = part[0]["products"]
            s[label+"_wall_p50_s"] = median(r["wall_s"] for r in part)
            s[label+"_cpu_p50_s"] = median(r["cpu_s"] for r in part)
        out.append(s)
    return out


def write(path, rows):
    with path.open("w", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    folder = parser.parse_args().out
    folder.mkdir(parents=True, exist_ok=False)
    raw = check()
    results = summarize(raw)
    write(folder/"pairs.csv",raw)
    write(folder/"by_case.csv",results)
    for name in ("generated","cached"):
        good = [s for s in results if s[name+"_valid"]]
        print(name,"passed",len(good),"products on passes",sum(s[name+"_products"] for s in good))
