"""Post-selection physical check of the two complementary graph requests in queue 18."""

import multiprocessing as mp
import os
import random
import sys
from pathlib import Path

import torch
from experiment import Test, edges, read, solve
from setup_lab import put, tree

from kernel import MiB, Task, clock, emit
from plan import options, rule


def worker(device, case, q, conn):
    os.environ["CUDA_VISIBLE_DEVICES"] = device
    t = Task(case)
    assert t.run(t.build("size"))["ok"]
    conn.send(str(torch.cuda.get_device_properties(0).uuid))
    while True:
        t0 = conn.recv()
        if t0 is None:
            break
        start = clock() - t0
        plans = options(t, q * MiB)
        picked = plans[rule(plans)]
        g = tree(t, picked)
        measured = clock() - t0
        r = t.run(g)
        assert r["ok"]
        conn.send(
            dict(
                case=case,
                q=q,
                **picked,
                **r,
                start=start,
                measured=measured,
                end=clock() - t0,
            )
        )
    conn.close()


def layout(test, w, grants):
    slots = w["slots"]
    rows = []
    for a, u in enumerate(w["owner"]):
        menu = test.menu(w["tenants"][u], 5)
        if u in grants:
            menu.append(grants[u])
        rows.append(edges(menu, slots, w["windows"][a]))
    return sorted(solve(rows), key=lambda x: x[1])


def run(root):
    out = root / "witness"
    out.mkdir()
    t = Test(root)
    w = read(root / "groups.jsonl")[18]
    put(out / "case.json", w)
    choices = [(0, 1023), (2, 3327)]
    devices = os.environ.get("PROBE_GPUS", "3,2").split(",")
    ctx = mp.get_context("spawn")
    children = []
    try:
        for device, (u, q) in zip(devices, choices, strict=True):
            conn, peer = ctx.Pipe()
            proc = ctx.Process(target=worker, args=(device, w["tenants"][u], q, peer))
            proc.start()
            peer.close()
            children.append((proc, conn))
        tasks = {n: Task(n) for n in w["tenants"]}
        cache = {z["hash"]: tree(tasks[n], z) for n in tasks for z in t.menu(n, 5)}
        for n in tasks:
            assert tasks[n].run(tasks[n].build("size"))["ok"]
        uuids = [c.recv() for p, c in children]
        assert (
            len(set(uuids)) == 2
            and str(torch.cuda.get_device_properties(0).uuid) == uuids[0]
        )
        put(out / "gpu.json", uuids)
        for rep in range(3):
            t0 = clock()
            for p, c in children:
                c.send(t0)
            grants = {}
            remaining = {c: u for (p, c), (u, q) in zip(children, choices, strict=True)}
            while remaining:
                for c in mp.connection.wait(remaining):
                    u = remaining.pop(c)
                    r = c.recv()
                    r["receipt"] = clock() - t0
                    cache[r["hash"]] = tree(tasks[r["case"]], r)
                    r["ready"] = clock() - t0
                    grants[u] = r
            arms = []
            # Use actual measured cost to check each time limit; service is separately repeated.
            for mask in (0, 1, 2, 3):
                g = {
                    u: r
                    for j, (u, q) in enumerate(choices)
                    if (1 << j) & mask and (r := grants[u])["peak"] <= q * MiB
                }
                arms.append(layout(t, w, g))
            todo = [0, 3]
            random.Random(200 + rep).shuffle(todo)
            if arms[1] != arms[0]:
                todo.append(1)
            if arms[2] != arms[0]:
                todo.append(2)
            initial = {
                "rep": rep,
                "grants": grants,
                "arms": arms,
                "service_order": todo,
            }
            emit(out / "prepare.jsonl", initial)
            print(
                "ready",
                rep,
                [round(grants[k]["ready"], 3) for k in (0, 2)],
                list(map(len, arms)),
                flush=True,
            )
            for arm in todo:
                verified = 0
                for i, j, h in arms[arm]:
                    n = w["tenants"][w["owner"][i]]
                    q, d = w["slots"][j]
                    value = tasks[n].run(cache[h])
                    assert value["ok"]
                    ok = value["peak"] <= q * MiB and value["seconds"] <= d
                    verified += ok
                    emit(
                        out / "service.jsonl",
                        dict(
                            rep=rep,
                            arm=arm,
                            job=i,
                            slot=j,
                            case=n,
                            hash=h,
                            fit=ok,
                            **value,
                        ),
                    )
                print("service", rep, arm, verified, flush=True)
    finally:
        for p, c in children:
            if p.is_alive():
                try:
                    c.send(None)
                except (EOFError, BrokenPipeError):
                    pass
            p.join(15)
            if p.is_alive():
                p.terminate()
                p.join()


if __name__ == "__main__":
    run(Path(sys.argv[1]))
