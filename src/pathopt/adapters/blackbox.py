from __future__ import annotations

import math

from ..errors import ConfigurationError
from ..models import PathCandidate


def branin(point):
    x, y = point
    return {
        "cost": (y - 5.1 * x * x / (4 * math.pi**2) + 5 * x / math.pi - 6) ** 2
        + 10 * (1 - 1 / (8 * math.pi)) * math.cos(x)
        + 10
    }


def hosaki(point):
    x, y = point
    # A signed objective is represented as a gain on the negative function, not a negative penalty.
    return {"utility": -(1 - 8 * x + 7 * x * x - 7 * x**3 / 3 + x**4 / 4) * y * y * math.exp(-y)}


class BlackBoxAdapter:
    """Single decision-block adapter for deterministic user-defined numerical/simulation objectives.

    evaluator(point) returns raw KPI values. For stochastic simulation, provide a deterministic
    sample-average evaluator with fixed common seeds and include that policy in adapter_version.
    """

    version = "1"

    def __init__(self, evaluator=None):
        self.evaluator = evaluator
        self.budget = None

    def bind_budget(self, budget):
        self.budget = budget

    def function(self, problem):
        if self.evaluator:
            return self.evaluator
        name = problem.data.get("function")
        functions = {"branin": branin, "hosaki": hosaki}
        if name not in functions:
            raise ConfigurationError("unknown black-box evaluator; register an adapter with a callable")
        return functions[name]

    def validate_problem(self, problem):
        if problem.adapter_version != self.version:
            raise ConfigurationError("unsupported black-box adapter version")
        if problem.partitions != ("decision",) or not problem.data.get("bounds"):
            raise ConfigurationError("black-box adapter requires one decision partition and bounds")
        if any(not math.isfinite(x) or not math.isfinite(y) or x >= y for x, y in problem.data["bounds"]):
            raise ConfigurationError("finite ordered bounds required")
        self.function(problem)

    def candidate(self, problem, point):
        if self.budget:
            self.budget.check()
        value = self.function(problem)(tuple(point))
        if self.budget:
            self.budget.check()
        return PathCandidate(partition="decision", payload={"point": list(point)}, metrics=value)

    def validate_candidate(self, problem, path):
        point = path.payload.get("point", [])
        bounds = problem.data["bounds"]
        if len(point) != len(bounds) or any(not a <= x <= b for x, (a, b) in zip(point, bounds)):
            return ["point is outside declared bounds"]
        expected = self.function(problem)(tuple(point))
        return [] if path.metrics == expected else ["black-box KPI mismatch"]

    def validate_solution(self, problem, selected, budget):
        budget.check()
        return self.validate_candidate(problem, selected[0])

    def reconstruct(self, problem, selected):
        return selected[0].payload if selected else None

    def random_candidate(self, problem, partition, rng):
        return self.candidate(problem, [rng.uniform(a, b) for a, b in problem.data["bounds"]])

    def mutate(self, problem, path, rng):
        return self.candidate(
            problem,
            [
                min(b, max(a, x + rng.gauss(0, (b - a) * 0.1)))
                for x, (a, b) in zip(path.payload["point"], problem.data["bounds"])
            ],
        )

    def crossover(self, problem, a, b, rng):
        t = rng.random()
        return self.candidate(
            problem, [t * x + (1 - t) * y for x, y in zip(a.payload["point"], b.payload["point"])]
        )

    def repair(self, problem, path, rng):
        return None if self.validate_candidate(problem, path) else path

    def refresh_candidate(self, problem, path):
        try:
            return self.candidate(problem, path.payload["point"])
        except ValueError, KeyError:
            return None
