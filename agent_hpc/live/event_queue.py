"""Auxiliary nonblocking one-pool FIFO replay. Verify against every upstream start."""

import csv
import heapq
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "pai/results/observe"
CAP = (650000, 15093000)


def csvrows(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def read(path):
    return list(map(json.loads, path.read_text().splitlines()))


def run(decide=None, instant=False, conditional=False):
    records = csvrows(BASE / "jobs.csv")
    arrivals = defaultdict(list)
    jobs = {}
    durations = {}
    for r in records:
        i, t, g, c, d = (
            int(r[k])
            for k in ("job_id", "submit_time", "num_gpu", "num_cpu", "duration")
        )
        assert d >= 1 and i not in jobs
        jobs[i] = [i, r["user"], g, c, t]
        durations[i] = d
        arrivals[t].append(i)
    ends = []
    starts = {}
    pending = []
    scheduled = sorted(arrivals)
    heapq.heapify(scheduled)
    active = {}
    notices = []
    waiting = None
    g, c = CAP
    while scheduled or ends:
        t = min(
            scheduled[0] if scheduled else float("inf"),
            ends[0][0] if ends else float("inf"),
        )
        while scheduled and scheduled[0] == t:
            heapq.heappop(scheduled)
        while ends and ends[0][0] == t:
            _, i = heapq.heappop(ends)
            g += jobs[i][2]
            c += jobs[i][3]
        if t in arrivals:
            if waiting:
                waiting["reason"] = "new_batch"
                waiting = None
            pending += sorted(arrivals[t])
            if decide:
                # The scheduler receives no service times or completion timestamps.
                reply = decide(t, [jobs[i][:] for i in pending], [g, c])
                if reply is not None:
                    due = t if instant else t + reply["latency_ticks"]
                    assert due >= t and (instant or due > t)
                    if due > t:
                        heapq.heappush(scheduled, due)
                    active.setdefault(due, []).append(reply)
        # Revalidate ownership, quota and pending state on actual receipt.
        for notice in active.pop(t, []):
            targets = notice["selected"]
            assert len(targets) == len(set(targets))
            used = [0, 0]
            inqueue = set(pending)
            present = [j for j in targets if j in inqueue]
            for j in present:
                used[0] += jobs[j][2]
                used[1] += jobs[j][3]
            ok = len(targets) == len(present) and used[0] <= g and used[1] <= c
            entry = {
                **notice,
                "received": t,
                "valid": ok,
                "still_pending": len(present),
            }
            notices.append(entry)
            if conditional:
                # An agent grants rank changes only for these pending IDs until the next batch.
                entry.update(applied=[], reason="already_started")
                if present and not any(notice["start"] < v <= t for v in arrivals):
                    waiting = entry
                    waiting["reason"] = "unavailable"
            elif ok:
                pending = targets + [j for j in pending if j not in set(targets)]
        if waiting and pending:
            assigned = []
            eligible = set(pending)
            # Same certified priority order. Do not include new requests or duplicate launches.
            left = [g, c]
            for i in waiting["selected"]:
                _, _, gpu, cpu, _ = jobs[i]
                if i in eligible and gpu <= left[0] and cpu <= left[1]:
                    assigned.append(i)
                    left[0] -= gpu
                    left[1] -= cpu
            if assigned:
                waiting.update(applied=assigned, at=t, reason="applied")
                ids = set(assigned)
                pending = assigned + [j for j in pending if j not in ids]
                waiting = None
        reordered = conditional and bool(notices) and notices[-1].get("at") == t
        if pending:
            remain = []
            for i in pending:
                row = jobs[i]
                if row[2] <= g and row[3] <= c:
                    assert i not in starts and t >= row[4]
                    starts[i] = t
                    g -= row[2]
                    c -= row[3]
                    heapq.heappush(ends, (t + durations[i], i))
                else:
                    remain.append(i)
            if reordered or t in {n["received"] for n in notices}:
                remain.sort(key=lambda i: (jobs[i][4], i))
            pending = remain
    assert not pending and set(starts) == set(jobs) and (g, c) == CAP
    return starts, notices


def match(folder):
    plan = {
        r["t"]: r.get("result", {}).get("selected", [])
        for r in read(folder / "arrivals.jsonl")
    }

    def decide(t, q, cap):
        return {"selected": plan[t]} if plan[t] else None

    starts, _ = run(decide, True)
    reference = {
        int(j["job_id"]): int(j["submit_time"]) + int(j["jct"]) - int(j["duration"])
        for j in csvrows(folder / "jobs.csv")
    }
    n = sum(v != starts[i] for i, v in reference.items())
    print(folder, len(starts), n, flush=True)
    assert not n


if __name__ == "__main__":
    import sys

    for name in sys.argv[1:]:
        match(Path(name))
