"""Validate the race logs and export one row per session and policy."""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median

from solvers import CASES, PLANS, TOL


def read(path):
    cases = {}
    for line in path.read_text().splitlines():
        d = json.loads(line)
        k = (d['spec']['grid'],d['spec']['family'])
        assert k not in cases and k in CASES
        cases[k] = d
    return cases


def write(path, rows):
    with path.open("w", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=rows[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def q(values, quantile=.5):
    v = sorted(values)
    if not v:
        return None
    x = median(v) if quantile == .5 else v[math.ceil(len(v)*quantile)-1]
    return round(x,7)


def analyze(folder):
    menu = read(folder/"menu.jsonl")
    assert set(menu) == set(CASES)
    runs = {p.stem: read(p) for p in sorted(folder.glob("*.jsonl")) if p.stem!="menu"}
    availability = {}
    for case, row in menu.items():
        assert [p['choice'] for p in row['plans']] == PLANS
        for p in row['plans']:
            assert p["products"] <= row["spec"]["max_matvec"]
            if p["status"] == "pass":
                assert p["rel"] <= TOL
        availability[case] = {p["choice"] for p in row["plans"] if p["status"]=="pass"}
    summary, sessions = [], []
    for mode, results in runs.items():
        assert set(results) == set(menu)
        rows = []
        for (n,f), r in results.items():
            assert r['mode']==mode and r['spec']==menu[n,f]['spec']
            assert 0 <= r['ref_rel'] <= TOL
            turns, full, pilot = r['turns'], r['checked'], r['pilot']
            choice = r['choice']
            qualified = choice in availability[n,f]
            first_ok = bool(pilot and pilot["choice"] in availability[n,f])
            assert qualified == r['qualified'] == bool(full and full['status']=="pass")
            if full:
                assert full["choice"] == choice and full["products"] <= r["spec"]["max_matvec"]
            if qualified:
                assert full["rel"] <= TOL
            primary_end = r['start_skew_s'] + r['ref_s']
            lag = primary_end - r["generation_s"]
            assert (qualified and lag > 0) == r["live"]
            assert (qualified and primary_end > r["finish_s"]) == r["won"]
            if qualified:
                assert math.isclose(max(0.,lag),r["lifetime_s"],abs_tol=1e-7)
            total = lambda key: sum(t[key] for t in turns)
            status = full["status"] if full else ("decline" if choice=="decline" else
                      "token_limit" if turns[-1]["finish"]=="length" else "format_error")
            rows.append(dict(mode=mode, grid=n, family=f, available=int(bool(availability[n,f])),
                feasible_count=len(availability[n,f]), pilot=pilot and pilot["choice"],
                first_would_pass=int(first_ok) if pilot else None,
                choice=choice, status=status, calls=len(turns), prompt_tokens=total("prompt_tokens"),
                generated_tokens=total("tokens"), server_s=total("server_s"), load_s=total("load_s"),
                prefill_s=total("prefill_s"), decode_s=total("decode_s"),
                pilot_cpu_s=pilot["cpu_s"] if pilot else 0, pilot_s=pilot["wall_s"] if pilot else 0,
                gen_s=r["generation_s"], run_s=full and full["wall_s"], finish_s=r["finish_s"],
                primary_end_s=primary_end, relative_residual=full and full["rel"],
                start_skew_s=r["start_skew_s"], qualified=int(qualified),
                remaining_s=r["lifetime_s"], live=int(r["live"]), won=int(r["won"])))
        sessions.extend(rows)
        valid = [s for s in rows if s["qualified"]]
        metrics = dict(mode=mode, n=len(rows), feasible=sum(s['available'] for s in rows),
            submitted=sum(s['choice'] in PLANS for s in rows), valid=len(valid),
            live=sum(s['live'] for s in rows), won=sum(s['won'] for s in rows),
            changed=sum(bool(s['pilot']) and s['choice'] in PLANS and s['choice']!=s['pilot'] for s in rows),
            recovered=sum(s['first_would_pass']==0 and s['qualified'] for s in rows),
            lost=sum(s['first_would_pass']==1 and not s['qualified'] for s in rows),
            token_limit=sum(s["status"]=="token_limit" for s in rows),
            gen_p50_s=q(s['gen_s'] for s in rows), gen_p95_s=q([s['gen_s'] for s in rows],.95),
            tokens_p50=q(s['generated_tokens'] for s in rows), inference_sum_s=round(sum(
                s['prefill_s']+s['decode_s'] for s in rows),5),
            pilot_cpu_sum_s=round(sum(s["pilot_cpu_s"] for s in rows),5),
            remaining_p50_s=q(s['remaining_s'] for s in valid),
            live_after_250ms=sum(s['remaining_s']>.25 for s in valid),
            live_after_1s=sum(s['remaining_s']>1 for s in valid),
            won_after_250ms=sum(s['finish_s']+.25 < s['primary_end_s'] for s in valid),
            won_after_1s=sum(s['finish_s']+1 < s['primary_end_s'] for s in valid))
        print(metrics)
        summary.append(metrics)
    write(folder/"sessions.csv", sessions)
    write(folder/"summary.csv", summary)
    # Replace measured competitor finish times with one common, paired clock.
    # This is sensitivity analysis, and does not emulate alternate interference.
    common = {c:median(r[c]["start_skew_s"]+r[c]["ref_s"] for r in runs.values()) for c in CASES}
    sensitivity = []
    for mode in runs:
        for delay in (0.,.1,.25,.5,1.,2.):
            good = [s for s in sessions if s["mode"]==mode and s["qualified"]]
            remain = [common[s["grid"],s["family"]] - s["gen_s"] for s in good]
            sensitivity.append(dict(mode=mode,delay_s=delay,n=len(CASES),valid=len(good),
                paired_live=sum(v>delay for v in remain),
                paired_won=sum(s["finish_s"]+delay<common[s["grid"],s["family"]] for s in good)))
    write(folder/"replay.csv",sensitivity)
    print("Feasible actions by case", {k:sorted(v) for k,v in availability.items()})
    print("Max absolute skew (s)",max(abs(s["start_skew_s"]) for s in sessions))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    analyze(parser.parse_args().folder)
