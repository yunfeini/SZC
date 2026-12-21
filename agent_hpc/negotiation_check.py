"""Exact synthetic decision check. Only the separate PED diagnostic uses measurements."""
import csv
from fractions import Fraction as F
from functools import lru_cache
from itertools import combinations, product
from pathlib import Path

ROOT = Path(__file__).resolve().parent
UNKNOWN = (-1, -1)


def accepted(capacity, state):
    """At most one plan per tenant. A/B can use 8 instead of 16 only on a yes."""
    widths = [8 if answer == 1 else 16 for answer in state] + [32]
    return max(sum(take) for take in product((0, 1), repeat=3)
               if sum(w * x for w, x in zip(widths, take)) <= capacity)


def solve(capacity, revision, rounds=2, waves=2, probs=(F(4, 5), F(2, 5))):
    """Optimize expected admissions first and minimize expected requests on ties.

    At the end of the first of two rounds, A may change plan version.
    Its old answer (yes or no) then becomes unknown. A fresh request has the
    same independent prior. A wave may contain both requests in parallel.
    """
    @lru_cache(None)
    def dp(left, budget, state):
        if not left:
            return F(accepted(capacity, state)), F(0), "end"
        unknown = [i for i, value in enumerate(state) if value == -1]
        choices = []
        for n in range(1 + (len(unknown) if budget else 0)):
            for asks in combinations(unknown, n):
                score, work = F(0), F(n)
                for answers in product((0, 1), repeat=n):
                    new, p = list(state), F(1)
                    for i, x in zip(asks, answers):
                        new[i] = x
                        p *= probs[i] if x else 1 - probs[i]
                    r = revision if left == 2 else F(0)
                    for fresh, chance in [(False, 1-r), (True, r)]:
                        if not chance * p:
                            continue
                        after = (-1, new[1]) if fresh else tuple(new)
                        v, q, _ = dp(left - 1, budget - bool(n), after)
                        score += chance * p * v
                        work += chance * p * q
                action = "".join("AB"[i] for i in asks) or "wait"
                choices.append((score, work, action))
        return max(choices, key=lambda x: (x[0], -x[1]))
    return dp(rounds, waves, UNKNOWN)


def single_wave_at_budget(cap, budget):
    """Randomize among no query, A, B or AB on the final version.

    All replies take one round, independent of the request time. The
    revision flag carries no information about the new answer, so there
    is no advantage to asking a single batch before the update.
    """
    points = []
    for mask in product((0, 1), repeat=2):
        score = F(0)
        for a, b in product((0, 1), repeat=2):
            p = F(4 if a else 1, 5) * F(2 if b else 3, 5)
            score += p * accepted(cap, (a * mask[0], b * mask[1]))
        points.append((sum(mask), score))
    # A vertex of the mixture LP uses at most two actions.
    candidates = [v for q, v in points if q <= budget]
    for (q,v), (s,w) in product(points, repeat=2):
        if q < budget < s:
            candidates.append(v + (w-v)*(budget-q)/(s-q))
    return max(candidates)


def check():
    # At 48 slots the accepted-count function has increasing marginal gains.
    assert [accepted(48, s) for s in (UNKNOWN, (1,-1), (-1,1), (1,1))] == [2,2,2,3]
    assert solve(48, F(0)) == (F(232,100), F(14,10), "B")
    assert solve(56, F(0)) == (F(288,100), F(12,10), "A")
    assert solve(56, F(3,4)) == (F(288,100), F(16,10), "B")
    assert single_wave_at_budget(48, F(14,10)) == F(2224,1000)
    assert single_wave_at_budget(56, F(12,10)) == F(2816,1000)
    for cap, r in product((48, 56, 64), (F(0), F(1,4), F(1,3), F(3,4), F(1))):
        single, adaptive = solve(cap, r, waves=1), solve(cap, r)
        assert single[0] == adaptive[0] and single[1] >= adaptive[1]
        assert solve(cap, r, rounds=1, waves=1) == solve(cap, r, rounds=1)
        if cap == 64:
            assert adaptive[:2] == (3, 0)
        if cap == 56:
            assert adaptive[1] == min(F(8,5), F(6,5) + F(9,5)*r)
        # If no alternative is possible, asking must not help.
        assert solve(cap, r, probs=(F(0),F(0)))[1] == 0


def main():
    check()
    with (ROOT / "negotiation_check.csv").open("w", newline="") as stream:
        out = csv.writer(stream, lineterminator="\n")
        out.writerow(["slots","A_revision","rounds","policy","first_action",
                      "expected_admissions","expected_requests","best_one_wave_at_same_mean_requests"])
        for cap, r, rounds in product((48,56,64), (F(0),F(1,4),F(1,3),F(3,4),F(1)), (1,2)):
            # In one round the window starts after any revision.
            for name, waves in (("none",0), ("one_wave",1), ("adaptive",2)):
                score, work, action = solve(cap, r, rounds, waves)
                out.writerow([cap, str(r), rounds, name, action, float(score), float(work),
                              float(single_wave_at_budget(cap, work))])
    with (ROOT / "ped_outcomes.csv").open() as stream:
        records = list(csv.DictReader(stream))
    for w in sorted({int(row["cpu_slots"]) for row in records}):
        times = [float(row["wall_seconds"]) for row in records if int(row["cpu_slots"]) == w]
        print(f"PED {w:2} slots: {sum(t <= 600 for t in times)}/{len(times)} within 600s,"
              f" min {min(times):.3f}s, max {max(times):.3f}s")


if __name__ == "__main__":
    main()
