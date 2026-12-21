"""Finite authorization and scheduling rules for a paired, non-preemptive experiment."""

import itertools
from dataclasses import dataclass

CELLS = ("00", "01", "10", "11")
ARMS = (
    *CELLS,
    "original",
    "anticipate_gpu",
    "masked",
    "callback",
    "all_known",
    "both_probes",
    "guarded",
)
LANES = ("cpu", "gpu")


@dataclass(frozen=True)
class Offer:
    case: str
    lane: str
    mode: str
    plan_id: str
    status: str
    cost: float
    inference: float = 0.0


def authorized(offer, ready, reply_by, confirm_by, opening, confirm_s):
    if offer.status != "offered":
        return offer.status
    if ready > reply_by:
        return "reply_expired"
    if ready + confirm_s > confirm_by:
        return "confirmation_expired"
    if ready + confirm_s > opening:
        return "started"
    return "accepted"


class Ledger:
    """One writer per simulated round. No dispatch on stale evidence or a partial group."""

    def __init__(self, contracts):
        self.contracts = contracts
        self.started = set()
        self.commits = {}

    def commit(self, key, group, now):
        group = tuple(group)
        if key in self.commits:
            return self.commits[key] == group
        sessions = {r[0] for r in group}
        if sessions != set(self.contracts) or len(sessions) != len(group):
            return False
        for session, version, evidence, plan, approved, until in group:
            v, e, allowed = self.contracts[session]
            if (
                session in self.started
                or version != v
                or evidence != e
                or plan not in allowed
                or not approved
                or now > until
            ):
                return False
        self.commits[key] = group
        self.started.update(sessions)
        return True


def score(a, b, first_b, prior, window):
    ta, tb = prior[a.case][a.lane], prior[b.case][b.lane]
    if a.lane == b.lane:
        if first_b:
            ta += tb
        else:
            tb += ta
    return (int(ta <= window) + int(tb <= window), -max(ta, tb), -ta - tb)


def select(menus, prior, window):
    # Existing plans win exact ties. No counterfactual outcome is reachable here.
    candidates = itertools.product(*menus, [False, True])
    return max(candidates, key=lambda c: score(*c, prior, window))


def schedule(
    a, b, arm, menu, opening, window, offers, prior, cluster, planner, decisions, cfg
):
    assert arm in ARMS and a != b and menu in ("cpu", "both")

    def get(c, lane, mode):
        o = offers[c, lane, mode]
        assert (o.case, o.lane, o.mode) == (c, lane, mode)
        return o

    confirm = cfg["confirmation_s"]
    known_a = [get(a, "cpu", "published")]
    known_b = [get(b, "cpu", "published")]
    if arm == "all_known":
        known_a.append(get(a, "gpu", "published"))
    if menu == "both" or arm == "all_known":
        known_b.append(get(b, "gpu", "published"))
    assert all(p.status == "offered" for p in known_a + known_b)
    accepted = [known_a.copy(), known_b.copy()]
    events = []
    model_time = 0.0
    requests = 0
    spent = 0.0

    def ask(who, proposal, start):
        nonlocal model_time, requests, spent
        ready = start + proposal.cost
        status = authorized(proposal, ready, opening, opening, opening, confirm)
        events.append(
            {
                "who": who,
                "lane": proposal.lane,
                "start": start,
                "ready": ready,
                "status": status,
                "id": proposal.plan_id,
            }
        )
        requests += 1
        spent += proposal.cost
        model_time += proposal.inference
        if status == "accepted" and proposal.plan_id not in {
            p.plan_id for p in accepted[who]
        }:
            accepted[who].append(proposal)
        return ready, status

    direction = "none"
    reason = "no_query"
    available = "unknown"
    decision_s = 0.0
    skip = arm == "guarded" and opening < cfg["estimated_request_s"][planner] + confirm
    if skip:
        reason = "too_late_to_start"
    if arm not in ("original", "all_known") and not skip:
        # A's request is identical across the four cells. The original CPU path stays queued.
        ta, sa = ask(0, get(a, "gpu", planner), 0.0)
        if arm not in ("00", "10"):
            update = arm in ("11", "callback", "guarded", "masked")
            start = ta if update else model_time
            # Model calls share one inference worker. Rule-only requests may be simultaneous.
            if update and ta > opening:
                reason = "A_pending_at_open"
            else:
                if update:
                    if arm == "masked":
                        # Same arrival and costs. Substitute the pre-query forecast for A's reply.
                        forecast = known_a + [get(a, "gpu", "published")]
                        available = select((forecast, known_b), prior, window)[0].lane
                    elif arm == "callback":
                        available = "gpu" if sa == "accepted" else "cpu"
                    else:
                        # Regret of reserving A's offered lane is assessed against the queued plans.
                        available = select(accepted, prior, window)[0].lane
                if arm == "anticipate_gpu":
                    direction = "gpu"
                elif arm == "both_probes":
                    direction = "both"
                elif arm == "callback" or cluster == "rule":
                    direction = "gpu" if available == "cpu" else "cpu"
                else:
                    direction, decision_s = decisions[available]
                    spent += decision_s
                    model_time += decision_s
                start += decision_s
                reason = "asked"
                if direction not in (*LANES, "both"):
                    reason = "declined"
                elif start >= opening:
                    reason = "no_time"
                elif arm == "guarded" and (
                    any(p.lane == direction for p in known_b)
                    or start + cfg["estimated_request_s"][planner] + confirm > opening
                ):
                    reason = "known_or_too_late"
                else:
                    for lane in LANES if direction == "both" else (direction,):
                        new = get(b, lane, planner)
                        ask(1, new, start)
                        start += new.inference
    default = select((known_a, known_b), prior, window)
    choice = select(accepted, prior, window)
    delta = score(*choice, prior, window) > score(*default, prior, window)
    if not delta:
        choice = default
    # Atomic authorization before handing the selected pair to the simulator.
    contracts = {
        i: (1, 1, {p.plan_id for p in options}) for i, options in enumerate(accepted)
    }
    tx = Ledger(contracts)
    if not tx.commit(
        "round",
        [(i, 1, 1, p.plan_id, True, opening) for i, p in enumerate(choice[:2])],
        opening,
    ):
        raise ValueError("authorization conflict")
    visible = [p.plan_id for p in known_b]
    return choice, {
        "direction": direction,
        "observed": available,
        "reason": reason,
        "attempts": requests,
        "model_s": model_time,
        "planning_s": spent,
        "decision_s": decision_s,
        "expired": sum("expired" in e["status"] for e in events),
        "refused": sum(e["status"] in ("invalid", "declined") for e in events),
        "new_b": int(any(o.plan_id not in visible for o in accepted[1])),
        "used_new_b": int(choice[1].plan_id not in visible),
        "novel_recipe_b": int(
            choice[1].plan_id != get(b, choice[1].lane, "published").plan_id
        ),
        "changed": int(delta),
        "events": events,
    }
