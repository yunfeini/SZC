"""Probe real Ollama tool calls against archived FDS outcomes. No job submission."""
import csv
import json
import os
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = os.getenv("PROBE_URL", "http://127.0.0.1:18479") + "/api/chat"


def tool(name, description):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": {}, "required": []}}}


tools = [tool("read_run", "Read the current run's archived validation result."),
         tool("request_review", "Ask the engineer to review a failed run."),
         tool("publish_summary", "Mark a validated run ready for reporting.")]


def probe(row):
    messages = [{"role": "user", "content": (
        "Read the current run using read_run. When the tool returns, call "
        "publish_summary if it passed all 120 windows, otherwise request_review. "
        "Use exactly one tool per turn. Do not write prose.")}]
    for step in range(2):
        body = dict(model="qwen3.5:9B", messages=messages, tools=tools, stream=False,
                    think=False, options={"temperature": 0, "seed": 42, "num_ctx": 4096,
                                          "num_predict": 96})
        request = urllib.request.Request(URL, json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=240) as response:
            result = json.load(response)
        msg = result["message"]
        calls = [c["function"]["name"] for c in msg.get("tool_calls", [])]
        passed = row["passed"] == "True" and row["windows_obs"] == "120"
        expected = "read_run" if step == 0 else ("publish_summary" if passed else "request_review")
        print(json.dumps(dict(case=row["dir"], step=step, model=result["model"],
                              calls=calls, expected=expected, ok=calls == [expected],
                              seconds=result["total_duration"]/1e9,
                              load_s=result["load_duration"]/1e9,
                              output_tokens=result["eval_count"])), flush=True)
        if calls != [expected]:
            raise RuntimeError("Unexpected tool choice")
        if step == 0:
            messages.append(msg)
            messages.append({"role": "tool", "tool_name": "read_run",
                             "content": json.dumps({k: row[k] for k in
                                                    ("status", "reason", "windows_obs", "windows_exp")})})


if __name__ == "__main__":
    with (ROOT / "schedule_plots/fds2foam_schedule.csv").open() as f:
        rows = {r["dir"]: r for r in csv.DictReader(f)}
    for key in ("fds_2_32", "fds_4_16"):
        probe(rows[key])
