"""Single-capacity integer knapsack: lazy block paths and optional exact native generation."""

from __future__ import annotations

import functools
import math
import os
import shutil
from pathlib import Path
from time import monotonic

from pydantic import Field, StrictInt, model_validator

from .errors import BudgetExpired, CheckpointError, ConfigurationError, ValidationError
from .models import (
    ConstraintSpec,
    KPISpec,
    ObjectiveSpec,
    PathCandidate,
    PluginSpec,
    ProblemSpec,
    SolutionProposal,
    SolveConfig,
    Spec,
    fingerprint,
)
from .native_process import json_request


class KnapsackModel(Spec):
    weights: tuple[StrictInt, ...]
    values: tuple[StrictInt, ...]
    capacity: StrictInt = Field(ge=0, le=2**50)
    block_size: StrictInt = Field(default=256, ge=1, le=10000)

    @model_validator(mode="after")
    def valid(self):
        if (
            len(self.weights) != len(self.values)
            or len(self.weights) > 100000
            or any(w < 0 or w > 2**50 for w in self.weights)
            or any(v < 0 for v in self.values)
            or sum(self.values) > 2**50
        ):
            raise ValueError("invalid dimensions, weights, values or exact objective envelope")
        return self

    def evaluate(self, selected):
        if any(type(i) is not int or not 0 <= i < len(self.weights) for i in selected) or len(
            set(selected)
        ) != len(selected):
            raise ValidationError("selected indices must be unique items")
        if sum(self.weights[i] for i in selected) > self.capacity:
            raise ValidationError("knapsack capacity violation")
        return sum(self.values[i] for i in selected)

    def greedy(self):
        positive = [
            i for i, w in enumerate(self.weights) if w > 0 and w <= self.capacity and self.values[i] > 0
        ]

        def compare(i, j):
            left = self.values[i] * self.weights[j]
            right = self.values[j] * self.weights[i]
            return (right > left) - (right < left) or i - j

        positive.sort(key=functools.cmp_to_key(compare))
        selected = [i for i, w in enumerate(self.weights) if w == 0 and self.values[i] > 0]
        room = self.capacity
        for i in positive:
            if self.weights[i] <= room:
                selected.append(i)
                room -= self.weights[i]
        return selected

    def problem(self, registry):
        adapter = KnapsackAdapter(self)
        registry.register("adapter", "knapsack_blocks", adapter)
        problem = ProblemSpec(
            id="knapsack",
            family="knapsack",
            adapter="knapsack_blocks",
            partitions=tuple(str(i) for i in range(max(1, math.ceil(len(self.weights) / self.block_size)))),
            data=adapter.data_reference,
            objective=ObjectiveSpec(kpis=(KPISpec(id="profit"),)),
            constraints=(
                ConstraintSpec(
                    id="weight", plugin="capacity", parameters={"key": "weight", "capacity": self.capacity}
                ),
            ),
        )
        return problem, adapter

    def solve(self, seconds=30, *, workers=1, seed=0, initial=None, executable=None, on_incumbent=None):
        from .engine import Optimizer
        from .registry import default_registry

        started = monotonic()
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
            raise ConfigurationError("seconds must be finite and positive")
        warm = list(initial) if initial is not None else []
        self.evaluate(warm)
        registry = default_registry()
        problem, adapter = self.problem(registry)
        generator = NativeKnapsackGenerator(self, warm, executable, started)
        registry.register("generator", "knapsack_native", lambda: generator)
        remaining = seconds - (monotonic() - started)
        if remaining <= 0:
            raise BudgetExpired("knapsack setup exhausted budget")
        result = Optimizer(registry).solve(
            problem,
            SolveConfig(
                time_limit_s=remaining,
                workers=workers,
                seed=seed,
                alpha=8 * len(problem.partitions),
                checkpoint_interval_s=min(5, max(0.2, seconds / 3)),
                selection_fraction=0.15,
                generators=(PluginSpec(name="knapsack_native"),),
            ),
            on_incumbent=on_incumbent,
            full_budget=False,
        )
        extra = {
            "elapsed_s": monotonic() - started,
            "diagnostics": dict(result.diagnostics, native_knapsack=generator.diagnostics),
        }
        if result.selected:
            actual = self.evaluate(adapter.reconstruct(problem, result.selected))
            if result.objective is None or actual != result.objective.value:
                raise ValidationError("assembled knapsack objective mismatch")
            if generator.complete and not result.errors:
                if actual > generator.upper_bound:
                    raise ValidationError("native upper bound violated by bank solution")
                if actual == generator.upper_bound:
                    extra.update(
                        proof_scope="global",
                        bound=float(actual),
                        phase_optimal=(True,),
                    )
        extra["elapsed_s"] = monotonic() - started
        if extra.get("proof_scope") == "global":
            extra["diagnostics"]["global_proof_time_s"] = extra["elapsed_s"]
        return result.model_copy(update=extra)


