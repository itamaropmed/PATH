"""Small function-based entry points for user-owned adapters and any search algorithm."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .errors import ConfigurationError, UnsupportedFeature


@dataclass
class AdapterFunctions:
    validate_problem: Callable
    validate_candidate: Callable
    validate_solution: Callable
    reconstruct: Callable
    random_candidate: Callable | None = None
    mutate: Callable | None = None
    crossover: Callable | None = None
    repair: Callable | None = None
    generate_local: Callable | None = None
    generate_milp_local: Callable | None = None
    candidate_score: Callable | None = None
    refresh_candidate: Callable | None = None
    version: str = "1"

    def __post_init__(self):
        self.require("validate_problem", "validate_candidate", "validate_solution", "reconstruct")

    def require(self, *names):
        missing = [name for name in names if not callable(getattr(self, name, None))]
        if missing:
            raise UnsupportedFeature("adapter needs operators: " + ", ".join(missing))


class FunctionGenerator:
    def __init__(self, function, *, cooperative=False, stateless=False):
        self.function, self.cooperative, self.stateless = function, cooperative, stateless

    def generate(self, context, budget):
        yield from self.function(context, budget)


def register_generator_function(
    registry, name: str, function: Callable[..., Any], *, cooperative=False, stateless=False, version="1"
):
    """Register a callback yielding candidates. Non-cooperative functions run in a spawned process.

    Declare stateless only when checkpointing needs no closure/optimizer state. Stateful algorithms should
    implement PathGenerator with checkpoint_state/restore_state instead.
    """
    if not callable(function):
        raise ConfigurationError("generator function must be callable")
    registry.register(
        "generator",
        name,
        lambda **settings: FunctionGenerator(
            lambda ctx, budget: function(ctx, budget, **settings),
            cooperative=cooperative,
            stateless=stateless,
        ),
        version=version,
    )
    return registry
