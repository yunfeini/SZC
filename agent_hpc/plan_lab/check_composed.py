"""Check and re-execute the synthesized plans, without an inference server."""
from solvers import CASES, TOL, make, run
from experiment import RECIPE
from analyze import q, read, write
from pathlib import Path
import sys


def check(folder):
    results = read(folder/"q9build.jsonl")
    assert set(results)==set(CASES)
    rows = []
    for case,r in results.items():
        last = r["turns"][-1]
        recipe = last.get("recipe")
        ok = False
        if recipe:
            assert all(type(recipe[k])==type(v[0]) and recipe[k] in v for k,v in RECIPE.items())
        if r["checked"]:
            choice = recipe["solver"] + ("_jacobi" if recipe["preconditioner"]=="jacobi" else "")
            assert choice == r["choice"] == r["checked"]["choice"]
            replay = run(make(case),choice,recipe=recipe)
            for k in ("status","products","rel"):
                assert replay[k] == r['checked'][k], (case,k,replay[k],r['checked'][k])
            assert replay['products'] <= r["spec"]["max_matvec"]
            ok = replay["status"]=="pass"
            if ok:
                assert replay["rel"] <= TOL
        ref = r["start_skew_s"]+r["ref_s"]
        assert r["ref_rel"]<=TOL and r["qualified"]==ok
        assert r["live"]==(ok and ref>r["generation_s"])
        assert r["won"]==(ok and ref>r["finish_s"])
        rows.append(dict(grid=case[0], family=case[1], **{k:(recipe or {}).get(k) for k in RECIPE},
            pilot=r["pilot"] and r["pilot"]["choice"], tokens=sum(t["tokens"] for t in r["turns"]),
            generation_s=r["generation_s"], primary_end_s=ref, finish_s=r["finish_s"],
            products=r["checked"] and r["checked"]["products"], cap=r["spec"]["max_matvec"],
            status=r["checked"]["status"] if r["checked"] else last["finish"],
            valid=int(ok),live=int(r["live"]),won=int(r["won"]),remaining_s=r["lifetime_s"]))
    write(folder/"sessions.csv",rows)
    print("p50, nearest-rank p95",q(r["generation_s"] for r in rows), q([r["generation_s"] for r in rows],.95))
    print("valid, live, won", [sum(r[k] for r in rows) for k in ("valid","live","won")])
    print("median remaining",q(r["remaining_s"] for r in rows if r["valid"]))


if __name__=="__main__":
    check(Path(sys.argv[1]))
