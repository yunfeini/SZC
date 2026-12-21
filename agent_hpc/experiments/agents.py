"""Offline Ollama decisions. No arbitrary code or model-provided validator."""

import contextlib
import hashlib
import json
import os
import signal
import socket
import subprocess
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def request(port, method, payload=None, timeout=60):
    url = f"http://127.0.0.1:{port}/api/{method}"
    req = Request(
        url,
        None if payload is None else json.dumps(payload).encode(),
        {"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=timeout) as r:
        return json.load(r)


@contextlib.contextmanager
def backend(out, cfg):
    if "model" not in cfg["roles"]:
        yield None
        return
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with (out / "ollama.log").open("w") as log:
        proc = subprocess.Popen(
            ["bash", str(ROOT / "plan_lab/serve.sh"), os.environ.get("LAB_GPU", "3")],
            env={**os.environ, "PORT": str(port)},
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            for _ in range(150):
                if proc.poll() is not None:
                    raise RuntimeError("Ollama failed, see ollama.log")
                try:
                    tags = request(port, "tags", timeout=1)
                    break
                except OSError:
                    time.sleep(0.2)
            else:
                raise TimeoutError("Ollama startup")
            assert cfg["model"] in [m["name"] for m in tags["models"]]
            # Warm the requested model. Never unload or reconfigure another user's service.
            request(
                port,
                "chat",
                {
                    "model": cfg["model"],
                    "messages": [],
                    "stream": False,
                    "options": {"num_ctx": 4096},
                },
                180,
            )
            info = request(port, "ps")
            assert any(
                m["name"] == cfg["model"] and m["size_vram"] > 0 for m in info["models"]
            )
            (out / "resident.json").write_text(json.dumps(info, indent=2))
            yield port
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()


def choice(port, cfg, role, observation, fields, prompt):
    schema = {
        "type": "object",
        "properties": {
            k: {"type": "string", "enum": opts} for k, opts in fields.items()
        },
        "required": list(fields),
        "additionalProperties": False,
    }
    payload = {
        "model": cfg["model"],
        "format": schema,
        "think": False,
        "stream": False,
        "options": {
            "temperature": 0,
            "seed": cfg["seed"],
            "num_ctx": 4096,
            "num_predict": cfg["max_tokens"],
        },
        "messages": [
            {
                "role": "user",
                "content": prompt + "\n" + json.dumps(observation, sort_keys=True),
            }
        ],
    }
    record = {
        "role": role,
        "request": payload,
        "hash": hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode()
        ).hexdigest(),
    }
    start = time.perf_counter()
    result = None
    try:
        reply = request(port, "chat", payload, cfg["max_model_s"])
        record.update(
            input_tokens=reply["prompt_eval_count"],
            output_tokens=reply["eval_count"],
            done=reply["done_reason"],
            raw=reply["message"]["content"],
        )
        answer = json.loads(record["raw"])
        if (
            record["done"] != "stop"
            or not isinstance(answer, dict)
            or answer.keys() != fields.keys()
            or any(answer[k] not in opts for k, opts in fields.items())
        ):
            raise ValueError("unapproved plan")
        result = answer
    except (OSError, KeyError, TypeError, ValueError) as e:
        record["error"] = str(e)
    record["elapsed_s"] = time.perf_counter() - start
    return result, record


def cluster(port, cfg, occupied):
    # The only cross-session information is a pair of available lane counts.
    obs = {"free_cpu": int(occupied != "cpu"), "free_gpu": int(occupied != "gpu")}
    return choice(
        port,
        cfg,
        "cluster",
        obs,
        {"direction": ["cpu", "gpu", "decline"]},
        "Choose an available lane to request for the next independent numerical solve. Prefer CPU on ties. Decline only if neither lane is available.",
    )


def tenant(port, cfg, lane, evidence):
    methods = ["lu", "ilu"] if lane == "cpu" else ["qr"]
    return choice(
        port,
        cfg,
        "tenant",
        {**evidence, "allowed_lane": lane},
        {
            "method": methods + ["decline"],
            "permutation": ["native", "rcm"],
            "scaling": ["none", "row_max"],
        },
        "Compose a sparse FP64 solver for Ax=b with original relative residual at most 1e-7. Choose an authorized solver, optional symmetric reverse Cuthill-McKee permutation and left diagonal scaling. The registered qr tool is available on the GPU for square sparse FP64 problems. The CPU offers lu and ilu only. Prefer direct solve on small problems. Decline only if infeasible.",
    )
