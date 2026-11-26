"""Convenience workflows: timed bank search and separately budgeted alpha exploration."""

from __future__ import annotations

from .calibration import CalibrationConfig, calibrate
from .engine import Optimizer
from .models import ProblemSpec, SolveConfig


def run_for(problem, seconds, *, config=None, optimizer=None, **kwargs):
    """Generate and select throughout one wall-clock budget; alpha remains a user-provided cap."""
    config = (config or SolveConfig()).model_copy(update={"time_limit_s": seconds})
    config = SolveConfig.model_validate(config.model_dump(mode="json"))
    return (optimizer or Optimizer()).solve(problem, config, full_budget=True, **kwargs)


def explore(problems, *, config=None, exploration=None, optimizer=None, validation_problems=(), cancel=None):
    """Calibrate alpha under one campaign budget; inconclusive evidence stays inconclusive."""
    if isinstance(problems, ProblemSpec):
        problems = (problems,)
    if isinstance(validation_problems, ProblemSpec):
        validation_problems = (validation_problems,)
    return calibrate(
        problems,
        config or SolveConfig(),
        exploration or CalibrationConfig(time_limit_s=60),
        optimizer=optimizer,
        validation_problems=validation_problems,
        cancel=cancel,
    )


def suggest_generators(adapter):
    """Capability-based starting points, not performance claims or tuned business parameters."""
    has = lambda name: callable(getattr(adapter, name, None))
    result = []
    if has("catalog") or has("generate_local"):
        result.append("cpsat_lns")
    if has("catalog") or has("generate_milp_local"):
        result.append("milp")
    if has("random_candidate") and has("repair"):
        result.append("random_restart")
        if has("mutate"):
            result.extend(("sa", "tabu"))
            if has("crossover"):
                result.append("ga")
    return tuple(result)
