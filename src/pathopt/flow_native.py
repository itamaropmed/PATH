"""Optional native permutation search; all published schedules use normal SDK validation."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from time import monotonic

from .errors import BudgetExpired, ConfigurationError, UnsupportedFeature, ValidationError
from .flow_search import completion, flow_points, flow_structure
from .models import SolutionProposal
from .native_process import json_request


def executable_path(executable=None):
    value = executable or os.environ.get("PATHOPT_FLOW_BIN") or shutil.which("pathopt-flow")
    if not value or not Path(value).is_file():
        raise ConfigurationError("build pathopt-flow and set PATHOPT_FLOW_BIN or native_executable")
    return str(value)


def native_flow(data, order, budget, seed, *, executable=None):
    structure = flow_structure(data)
    if structure is None:
        raise UnsupportedFeature("native flow search requires an exact permutation flow shop")
    checked_at = monotonic()
    flow_points(data, structure, order)
    validation_seconds = monotonic() - checked_at
    budget.check()
    search_seconds = budget.remaining - max(0.08, 3 * validation_seconds, 0.30 * budget.remaining)
    if search_seconds <= 0:
        raise BudgetExpired("insufficient time for native response validation")
    response = json_request(
        executable_path(executable),
        {
            "schema_version": 1,
            "times": structure[1],
            "order": order,
            "seed": seed,
            "workers": budget.workers,
            "time_limit_ms": max(0, int(search_seconds * 1000)),
        },
        budget,
    )
    try:
        if (
            response["schema_version"] != 1
            or response["workers"] != budget.workers
            or response["proof_scope"] != "none"
        ):
            raise ValidationError("incompatible native flow response")
        previous = completion(structure[1], order)
        if not response["improvements"]:
            raise ValidationError("native flow omitted its initial solution")
        for event in response["improvements"]:
            candidate = event["order"]
            if any(type(j) is not int for j in candidate) or sorted(candidate) != list(range(len(order))):
                raise ValidationError("invalid native permutation")
            actual = completion(structure[1], candidate)
            if type(event["objective"]) is not int or actual != event["objective"] or actual > previous:
                raise ValidationError("native flow objective disagrees with Python recurrence")
            previous = actual
        final = response["improvements"][-1]
        validated = flow_points(data, structure, final["order"])
        makespan = max(
            start + data.tasks[i].modes[mode].duration for i, (mode, start) in enumerate(validated)
        )
        if makespan != final["objective"]:
            raise ValidationError("native flow disagrees with original schedule validator")
        response["validated_solution"] = validated
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        raise ValidationError("malformed native flow response") from exc
    budget.check()
    return response


class FlowNativeGenerator:
    cooperative = True

    def __init__(self, executable=None):
        self.executable = executable_path(executable)
        self.iterations = 0
        self.calls = self.completed = self.budget_timeouts = 0

    def checkpoint_state(self):
        return {
            "iterations": self.iterations,
            "calls": self.calls,
            "completed": self.completed,
            "budget_timeouts": self.budget_timeouts,
        }

    def restore_state(self, state):
        self.iterations = state["iterations"]
        self.calls = state.get("calls", 0)
        self.completed = state.get("completed", 0)
        self.budget_timeouts = state.get("budget_timeouts", 0)

    @property
    def diagnostics(self):
        return {
            "native_flow_iterations": self.iterations,
            "native_requests": self.calls,
            "completed_native_requests": self.completed,
            "native_budget_timeouts": self.budget_timeouts,
        }

    def generate(self, ctx, budget):
        data = ctx.adapter.data
        structure = flow_structure(data)
        if structure is None:
            raise UnsupportedFeature("native flow search cannot omit variant constraints")
        indices, times = structure
        order = list(range(len(indices)))
        if ctx.incumbent and all(row[0] > 0 for row in times):
            points = ctx.adapter.reconstruct(ctx.problem, ctx.incumbent)
            order.sort(key=lambda j: points[indices[j][0]][1])
        if not ctx.incumbent:
            yield SolutionProposal(paths=ctx.adapter.split(flow_points(data, structure, order)))
        if budget.remaining < 0.12:
            return
        self.calls += 1
        try:
            response = native_flow(data, order, budget, ctx.rng.getrandbits(64), executable=self.executable)
        except BudgetExpired:
            self.budget_timeouts += 1
            return
        self.completed += 1
        self.iterations += response["iterations"]
        best = response["improvements"][-1]
        if best["objective"] < completion(times, order):
            yield SolutionProposal(paths=ctx.adapter.split(response["validated_solution"]))
