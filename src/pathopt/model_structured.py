"""Independent feasibility-checked, adaptive cycle generation for algebraic models."""

from __future__ import annotations

import copy
import math

from .errors import ConfigurationError, ValidationError
from .models import SolutionProposal


class StructuredCycleGenerator:
    cooperative = True

    def __init__(self, max_cycle=4, temperature=0.0):
        if (
            type(max_cycle) is not int
            or not 2 <= max_cycle <= 16
            or type(temperature) not in (int, float)
            or not math.isfinite(temperature)
            or temperature < 0
        ):
            raise ConfigurationError(
                "structured cycles require 2..16 maximum length and finite nonnegative temperature"
            )
        self.max_cycle, self.temperature = max_cycle, temperature
        self.identity = self.point = None
        self.attempts = {str(k): 0 for k in range(2, max_cycle + 1)}
        self.accepted = dict(self.attempts)
        self.improved = dict(self.attempts)

    @property
    def diagnostics(self):
        return dict(
            strategy="feasibility_checked_cycles",
            attempts=dict(self.attempts),
            accepted=dict(self.accepted),
            improved=dict(self.improved),
            max_cycle=self.max_cycle,
            temperature=self.temperature,
        )

    def checkpoint_state(self):
        return dict(
            schema_version=1,
            identity=self.identity,
            point=copy.deepcopy(self.point),
            max_cycle=self.max_cycle,
            temperature=self.temperature,
            attempts=dict(self.attempts),
            accepted=dict(self.accepted),
            improved=dict(self.improved),
        )

    def restore_state(self, state):
        if (
            type(state.get("schema_version")) is not int
            or state["schema_version"] != 1
            or state.get("max_cycle") != self.max_cycle
            or state.get("temperature") != self.temperature
        ):
            raise ConfigurationError("incompatible structured-cycle checkpoint")
        for key in ("attempts", "accepted", "improved"):
            if (
                not isinstance(state.get(key), dict)
                or set(state[key]) != set(self.attempts)
                or any(type(v) is not int or not 0 <= v <= 10**12 for v in state[key].values())
            ):
                raise ConfigurationError("invalid cycle counters")
        if any(
            not state["improved"][k] <= state["accepted"][k] <= state["attempts"][k] for k in self.attempts
        ):
            raise ConfigurationError("inconsistent cycle counters")
        identity, point = state.get("identity"), state.get("point")
        if (identity is None) != (point is None) or (
            identity is not None
            and (
                not isinstance(identity, str)
                or len(identity) != 64
                or any(c not in "0123456789abcdef" for c in identity)
                or not isinstance(point, list)
                or any(type(v) is not int for v in point)
            )
        ):
            raise ConfigurationError("invalid cycle checkpoint binding")
        self.identity, self.point = identity, copy.deepcopy(point)
        self.attempts, self.accepted, self.improved = (
            dict(state[key]) for key in ("attempts", "accepted", "improved")
        )

    def generate(self, ctx, budget):
        from .modeling import check_schedule, evaluate_node

        data = ctx.adapter.data
        components = []
        for rule in data["rules"]:
            if rule["kind"] not in ("global_cardinality", "all_different"):
                continue
            nodes = rule["args"]
            if any(node["op"] != "variable" for node in nodes):
                continue
            indices = [node["index"] for node in nodes]
            if len(indices) >= 2 and len(set(indices)) == len(indices):
                components.append(indices)
        if not components:
            raise ConfigurationError(
                "structured cycles need direct-variable exact-count or all-different rules"
            )
        identity = ctx.problem.fingerprint
        if self.identity not in (None, identity):
            raise ConfigurationError("structured cycle problem changed; use explicit replan")
        point = self.point
        if point is not None and not check_schedule(data, point):
            raise ValidationError("invalid restored cycle assignment")
        incumbent = ctx.adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else None

        def score(p):
            return data["sense"] * float(evaluate_node(data["objective"], p))

        if incumbent is not None and (point is None or score(incumbent) > score(point)):
            point = list(incumbent)
        if point is None:
            return
        self.identity, self.point = identity, list(point)
        current = score(point)
        while not budget.expired:
            component = ctx.rng.choice(components)
            sizes = list(range(2, min(len(component), self.max_cycle) + 1))
            weights = [
                0.1
                + (1 + 4 * self.improved[str(k)] + 0.25 * self.accepted[str(k)]) / (2 + self.attempts[str(k)])
                for k in sizes
            ]
            k = ctx.rng.choices(sizes, weights=weights, k=1)[0]
            key = str(k)
            self.attempts[key] += 1
            indices = ctx.rng.sample(component, k)
            trial = list(point)
            for a, b in zip(indices, indices[1:] + indices[:1]):
                trial[b] = point[a]
            if trial == point or not check_schedule(data, trial):
                continue
            value = score(trial)
            delta = value - current
            if delta < 0 and (
                self.temperature == 0 or ctx.rng.random() >= math.exp(delta / self.temperature)
            ):
                continue
            self.accepted[key] += 1
            self.improved[key] += int(delta > 0)
            point, current = trial, value
            self.point = list(point)
            yield SolutionProposal(paths=ctx.adapter.split(point))
