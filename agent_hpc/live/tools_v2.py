"""Provide measured tool outputs, never the label of a winning action."""

import numpy as np
from scipy.sparse.csgraph import reverse_cuthill_mckee


def schedules(occupancy, profile):
    elapsed = {
        "keep": occupancy + profile["cpu"],
        "ask": max(occupancy, profile["gpu"]),
    }
    return {"estimated_pair_finish_us": {k: round(v * 1e6) for k, v in elapsed.items()}}


def inspect_sparse(mat):
    p = reverse_cuthill_mckee(mat)
    native, other = mat.nonzero(), mat[p, :][:, p].nonzero()
    return {
        "native_bandwidth": int(np.max(np.abs(native[0] - native[1]))),
        "rcm_bandwidth": int(np.max(np.abs(other[0] - other[1]))),
    }


HPC_PROMPT = "You are deciding whether to spend a request before the reserved dispatch. A scheduling tool returned both completion forecasts in integer microseconds. Minimize the estimated pair completion time. Choose ask when its value is smaller. Otherwise choose keep. Ties keep. Both actions are authorized."
B_PROMPT = "As application B choose the components of a sparse FP64 GPU QR plan. QR is registered for square systems. Use the actual measured bandwidths to weigh an RCM reorder against the extra work. Choose row scaling if row norms span many orders of magnitude. Decline only if infeasible. The original RHS and 1e-7 relative residual are immutable."
