"""Describe observed best-so-far schedules, not unobserved internal search states."""

from __future__ import annotations

import itertools


def kendall_distance(previous, current):
    if (
        len(set(previous)) != len(previous)
        or len(set(current)) != len(current)
        or set(previous) != set(current)
    ):
        raise ValueError("orders must be permutations of the same unique jobs")
    positions = {job: i for i, job in enumerate(previous)}
    tree = [0] * (len(previous) + 1)
    result = 0
    for job in reversed(current):
        rank = positions[job]
        i = rank
        while i:
            result += tree[i]
            i -= i & -i
        i = rank + 1
        while i < len(tree):
            tree[i] += 1
            i += i & -i
    return result


def describe(row, reference=None):
    seconds = row["budget_s"]
    events = [e for e in row["trace"] if e["seconds"] <= seconds]
    improvements = [e for e in events if e["source"] != "common_seed"]
    times = [e["seconds"] for e in events] + [seconds]
    observed = [e for e in row.get("observed_incumbents", []) if e["seconds"] <= seconds]
    orders = {tuple(e["order"]) for e in observed if "order" in e}
    distances = [e["normalized_order_distance"] for e in observed if "normalized_order_distance" in e]
    hits = [e["seconds"] for e in events if reference is not None and e["objective"] <= reference]
    return {
        "method": row["method"],
        "seed": row["seed"],
        "score_at_budget": events[-1]["objective"] if events else None,
        "solver_returned_feasible": row.get("solver_returned_feasible"),
        "observed_improvements": len(improvements),
        "first_improvement_s": improvements[0]["seconds"] if improvements else None,
        "time_to_reference_s": hits[0] if hits else None,
        "reference": reference,
        "reference_kind": "best_observed_target_not_proven_optimum",
        "longest_observed_stall_s": max((b - a for a, b in itertools.pairwise(times)), default=None),
        "retained_distinct_incumbent_orders": len(orders),
        "max_observed_normalized_order_change": max(distances, default=None),
        "scope": "best-so-far callbacks only; rejected moves and total explored diversity are unobserved",
    }
