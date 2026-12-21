"""Exhaustive visible-menu oracle, independent of the C++ matching bounds."""

from itertools import combinations


def predict(
    pool,
    tick,
    mix,
    access,
    metrics,
    score,
    wanted,
    base,
    slots,
    edge,
    owners,
    valid,
    forecast,
):
    volume = {u: edge(wanted[u], slots).bit_count() * valid[u] for u in pool}

    def objective(ids):
        return (
            score({u: wanted[u] for u in ids}) - base,
            -len(ids),
            sum(volume[u] for u in ids),
            -sum(forecast[u] for u in ids),
        )

    def best(menu):
        first = max([()] + [(u,) for u in menu], key=objective)
        greedy = max(
            [first] + [first + (u,) for u in menu if first and u not in first],
            key=objective,
        )
        joint = max([first] + list(combinations(menu, 2)), key=objective)
        return joint, greedy, objective(joint)[0], objective(greedy)[0]

    modes = {"all": pool, "fifo": pool[:2]}
    selected = set(sorted(pool, key=lambda u: mix(tick * 1000003 + u + 97231))[:2])
    modes["hash"] = [u for u in pool if u in selected]
    result = best(modes[access])
    n = len(pool)
    k = len(modes[access])
    metrics["available"] += 1
    metrics["multi"] += n >= 2
    metrics["largest"] = max(metrics["largest"], n)
    metrics["raw_pairs"] += n * (n - 1) // 2
    metrics["visible_pairs"] += k * (k - 1) // 2
    metrics["competitive"] += n > 2
    a, b = result[2:]
    metrics["strict"] += a > b == 0
    metrics["gap"] += a - b
    metrics["many_gap" if n > 2 else "two_gap"] += a - b
    if access == "all" and n > 2:
        for policy in ["fifo", "hash"]:
            j, s = best(modes[policy])[2:]
            metrics[policy + "_gap"] += j - s
            if policy == "fifo":
                metrics["wide_joint"] += a - j
                metrics["wide_step"] += b - s
    return tuple(tuple(owners.index(u) for u in ids) for ids in result[:2])