class KnapsackAdapter:
    version = "1"

    def __init__(self, model):
        self.model = model.model_copy(deep=True)
        self.data_reference = {
            "instance_sha256": fingerprint(self.model.model_dump(mode="json")),
            "items": len(self.model.weights),
            "block_size": self.model.block_size,
            "capacity": self.model.capacity,
        }

    def validate_problem(self, problem):
        expected = tuple(
            str(i) for i in range(max(1, math.ceil(len(self.model.weights) / self.model.block_size)))
        )
        if (
            problem.partitions != expected
            or problem.family != "knapsack"
            or problem.adapter_version != self.version
        ):
            raise ConfigurationError("knapsack partition/schema mismatch")
        if problem.data != self.data_reference:
            raise ConfigurationError("knapsack adapter/model mismatch")

    def split(self, selected):
        self.model.evaluate(selected)
        groups = [[] for _ in range(max(1, math.ceil(len(self.model.weights) / self.model.block_size)))]
        for i in selected:
            groups[i // self.model.block_size].append(i)
        return tuple(
            PathCandidate(
                partition=str(j),
                payload={"selected": sorted(ids)},
                metrics={"profit": sum(self.model.values[i] for i in ids)},
                usage={"weight": sum(self.model.weights[i] for i in ids)},
            )
            for j, ids in enumerate(groups)
        )

    def validate_candidate(self, problem, path):
        try:
            j = int(path.partition)
            ids = path.payload["selected"]
            if (
                str(j) != path.partition
                or path.partition not in problem.partitions
                or set(path.payload) != {"selected"}
                or path.tasks
            ):
                return ["invalid block path"]
            if any(type(i) is not int or i // self.model.block_size != j for i in ids):
                return ["item outside its block"]
            self.model.evaluate(ids)
            if path.metrics != {"profit": sum(self.model.values[i] for i in ids)} or path.usage != {
                "weight": sum(self.model.weights[i] for i in ids)
            }:
                return ["incorrect knapsack path metrics"]
            return []
        except ValueError, KeyError, TypeError, ValidationError:
            return ["invalid knapsack candidate"]

    def reconstruct(self, problem, selected):
        return sorted(i for path in selected for i in path.payload["selected"])

    def validate_solution(self, problem, selected, budget):
        if len(selected) != len(problem.partitions) or {p.partition for p in selected} != set(
            problem.partitions
        ):
            return ["exactly one path per block is required"]
        for path in selected:
            budget.check()
            errors = self.validate_candidate(problem, path)
            if errors:
                return errors
        try:
            self.model.evaluate(self.reconstruct(problem, selected))
        except ValidationError as exc:
            return [str(exc)]
        return []


class NativeKnapsackGenerator:
    cooperative = True

    def __init__(self, model, initial, executable=None, started=None):
        self.model = model.model_copy(deep=True)
        self.initial = list(initial)
        self.started = started or monotonic()
        value = executable or os.environ.get("PATHOPT_KNAPSACK_BIN") or shutil.which("pathopt-knapsack")
        if not value or not Path(value).is_file():
            raise ConfigurationError("build pathopt-knapsack and set PATHOPT_KNAPSACK_BIN or executable")
        self.executable = str(value)
        self.complete = False
        self.delivered = False
        self.pending = None
        self.upper_bound = None
        self.calls = 0
        self.algorithm = None
        self.proof_time_s = None

    @property
    def exhausted(self):
        return self.complete and self.delivered

    @property
    def diagnostics(self):
        return {
            "calls": self.calls,
            "complete": self.complete,
            "upper_bound": self.upper_bound,
            "algorithm": self.algorithm,
            "native_certificate_time_s": self.proof_time_s,
        }

    def checkpoint_state(self):
        return {
            "model": fingerprint(self.model.model_dump(mode="json")),
            "selected": list(self.initial),
            "calls": self.calls,
        }

    def restore_state(self, state):
        if (
            state.get("model") != fingerprint(self.model.model_dump(mode="json"))
            or type(state.get("calls")) is not int
            or state["calls"] < 0
        ):
            raise CheckpointError("knapsack checkpoint is incompatible")
        selected = state.get("selected")
        if not isinstance(selected, list):
            raise CheckpointError("invalid knapsack checkpoint selection")
        try:
            self.model.evaluate(selected)
        except ValidationError as exc:
            raise CheckpointError(str(exc)) from exc
        self.initial = list(selected)
        self.calls = state["calls"]
        # Resume from a validated feasible solution; never trust a serialized proof claim.
        self.complete = False
        self.delivered = False
        self.pending = None
        self.upper_bound = None
        self.algorithm = None
        self.proof_time_s = None

    def generate(self, ctx, budget):
        if self.pending is not None:
            yield SolutionProposal(paths=ctx.adapter.split(self.pending))
            # A consumer that drops an expired yield never resumes here. Keep it
            # pending until the next slice rather than silently exhausting search.
            self.pending = None
            self.delivered = self.complete
            if self.complete:
                return
        warm = ctx.adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else self.initial
        if self.model.evaluate(self.initial) > self.model.evaluate(warm):
            warm = self.initial
        yield SolutionProposal(paths=ctx.adapter.split(warm))
        if budget.remaining < 0.05:
            return
        self.calls += 1
        try:
            r = json_request(
                self.executable,
                dict(
                    schema_version=1,
                    weights=self.model.weights,
                    values=self.model.values,
                    capacity=self.model.capacity,
                    selected=warm,
                    time_limit_ms=max(0, int((budget.remaining * 0.7 - 0.02) * 1000)),
                ),
                budget,
            )
        except BudgetExpired:
            return
        actual = self.model.evaluate(r["selected"])
        if (
            r.get("schema_version") != 1
            or type(r.get("objective")) is not int
            or actual != r["objective"]
            or actual < self.model.evaluate(warm)
        ):
            raise ValidationError("native knapsack objective mismatch")
        if (
            type(r.get("complete")) is not bool
            or type(r.get("upper_bound")) is not int
            or not actual <= r["upper_bound"] <= sum(self.model.values)
        ):
            raise ValidationError("invalid native knapsack bound")
        if (
            r["algorithm"] not in ("fractional_bound", "capacity_dp", "dual_core_branch_bound")
            or r["complete"]
            and r["upper_bound"] != actual
        ):
            raise ValidationError("incompatible exact knapsack response")
        budget.check()
        self.initial = list(r["selected"])
        self.complete, self.upper_bound, self.algorithm = r["complete"], r["upper_bound"], r["algorithm"]
        if self.complete:
            self.proof_time_s = monotonic() - self.started
        self.pending = list(r["selected"])
        yield SolutionProposal(paths=ctx.adapter.split(self.pending))
        self.pending = None
        self.delivered = self.complete


def read_knapsack(path):
    values = [int(v) for v in Path(path).read_text().split()]
    if not values or values[0] < 0 or len(values) != 2 * values[0] + 2:
        raise ValueError("invalid knapsack item count or trailing values")
    n = values[0]
    return KnapsackModel(
        weights=tuple(values[1 : 1 + n]), values=tuple(values[1 + n : 1 + 2 * n]), capacity=values[-1]
    )
