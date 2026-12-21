"""Run only explicit modes. Record inputs, executable steps and completion manifests."""

import argparse
import datetime
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

from protocol import ARMS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PAI = ROOT / "pai"
DATA = ROOT / "datasets"
PY = sys.executable
TR = os.environ["PAI_PY"]


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def dump(path, data):
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def fingerprint():
    files = [
        f
        for d in (HERE, PAI, DATA, ROOT / "plan_lab")
        for f in d.iterdir()
        if f.is_file()
        and (f.suffix in (".py", ".sh", ".cpp", ".xml", ".txt") or f.name == "lab")
    ]
    files += list((DATA / "results").glob("*.*"))
    files += list((PAI / "results").rglob("*.*"))
    files += [
        ROOT.parent / "fds_repart_patch/fds_mesh_repartition.py",
        ROOT.parent / "pedestrian-sc-test-slurm-20261109/entrypoint.py",
    ]
    return {str(f.relative_to(ROOT.parent)): sha(f) for f in sorted(files)}


def preflight(cfg):
    assert set(cfg["roles"]) in ({"rule"}, {"rule", "model"}) and len(
        cfg["roles"]
    ) == len(set(cfg["roles"]))
    assert len(set(cfg["cases"])) == len(cfg["cases"]) >= 2
    assert cfg["repetitions"] > 0 and all(
        min(cfg[k]) > 0 for k in ("opening_s", "service_s")
    )
    assert set(cfg["trial_menus"]) == {"cpu", "both"} and cfg["confirmation_s"] >= 0
    meta = json.loads((PAI / "results/hpc/metadata.json").read_text())
    for name, checksum in meta["source_sha256"].items():
        assert (
            sha(
                Path(os.environ["ACCASIM"])
                / ("config" if name.endswith(".config") else "workloads")
                / name
            )
            == checksum
        )
    assert (
        sha(
            Path(os.environ["PAI_SIM"])
            / "traces/pai/pai_job_duration_estimate_100K.csv"
        )
        == json.loads((PAI / "results/observe/metrics.json").read_text())[
            "trace_sha256"
        ]
    )
    assert (
        Path(
            os.environ.get(
                "SIMGRID_PREFIX", Path.home() / ".cache/szc-simgrid/3.24/usr"
            )
        )
        / "include/simgrid/s4u.hpp"
    ).exists()
    versions = {
        k: importlib.metadata.version(k)
        for k in ["numpy", "scipy", "cupy-cuda12x", "fastrlock"]
    }
    libs = subprocess.check_output(
        [
            TR,
            "-c",
            "import langgraph,ortools; from importlib.metadata import version; print(version('langgraph'),version('ortools'))",
        ],
        text=True,
    )
    versions["langgraph"], versions["ortools"] = libs.split()
    if "model" in cfg["roles"]:
        assert shutil.which("ollama")
    gpu = subprocess.check_output(
        [
            "nvidia-smi",
            "-i",
            os.environ["LAB_GPU"],
            "--query-gpu=name,uuid,driver_version",
            "--format=csv,noheader",
        ],
        text=True,
    ).strip()
    return {
        "gpu": gpu,
        "versions": versions,
        "python": platform.python_version(),
        "cpu": platform.machine(),
        "trace_python": TR,
    }


