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


def anytime_metrics(row, target, *, maximize=False):
    """Integrate observed best-so-far gap; target is external and need not be a proven optimum.

    Until the first validated observation, gap is one. Thereafter it is normalized by
    the initial observation's distance to target. No interpolation invents improvements.
    """
    import math

    seconds = row["budget_s"]
    if not math.isfinite(seconds) or seconds <= 0 or not math.isfinite(target):
        raise ValueError("finite positive budget and finite target required")
    events = sorted(
        (
            e
            for e in row.get("trace", [])
            if math.isfinite(e["seconds"]) and 0 <= e["seconds"] <= seconds and math.isfinite(e["objective"])
        ),
        key=lambda e: e["seconds"],
    )
    if not events:
        return {
            "normalized_gap_integral": 1.0,
            "time_to_target_s": None,
            "first_improvement_s": None,
            "score_at_budget": None,
            "improvements": 0,
        }
    sign = -1 if maximize else 1
    initial = sign * events[0]["objective"]
    reference = sign * target
    scale = max(abs(initial - reference), 1e-12)
    best, previous, gap, area = float("inf"), 0.0, 1.0, 0.0
    first = hit = None
    improvements = 0
    for event in events:
        now, value = event["seconds"], sign * event["objective"]
        area += (now - previous) * gap
        previous = now
        if value < best:
            if best != float("inf"):
                improvements += 1
                if first is None:
                    first = now
            best = value
        gap = max(0.0, (best - reference) / scale)
        if hit is None and best <= reference + 1e-9:
            hit = now
    area += (seconds - previous) * gap
    return {
        "normalized_gap_integral": area / seconds,
        "time_to_target_s": hit,
        "first_improvement_s": first,
        "score_at_budget": sign * best,
        "improvements": improvements,
    }
