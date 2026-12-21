import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / "design.json").read_text())
MB = 1 << 20


def estimate(n, w):
    return 4 * n * n * (n + 2) * (6 * w + 1) + 8 * MB


def choose(n, q):
    return max((w for w in D["widths"] if estimate(n, w) <= q * MB), default=0)


def widths(n):
    return [w for w in D["widths"] if w <= choose(n, max(D["quotas"]))]
