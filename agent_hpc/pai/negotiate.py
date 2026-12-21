"""Policy under test. LangGraph coordinates; CP-SAT generates the tenant's next batch."""

from itertools import combinations
from time import perf_counter
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from ortools.sat.python import cp_model


def use(rows):
    return [sum(row[i] for row in rows) for i in (2, 3)]


def fits(demand, cap):
    return all(x <= y for x, y in zip(demand, cap, strict=True))


def remaining(cap, rows):
    return [x - y for x, y in zip(cap, use(rows), strict=True)]


class Request(TypedDict, total=False):
    private: list
    cap: list
    must: list
    reply: list
    model: bool
    inference: dict


def solve(req):
    """Maximize number of launches, breaking ties by sum of queue ranks."""
    items = [j for j in req["private"] if fits(j[2:4], req["cap"])]
    n = len(items)
    model = cp_model.CpModel()
    take = [model.new_bool_var(str(j[0])) for j in items]
    for k in (0, 1):
        model.add(sum(j[2 + k] * x for j, x in zip(items, take)) <= req["cap"][k])
    for key in req["must"]:
        model.add(take[next(i for i, j in enumerate(items) if j[0] == key)] == 1)
    tool, log = "fifo", {}
    if req.get("model"):
        from local_model import choose_tool

        tool, log = choose_tool(req)
    costs = (
        list(range(n))
        if tool == "fifo"
        else [j[3 if tool == "min_cpu" else 2] for j in items]
    )
    base = n * n + 1 if tool == "fifo" else sum(costs) + 1
    model.maximize(sum((base - i) * x for i, x in zip(costs, take)))
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    if solver.solve(model) != cp_model.OPTIMAL:
        raise RuntimeError("No proven optimum")
    return {
        "inference": log,
        "reply": [j[0] for j, x in zip(items, take) if solver.value(x)],
    }


tenant = (
    StateGraph(Request)
    .add_node("plan", solve)
    .add_edge(START, "plan")
    .add_edge("plan", END)
    .compile()
)


def proposals(queue, cap, rank):
    # FIFO anchor for each user. No duration or estimated runtimes are accessible.
    groups = {}
    for j in queue:
        if fits(j[2:4], cap):
            groups.setdefault(j[1], []).append(j)
    stats = [(u, rows[0], len(rows), use(rows)) for u, rows in groups.items()]
    if rank == "pressure":
        stats.sort(key=lambda x: -x[2])
    for a, b in combinations(stats, 2):
        if not fits(use([a[1], b[1]]), cap):
            continue
        if fits([x + y for x, y in zip(a[3], b[3])], cap):
            continue
        yield [a, b]


class State(TypedDict, total=False):
    cap: list
    rank: str
    mode: str
    options: list
    choice: int
    query_a: list
    query_b: list
    reply_a: list
    reply_b: list
    selected: list
    llm: dict
    inference_a: dict
    inference_b: dict


def choose(s):
    idx, log = 0, {}
    if s["rank"] == "qwen":
        from local_model import choose_pair

        idx, log = choose_pair(s["cap"], s["options"])
    _, b = s["options"][idx]
    return {"choice": idx, "query_a": remaining(s["cap"], [b[1]]), "llm": log}


def ask_b(s):
    a, _ = s["options"][s["choice"]]
    protected = s["reply_a"] if s["mode"] == "adaptive" else [a[1]]
    return {"query_b": remaining(s["cap"], protected)}


def reconcile(s):
    # In the simultaneous policy, admit B's returned jobs in order while they fit.
    # Unselected jobs stay in the simulator's original FIFO backfill.
    picks = list(s["reply_a"])
    free = remaining(s["cap"], picks)
    for j in s["reply_b"]:
        if fits(j[2:4], free):
            picks.append(j)
            free = remaining(free, [j])
    assert fits(use(picks), s["cap"])
    return {"selected": [j[0] for j in picks]}


def reorder(queue, capacity, policy):
    """Two tenants per negotiation, one generation per tenant in both policies."""
    rank, mode = policy.split("_")
    assert rank in ("fifo", "pressure", "qwen") and mode in (
        "parallel",
        "adaptive",
        "menu",
    )
    start = perf_counter()
    options = list(proposals(queue, capacity, rank))
    if rank == "qwen" and options:
        # Compare FIFO and backlog-first shortlists, both orders. No arbitrary tenant IDs.
        first = options[0]
        busy = next(proposals(queue, capacity, "pressure"))
        options = [first, first[::-1], busy, busy[::-1]]
    if not options:
        return [], {"status": "no_pair", "selected": []}

    # Only the chosen user's pending rows enter that invocation of the submission subgraph.
    def respond(s, side):
        u, anchor, *_ = s["options"][s["choice"]][int(side == "b")]
        jobs = [j for j in queue if j[1] == u]
        limit = s["query_" + side]
        ans = tenant.invoke(
            {
                "private": jobs,
                "cap": limit,
                "must": [anchor[0]],
                "model": rank == "qwen",
            }
        )
        ids = ans["reply"]
        subset = set(ids)
        rows = [j for j in jobs if j[0] in subset]
        assert ids == [j[0] for j in rows] and anchor in rows and fits(use(rows), limit)
        return {"reply_" + side: rows, "inference_" + side: ans["inference"]}

    def menu(s):
        a, b = s["options"][s["choice"]]
        jobs = [j for j in queue if j[1] in (a[0], b[0])]
        return {
            "selected": solve(
                {"private": jobs, "cap": s["cap"], "must": [a[1][0], b[1][0]]}
            )["reply"]
        }

    graph = StateGraph(State)
    graph.add_node("choose", choose).add_edge(START, "choose")
    if mode == "menu":
        graph.add_node("central", menu).add_edge("choose", "central").add_edge(
            "central", END
        )
    else:
        graph.add_node("tenant_a", lambda s: respond(s, "a"))
        graph.add_node("ask_b", ask_b)
        graph.add_node("tenant_b", lambda s: respond(s, "b"))
        graph.add_node("commit", reconcile).add_edge("commit", END)
        graph.add_edge("choose", "tenant_a").add_edge("ask_b", "tenant_b")
        if mode == "adaptive":
            graph.add_edge("tenant_a", "ask_b").add_edge("tenant_b", "commit")
        else:
            graph.add_edge("choose", "ask_b").add_edge(
                ["tenant_a", "tenant_b"], "commit"
            )
    s = graph.compile().invoke(
        {"rank": rank, "mode": mode, "cap": capacity, "options": options}
    )
    opts = s.pop("options")
    s.update(
        status="ok",
        elapsed_s=perf_counter() - start,
        option_count=len(opts),
        pair=opts[s["choice"]],
    )
    return s["selected"], s
