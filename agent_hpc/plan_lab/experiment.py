"""Run an instrumented planner and a live, simultaneous CPU reference race."""
from solvers import CASES, PLANS, TOL, make, reference, rule, run, now, np
from pathlib import Path
import argparse
import json
import multiprocessing as mp
import os
import platform
import random
import subprocess
import urllib.request
import scipy

URL = "http://127.0.0.1:" + os.getenv("PORT", "18479")
MODES = {"q9": ("qwen3.5:9B", False), "q9list": ("qwen3.5:9B", False),
         "q9build": ("qwen3.5:9B", False),
         "q08": ("qwen3.5:0.8B", False),
         "r1": ("deepseek-r1:1.5b", True), "rule": ("rule", False),
         "fixed": ("gmres_jacobi", False)}
OPTIONS = dict(temperature=0, seed=42, num_ctx=4096, num_predict=768)
PROMPT = """You operate a sparse linear solver. A direct solve is in flight. Plan an alternative on one CPU core. Goal: achieve the required relative residual before the matvec budget runs out. Among feasible plans prefer less work. Starting point zero. Candidates: cg, bicgstab, gmres (restart 20), each with optional _jacobi diagonal preconditioning. CG requires SPD. You have one pilot tool invocation on the real matrix, up to 5 iterations, outside the final solve budget. Your final solve will restart from zero. Choose exactly ONE candidate for the pilot. Reply JSON with key choice only."""
FINAL = """Pilot returned. Choose one final solver, possibly different, to meet the original tolerance and budget. A partial pilot is not a final solve. You may choose decline if no candidate seems feasible. Return JSON with key choice only."""


def api(path, body=None):
    request = urllib.request.Request(URL + "/api/" + path,
        None if body is None else json.dumps(body).encode(), {"Content-Type":"application/json"})
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)


RECIPE = {
    "sweeps": list(range(13)), "omega_pct": list(range(30,101,5)),
    "preconditioner": ["none","jacobi"], "solver": ["cg","bicgstab","gmres","decline"],
    "restart": list(range(5,41))
}
COMPOSE = """You have a pilot result. Build a pipeline for this CPU solve. Starting at zero, do sweeps (0 to 12) weighted Jacobi steps with omega_pct percentage damping (30 to 100, multiples of 5). Each costs one matvec. Then use that iterate as x0 for solver (cg, bicgstab, gmres or decline). Set preconditioner (none or jacobi), and restart (5 to 40, used only by gmres). The final pipeline shares the original matvec cap. Seek the requested residual within that cap. Output just one JSON object with the five fields."""


def invoke(mode, messages, allowed):
    model, think = MODES[mode]
    fields = RECIPE if allowed is None else {"choice":allowed}
    schema = {"type":"object","properties":{k:{"type":"string" if type(v[0])==str else "integer",
              "enum":v} for k,v in fields.items()}, "required":list(fields),"additionalProperties":False}
    t = now()
    reply = api("chat", dict(model=model, think=think, messages=messages,
                              stream=False, format=schema, options=OPTIONS, keep_alive="15m"))
    dt = now()-t
    # Never export hidden reasoning or execute generated code.
    m = reply["message"]
    try:
        obj = json.loads(m["content"])
        ok = isinstance(obj,dict) and set(obj)==set(fields) and all(
            type(obj[k])==type(v[0]) and obj[k] in v for k,v in fields.items())
    except (TypeError, ValueError, KeyError):
        ok = False
    action = None
    if ok:
        if allowed is not None:
            action = obj["choice"]
        else:
            action = obj["solver"]
            if action != "decline" and obj["preconditioner"]=="jacobi":
                action += "_jacobi"
    return dict(choice=action, **({"recipe":obj} if ok and allowed is None else {}),
                finish=reply.get("done_reason"),
                wall_s=dt, prompt_tokens=reply.get("prompt_eval_count"), tokens=reply.get("eval_count"),
                load_s=reply.get("load_duration",0)/1e9, server_s=reply.get("total_duration",0)/1e9,
                prefill_s=reply.get("prompt_eval_duration",0)/1e9, decode_s=reply.get("eval_duration",0)/1e9)


