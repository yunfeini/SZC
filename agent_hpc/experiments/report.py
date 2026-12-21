"""Validate lineage, outcomes and matched denominators before reporting contrasts."""

import csv
import io
import itertools
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

from protocol import ARMS, CELLS
from replay import read

KEY = ("a", "b", "rep", "cluster", "tenant", "menu", "opening", "window")


def rows(path):
    with path.open() as f:
        yield from csv.DictReader(f)


def write(path, values, check):
    if not isinstance(values, str):
        buf = io.StringIO()
        w = csv.DictWriter(buf, list(values[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(values)
        values = buf.getvalue()
    if check:
        assert path.read_text() == values, path
    else:
        path.write_text(values)


def verify_probes(root, cfg):
    seen = {}
    calls = list(read(root / "probes/requests.jsonl"))
    assert len(calls) == (3 * cfg["repetitions"] if "model" in cfg["roles"] else 0)
    if calls:
        assert all(k["call"]["role"] == "cluster" for k in calls)
        assert any(k["answer"] for k in calls), "no successful cluster inference"
    obs = list(read(root / "probes/observations.jsonl"))
    cases = cfg["cases"]
    assert len(obs) == len(cases) * cfg["repetitions"] * 2 * (len(cfg["roles"]) + 1)

    def identify(x):
        return x["case"], x["lane"], x["mode"], x["rep"]

    for rec in obs:
        assert rec["request_s"] >= 0
        key = identify(rec)
        assert key not in seen
        seen[key] = rec
    if calls:
        assert any(k["mode"] == "model" and k["status"] == "offered" for k in obs), (
            "no successful application inference"
        )
    answers = {}
    for x in read(root / "probes/executions.jsonl"):
        key = identify(x)
        assert key not in answers and seen[key]["plan_id"] == x["plan_id"]
        ok = (
            not x["failure"]
            and x["info"] in (None, 0)
            and x["residual"] is not None
            and 0 <= x["residual"] <= 1e-7
        )
        assert x["pass"] == ok and x["seconds"] > 0
        answers[key] = x
    assert set(answers) == {k for k, v in seen.items() if v["status"] == "offered"}
    return answers, obs


def paired(root, cfg, answers, check):
    events = read(root / "events.jsonl")
    points = defaultdict(Counter)
    effects = defaultdict(Counter)
    count = 0
    pairs = set()
    for key, group in itertools.groupby(
        rows(root / "rounds.csv"), lambda row: tuple(row[k] for k in KEY)
    ):
        assert key not in pairs
        pairs.add(key)
        a, b, rep, cluster, tenant, menu, opening, window = key
        opening, window = float(opening), float(window)
        assert a != b
        split = (
            "held_family_present"
            if any(c.split("/")[0] in cfg["test_families"] for c in (a, b))
            else "other"
        )
        dim = (split, cluster, tenant, menu, opening, window)
        arms = {}
        first = None
        for r in group:
            e = next(events)
            arm = r["arm"]
            assert count == e["id"] == int(r["id"]) and arm not in arms
            assert int(r["attempts"]) == len(e["events"]) <= 3
            if arm in CELLS:
                event = e["events"][0]
                if first is None:
                    first = event
                assert first == event
                if arm[0] == "0":
                    assert r["observed"] == "unknown"
                if arm[1] == "0":
                    assert int(r["attempts"]) == 1 and not int(r["used_new_b"])
            for item in e["events"]:
                assert item["start"] >= 0 and item["ready"] >= item["start"]
                if item["status"] == "accepted":
                    assert item["ready"] + cfg["confirmation_s"] <= opening
            total = 0
            for s in ("a", "b"):
                mode = r[s + "_mode"]
                x = answers[r[s], r[s + "_lane"], mode, int(rep)]
                st, end = float(r[s + "_start"]), float(r[s + "_finish"])
                assert st + 1e-8 >= opening and math.isclose(
                    end - st, x["seconds"], abs_tol=1e-7
                )
                assert x["pass"] == int(r[s + "_pass"])
                if mode != "published":
                    assert any(
                        i["status"] == "accepted"
                        and i["id"] == x["plan_id"]
                        and i["who"] == int(s == "b")
                        for i in e["events"]
                    )
                hit = int(x["pass"] and end <= opening + window + 1e-9)
                assert int(r[s + "_on_time"]) == hit
                total += hit
            if r["a_lane"] == r["b_lane"]:
                assert (
                    min(float(r["a_finish"]), float(r["b_finish"]))
                    <= max(float(r["a_start"]), float(r["b_start"])) + 1e-8
                )
            assert total == int(r["delivered"]) and (total == 2) == int(
                r["all_on_time"]
            )
            arms[arm] = r
            agg = points[(*dim, arm)]
            agg["n"] += 1
            for metric in (
                "delivered",
                "all_on_time",
                "a_on_time",
                "b_on_time",
                "attempts",
                "refused",
                "expired",
                "new_b",
                "used_new_b",
                "novel_recipe_b",
                "planning_s",
                "model_s",
                "gpu_s",
                "wait_s",
                "makespan_s",
            ):
                agg[metric] += float(r[metric])
            count += 1
        assert tuple(arms) == ARMS
        d = {k: int(v["delivered"]) for k, v in arms.items()}
        assert d["00"] == d["10"]
        contrast = effects[dim]
        contrast["n"] += 1
        contrast["did"] += d["11"] - d["10"] - d["01"] + d["00"]
        contrast["direction_changes"] += int(
            arms["11"]["direction"] != arms["01"]["direction"]
        )
        contrast["equal_two_calls"] += int(
            arms["11"]["attempts"] == arms["01"]["attempts"] == "2"
        )
        # Budget-compliant completion is an offline joint metric, not a cancellation model.
        for cap in cfg["inference_caps_s"]:
            for arm in (
                "01",
                "11",
                "masked",
                "anticipate_gpu",
                "callback",
                "all_known",
            ):
                cost = float(arms[arm]["model_s"])
                contrast[f"within_{cap}s_{arm}"] += int(cost <= cap)
                contrast[f"delivered_within_{cap}s_{arm}"] += d[arm] * int(cost <= cap)
        contrast["direction_vs_masked"] += int(
            arms["11"]["direction"] != arms["masked"]["direction"]
        )
        for other in (
            "01",
            "original",
            "anticipate_gpu",
            "masked",
            "callback",
            "all_known",
            "guarded",
        ):
            diff = d["11"] - d[other]
            contrast["delta_vs_" + other] += diff
            contrast["wins_vs_" + other] += int(diff > 0)
            contrast["losses_vs_" + other] += int(diff < 0)
    assert next(events, None) is None
    expected = (
        len(cfg["cases"])
        * (len(cfg["cases"]) - 1)
        * cfg["repetitions"]
        * len(cfg["roles"]) ** 2
        * len(cfg["trial_menus"])
        * len(cfg["opening_s"])
        * len(cfg["service_s"])
    )
    assert len(pairs) == expected

    def table(mapping, cols):
        return [
            {
                **dict(zip(cols, k, strict=True)),
                "n": v["n"],
                **{m: round(val / v["n"], 9) for m, val in v.items() if m != "n"},
            }
            for k, v in sorted(mapping.items())
        ]

    dims = ["split", "cluster", "tenant", "menu", "opening_s", "service_s"]
    write(root / "outcomes.csv", table(points, [*dims, "arm"]), check)
    write(root / "effects.csv", table(effects, dims), check)
    return count, expected


def main(root, check):
    cfg = json.loads((root / "config.json").read_text())
    smoke = cfg["mode"] == "smoke"
    answers, obs = verify_probes(root, cfg)
    count, expected = paired(root, cfg, answers, check)
    costs = []
    for x in obs:
        key = x["case"], x["lane"], x["mode"], x["rep"]
        y = answers.get(key, {})
        call = x["call"] or {}
        costs.append(
            {
                "case": key[0],
                "lane": key[1],
                "mode": key[2],
                "rep": key[3],
                "status": x["status"],
                "request_s": x["request_s"],
                "model_s": call.get("elapsed_s", 0),
                "in_tokens": call.get("input_tokens", 0),
                "out_tokens": call.get("output_tokens", 0),
                "pass": int(y.get("pass", False)),
                "time_s": y.get("seconds", ""),
                "residual": y.get("residual", ""),
                "id": x["plan_id"],
            }
        )
    write(root / "costs.csv", costs, check)
    data = json.loads((root / "data/summary.json").read_text())
    sat = json.loads((root / "data/aslib_summary.json").read_text())
    assert (
        sat["runs"] == 36177
        and sat["any_ok"] == sat["cv_pair"] + sat["cv_oracle_extra"]
    )
    assert (
        data["total_solves"] == 54
        and data["ped"]["starts"] == 25
        and data["fds"]["final_configs"] == 9
    )
    tr = root / "trace"
    loop = list(rows(tr / "loop.csv"))
    assert [r["policy"] for r in loop] == list(CELLS)
    assert {int(r["n"]) for r in loop} == {250 if smoke else 20000}
    assert len({r["sample_sha256"] for r in loop}) == 1
    ref = root / "reference"
    assert len(list(rows(ref / "closed_loop.csv"))) == 7
    if not smoke:
        assert (
            loop[0]["sample_sha256"]
            == json.loads((ref / "observe/metrics.json").read_text())["sample_sha256"]
        )
    if smoke:
        assert "Total jobs: 500" in next((tr / "prefix").glob("stats-*")).read_text()
    paired_trace = defaultdict(dict)
    for r in rows(tr / "placement.csv"):
        paired_trace[r["source"], r["t"]][r["cell"]] = r
        assert int(r["placed"]) <= int(r["selected"])
    assert Counter(k[0] for k in paired_trace) == {"pai": 20, "hpc": 41}
    assert all(tuple(v) == CELLS for v in paired_trace.values())
    trace_rows = []
    for src in ("pai", "hpc"):
        groups = [g for (s, _), g in paired_trace.items() if s == src]
        for arm in CELLS:
            trace_rows.append(
                {
                    "source": src,
                    "cell": arm,
                    "snapshots": len(groups),
                    **{
                        k: sum(int(g[arm][k]) for g in groups)
                        for k in (
                            "pair",
                            "new_offered",
                            "selected",
                            "placed",
                            "all_starts",
                            "displaced",
                        )
                    },
                }
            )
    write(root / "trace_summary.csv", trace_rows, check)
    body = [
        "# SZC 实验记录",
        "",
        f"模式为 {cfg['mode']}。"
        + (
            "小规模测试仅用于确认功能，队列短回放和历史全量账本分开统计。"
            if smoke
            else "队列使用公开工作负载，科学会话单独模拟。"
        ),
        "",
        f"真实应用侧候选记录 {len(obs)} 条，进入物理求解 {len(answers)} 次，残差通过 {sum(x['pass'] for x in answers.values())} 次。拒绝或静态检查未通过 {len(obs) - len(answers)} 次。",
        f"SimGrid 共 {expected} 组配对条件、{count} 条策略结果，来自 {len(cfg['cases'])} 份输入。窗口扫描、反向配对和重复测量共享原始记录，不能算作独立样本。",
        "",
        f"ASlib 固定双候选覆盖 {sat['cv_pair']}，事后上限 {sat['any_ok']}。PED 历史通过 {data['ped']['pass']}/{data['ped']['starts']}，FDS 最终配置通过 {data['fds']['pass']}/{data['fds']['final_configs']}。",
        "",
        "## 真实队列快照",
        "",
        "|来源|组别|快照数|出现冲突|新增候选作业|选中且启动|全部启动|相对原队列未启动|",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    body += [
        "|"
        + "|".join(
            str(r[k])
            for k in (
                "source",
                "cell",
                "snapshots",
                "pair",
                "new_offered",
                "placed",
                "all_starts",
                "displaced",
            )
        )
        + "|"
        for r in trace_rows
    ]
    body += [
        "",
        "[配对差值](effects.csv) · [每组均值](outcomes.csv) · [PAI 闭环](trace/loop.csv) · [用户影响](trace/users.csv) · [科学求解](probes/executions.jsonl)",
        "",
        "先看同预算的 11 对 01，再检查提前定向、条件回调和完整菜单。收益只出现在 CPU 单菜单时，应披露它依赖菜单可见性。队列闭环没有扣除推理时延。",
    ]
    write(root / "report.md", "\n".join(body) + "\n", check)
    print(
        "Verified",
        count,
        "arm rows,",
        len(paired_trace),
        "queue epochs,",
        len(answers),
        "physical solves",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), "--check" in sys.argv)