def steps(root, mode):
    dat = root / "data"
    base = root / "reference"
    trace = root / "trace"
    cfg = root / "config.json"
    stages = [
        ("build", ["bash", HERE / "build.sh", root / "simgrid"]),
        ("agents", [PY, HERE / "measure.py", root / "probes", cfg]),
        ("replay", [PY, HERE / "replay.py", root, cfg]),
        ("aslib", [PY, DATA / "aslib.py", dat]),
        ("local", [PY, DATA / "local_cases.py", dat]),
    ]
    if mode == "full":
        stages.append(("suite", [PY, DATA / "public.py", dat]))
    else:
        stages.append(
            (
                "archived_suite",
                [
                    "cp",
                    *[
                        DATA / "results" / n
                        for n in ["device.json", "solves.csv", "sources.json"]
                    ],
                    dat,
                ],
            )
        )
    stages += [
        ("cases", [PY, DATA / "summarize.py", dat]),
        (
            "reference",
            ["bash", PAI / "reproduce.sh", "audit" if mode == "smoke" else "full"],
        ),
    ]
    for name in (["prefix"] if mode == "smoke" else []) + ["snapshots", "loop"]:
        stages.append(
            (
                name,
                [
                    TR,
                    "-W",
                    "ignore::SyntaxWarning",
                    HERE / "traces.py",
                    name,
                    base,
                    trace,
                    mode,
                ],
            )
        )
    stages.append(("report", [PY, HERE / "report.py", root]))
    return [(name, list(map(str, cmd))) for name, cmd in stages]


def artifacts(root):
    return {
        str(p.relative_to(root)): sha(p)
        for p in sorted(root.rglob("*"))
        if p.is_file() and p != root / "checksums.json"
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["plan", "smoke", "full", "verify", "test"])
    ap.add_argument("--out", type=Path)
    ap.add_argument("--config", type=Path, default=HERE / "config.json")
    ap.add_argument("--rule-only", action="store_true")
    args = ap.parse_args()
    mode = "full" if args.action == "plan" else args.action
    if mode == "test":
        subprocess.run([PY, "-m", "unittest", "-v", "test_lab"], cwd=HERE, check=True)
        return
    if not args.out and args.action != "plan":
        ap.error("--out is required")
    root = (args.out or Path("FULL_OUTPUT")).resolve()
    if mode == "verify":
        assert artifacts(root) == json.loads((root / "checksums.json").read_text()), (
            "output drift"
        )
        assert json.loads((root / "run.json").read_text())["status"] == "complete"
        subprocess.run([PY, HERE / "report.py", root, "--check"], check=True)
        return
    cfg = json.loads(args.config.read_text())
    if mode == "smoke":
        cfg.update(cases=cfg["smoke_cases"], repetitions=1)
    if args.rule_only:
        cfg["roles"] = ["rule"]
    cfg["mode"] = mode
    steps_list = steps(root, mode)
    plan = {"config": cfg, "arms": ARMS, "commands": steps_list}
    if args.action == "plan":
        print(json.dumps(plan, indent=2))
        return
    machine = preflight(cfg)
    root.mkdir(parents=True, exist_ok=False)
    (root / "logs").mkdir()
    dump(root / "config.json", cfg)
    dump(root / "sources.json", fingerprint())
    manifest = {
        "status": "running",
        "machine": machine,
        "began": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "steps": [],
    }
    env = {
        **os.environ,
        "PYTHON": TR,
        "SZC_OUTPUT": str(root / "reference"),
        "ARCHIVED_SLURM": "1",
        "SZC_LIVE": "0",
    }
    for name, cmd in steps_list:
        log = root / "logs" / (name + ".txt")
        print(name, log, flush=True)
        job = {"name": name, "argv": cmd}
        manifest["steps"].append(job)
        dump(root / "run.json", manifest)
        start = time.monotonic()
        try:
            with log.open("w") as f:
                subprocess.run(
                    cmd,
                    cwd=HERE,
                    env=env,
                    stdout=f,
                    stderr=subprocess.STDOUT,
                    check=True,
                )
        except BaseException:
            manifest["status"] = "failed"
            print(log.read_text()[-1600:], file=sys.stderr)
            raise
        finally:
            job["elapsed_s"] = time.monotonic() - start
            dump(root / "run.json", manifest)
    if fingerprint() != json.loads((root / "sources.json").read_text()):
        manifest["status"] = "source_changed"
        dump(root / "run.json", manifest)
        raise RuntimeError("Input source changed during experiment")
    manifest["status"] = "complete"
    dump(root / "run.json", manifest)
    dump(root / "checksums.json", artifacts(root))
    print(root / "report.md")


if __name__ == "__main__":
    main()