def plan(mode, data, turns):
    spec = data[2]
    if mode == "fixed":
        return "gmres_jacobi", None
    if mode == "rule":
        return rule(spec), None
    extras = ("\nAvailable actions: " + json.dumps(PLANS)) if mode=="q9list" else ""
    messages = [{"role":"user","content":PROMPT + extras + "\nInput: " + json.dumps(spec)}]
    first = invoke(mode, messages, PLANS)
    turns.append(first)
    if not first["choice"]:
        return None, None
    pilot = run(data, first["choice"], pilot=True)
    info = {k:pilot[k] for k in ("choice","status","rel","products")}
    messages += [{"role":"assistant","content":json.dumps({"choice":first["choice"]})},
                 {"role":"user","content":FINAL + extras + "\n" + json.dumps(info)}]
    if mode=="q9build":
        messages[-1]["content"] = COMPOSE + "\n" + json.dumps(info)
    last = invoke(mode, messages, None if mode=="q9build" else PLANS+["decline"])
    turns.append(last)
    return last["choice"], pilot


def race(mode, case, pipe):
    data = make(case)
    pipe.send(case)
    assert pipe.recv() == "ready"
    turns = []
    pipe.send("start")
    start = now()
    choice, pilot = plan(mode, data, turns)
    ready = now()
    # Measure intrinsic quality even if the plan was already superseded.
    recipe = turns[-1].get("recipe") if mode=="q9build" else None
    checked = run(data, choice, recipe=recipe) if choice in PLANS else None
    finish = now()
    ref_start, ref_end, err, cpu = pipe.recv()
    assert err is not None and err <= TOL
    qualified = bool(checked and checked["status"] == "pass")
    return dict(mode=mode, spec=data[2], turns=turns, pilot=pilot, choice=choice,
        checked=checked, qualified=qualified, generation_s=ready-start,
        start_skew_s=ref_start-start, ref_s=ref_end-ref_start, ref_cpu_s=cpu, ref_rel=err,
        finish_s=finish-start, margin_s=ref_end-ready if qualified else None,
        lifetime_s=max(0.,ref_end-ready) if qualified else None,
        live=qualified and ready < ref_end, won=qualified and finish < ref_end)


def gpu():
    return subprocess.check_output(["nvidia-smi","--query-gpu=index,name,utilization.gpu,memory.used",
         "--format=csv,noheader,nounits"], text=True).splitlines()


def execute(args):
    out = Path(args.out)
    out.mkdir(exist_ok=True,parents=True)
    cases = CASES.copy()
    random.Random(417).shuffle(cases)
    cases = cases[:args.count]
    if args.mode == "menu":
        with (out/"menu.jsonl").open("x") as f:
            for case in cases:
                data = make(case)
                row = {"spec":data[2],"plans":[run(data,c) for c in PLANS]}
                print(json.dumps(row), file=f, flush=True)
                print(case,[x["choice"] for x in row["plans"] if x["status"]=="pass"],flush=True)
        return
    name = args.mode
    path = out / (name + ".jsonl")
    if path.exists():
        raise FileExistsError(path)
    meta = dict(model=MODES[name], options=OPTIONS, scipy=scipy.__version__,
                python=platform.python_version(),numpy=np.__version__,before=gpu())
    if name not in ("rule","fixed"):
        meta["ollama"] = api("version")
        meta["warmup"] = invoke(name,[dict(role="user",content="Select cg for this simple SPD test. JSON choice only.")],PLANS)
        resident = api("ps")["models"]
        assert len(resident)==1 and resident[0]["name"].lower()==MODES[name][0].lower()
        meta["resident"]={k:resident[0].get(k) for k in ("name","digest","size","size_vram","context_length")}
        assert resident[0]["size_vram"] > 0
        print(meta["resident"],meta["warmup"],flush=True)
    (out/(name + ".json")).write_text(json.dumps(meta,indent=2)+"\n")
    ctx = mp.get_context("spawn")
    main, child = ctx.Pipe()
    worker = ctx.Process(target=reference,args=(child,))
    worker.start()
    child.close()
    try:
        with path.open("x") as f:
            for case in cases:
                row = race(name, case, main)
                row["gpu"] = gpu()
                print(json.dumps(row,allow_nan=False),file=f,flush=True)
                print(name,case,row["choice"],round(row["generation_s"],3),
                      round(row["ref_s"],3),row["qualified"],row["live"],row["won"],flush=True)
    finally:
        if worker.is_alive():
            main.send(None)
        worker.join(timeout=10)
        if worker.is_alive():
            worker.terminate()
            worker.join()


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=[*MODES,"menu"])
    p.add_argument("--count",type=int,default=len(CASES))
    p.add_argument("--out",required=True)
    execute(p.parse_args())
