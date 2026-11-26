from __future__ import annotations

import math
from collections import Counter

from .errors import ConfigurationError, ValidationError
from .models import ObjectiveReport


def normalize_rank(value) -> tuple[float, ...]:
    """Validate a scalar or lexicographic candidate rank before comparing candidates."""
    try:
        rank = tuple(float(v) for v in value) if isinstance(value, (tuple, list)) else (float(value),)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValidationError("candidate rank must contain finite numbers") from exc
    if not rank or not all(math.isfinite(v) for v in rank):
        raise ValidationError("candidate rank must be nonempty and finite")
    return rank


def validate_capabilities(problem, registry):
    for s in problem.constraints:
        registry.require_version("constraint", s.plugin, s.version)
        plugin = registry.get("constraint", s.plugin)
        plugin.validate_spec(s)
    soft = {c.metric for c in problem.constraints if c.kind == "soft"}
    for k in problem.objective.kpis:
        if k.scope == "global" and k.id not in soft:
            if not k.plugin:
                raise ConfigurationError(f"global KPI {k.id} needs an evaluator plugin")
            registry.get("metric", k.plugin)


def validate_candidate(problem, path, adapter, registry):
    errors = list(adapter.validate_candidate(problem, path))
    if path.partition not in problem.partitions:
        errors.append("unknown partition " + path.partition)
    for k in problem.objective.kpis:
        if k.scope == "path" and k.id not in path.metrics:
            errors.append("missing path KPI " + k.id)
        elif k.scope == "path" and k.role == "penalty" and path.metrics[k.id] < 0:
            errors.append("penalty is negative: " + k.id)
    for s in problem.constraints:
        if s.scope == "path" and s.kind == "hard":
            if registry.get("constraint", s.plugin).violation(problem, (path,), s):
                errors.append("hard local constraint " + s.id)
    return errors


def validate_selection(problem, selected, adapter, registry, budget):
    budget.check()
    errors = []
    if Counter(p.partition for p in selected) != Counter(problem.partitions):
        errors.append("select exactly one path for every partition")
    for path in selected:
        budget.check()
        errors.extend(validate_candidate(problem, path, adapter, registry))
    for s in problem.constraints:
        budget.check()
        if s.kind == "hard" and s.scope == "global":
            if registry.get("constraint", s.plugin).violation(problem, selected, s):
                errors.append("hard global constraint " + s.id)
    if not errors:
        errors.extend(adapter.validate_solution(problem, selected, budget))
    budget.check()
    return errors


def evaluate(problem, selected, registry):
    raw = {}
    soft = {s.metric: s for s in problem.constraints if s.kind == "soft"}
    for k in problem.objective.kpis:
        if k.scope == "path":
            try:
                raw[k.id] = sum(p.metrics[k.id] for p in selected)
            except KeyError as e:
                raise ValidationError(f"missing KPI {k.id}") from e
        elif k.id in soft:
            s = soft[k.id]
            plugin = registry.get("constraint", s.plugin)
            raw[k.id] = (
                sum(plugin.violation(problem, (p,), s) for p in selected)
                if s.scope == "path"
                else plugin.violation(problem, selected, s)
            )
        else:
            raw[k.id] = registry.get("metric", k.plugin).evaluate(problem, selected, k.parameters)
        if not math.isfinite(raw[k.id]) or (k.role == "penalty" and raw[k.id] < -1e-9):
            raise ValidationError(f"invalid value for KPI {k.id}: {raw[k.id]}")

    def parts(weights):
        return {
            k.id: (1 if k.role == "gain" else -1) * weights.get(k.id, 0) * raw[k.id] / k.scale
            for k in problem.objective.kpis
            if k.role != "report"
        }

    stages = problem.objective.stages
    values = tuple(sum(parts(s.weights).values()) for s in stages)
    contribution = parts(stages[-1].weights)
    return ObjectiveReport(
        raw=raw,
        contributions=contribution,
        constant=problem.objective.constant,
        value=sum(contribution.values()) + problem.objective.constant,
        phase_values=values,
    )


def better(a, b, tolerance=1e-8):
    if b is None:
        return True
    for x, y in zip(a.phase_values, b.phase_values):
        if abs(x - y) > tolerance:
            return x > y
    return False
