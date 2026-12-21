"""Ollama structured tool selection for matched snapshot experiments only."""

import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from time import perf_counter
from urllib.request import Request, urlopen

MODEL = "qwen3.5:9B"
HOST = "http://127.0.0.1:" + os.getenv("PORT", "18479")
CACHE = Path(os.environ["SZC_CALLS"])
ARCHIVE = {}
if CACHE.exists():
    for line in CACHE.read_text().splitlines():
        record = json.loads(line)
        ARCHIVE[record["hash"]] = record


def pick(role, prompt, choices, data):
    text = (
        prompt
        + " All resource vectors are [GPU, CPU] in hundredths. "
        + json.dumps(data, separators=(",", ":"))
    )
    payload = {
        "model": MODEL,
        "think": False,
        "stream": False,
        "keep_alive": "15m",
        "options": {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 64},
        "messages": [{"role": "user", "content": text}],
        "format": {
            "type": "object",
            "properties": {"tool": {"type": "string", "enum": choices}},
            "required": ["tool"],
            "additionalProperties": False,
        },
    }
    key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    if key not in ARCHIVE:
        if os.environ.get("SZC_LIVE") != "1":
            raise ValueError(
                "New model call requires SZC_LIVE=1 and a local Ollama endpoint"
            )
        start = perf_counter()
        req = Request(
            HOST + "/api/chat",
            json.dumps(payload).encode(),
            {"Content-Type": "application/json"},
        )
        with urlopen(req, timeout=180) as response:
            reply = json.load(response)
        elapsed = perf_counter() - start
        tool = json.loads(reply["message"]["content"])["tool"]
        assert tool in choices and reply.get("done_reason") == "stop"
        record = {
            "hash": key,
            "role": role,
            "model": MODEL,
            "tool": tool,
            "elapsed_s": elapsed,
            "in_tokens": reply["prompt_eval_count"],
            "out_tokens": reply["eval_count"],
            "prompt": text,
            "choices": choices,
        }
        with CACHE.open("a") as f:
            print(json.dumps(record), file=f, flush=True)
        ARCHIVE[key] = record
    record = ARCHIVE[key]
    assert (
        record["tool"] in choices
        and record["prompt"] == text
        and record["role"] == role
    )
    return record["tool"], {k: record[k] for k in ("hash", "tool", "elapsed_s")}


def choose_pair(cap, options):
    # Show the model only aggregate statistics and the two FIFO anchors.
    ids = {}
    signatures = set()
    for i, pair in enumerate(options):
        u, v = pair
        sig = (u[0], v[0])
        if sig in signatures:
            continue
        signatures.add(sig)
        ids[str(i)] = [
            {"first": r[1][2:4], "count": r[2], "demand": r[3]} for r in pair
        ]
    answer, log = pick(
        "cluster",
        "Choose an ordered pair to request next batches. Each tenant keeps its first eligible job. "
        "Ask the first for a batch leaving room for the second anchor. Prefer many joint launches "
        "with complementary demands under this capacity. Return the pair key as tool.",
        list(ids),
        {"free": cap, "options": ids},
    )
    return int(answer), log


def choose_tool(req):
    rows = req["private"]
    anchor = next(j[2:4] for j in rows if j[0] == req["must"][0])
    demand = Counter(
        tuple(j[2:4]) for j in rows if all(x <= y for x, y in zip(j[2:4], req["cap"]))
    )
    choices = ["fifo", "min_cpu", "min_gpu"]
    answer, log = pick(
        "tenant",
        "Select a CP-SAT planning tool for your own pending jobs. All maximize the number launched and "
        "keep the anchor. Among ties preserve queue order (fifo), or minimize CPU (min_cpu) or GPU "
        "(min_gpu). Prefer to leave spare capacity on the tighter resource. "
        "The shapes field lists the most frequent eligible [shape,count] entries. Return the tool.",
        choices,
        {"limit": req["cap"], "anchor": anchor, "shapes": demand.most_common(10)},
    )
    return answer, log
