"""Weighted Max-Cut: strict public reader, incremental native proposals, global bank selection."""

from __future__ import annotations

import os
import math
from pathlib import Path
from time import monotonic

from pydantic import Field, StrictInt, model_validator

from .errors import BudgetExpired, ConfigurationError, ValidationError
from .models import PathCandidate, PluginSpec, SolutionProposal, SolveConfig, Spec
from .native_process import json_request


class MaxCutModel(Spec):
    vertices: StrictInt = Field(ge=1, le=100_000)
    edges: tuple[tuple[StrictInt, StrictInt, StrictInt], ...]

    @model_validator(mode="after")
    def valid_graph(self):
        if len(self.edges) > 2_000_000 or any(
            a == b or not 0 <= a < self.vertices or not 0 <= b < self.vertices for a, b, w in self.edges
        ):
            raise ValueError("invalid graph edge or size")
        if sum(abs(w) for _, _, w in self.edges) > 2**50:
            raise ValueError("graph objective exceeds exact SDK numerical envelope")
        return self

    def evaluate(self, sides):
        if len(sides) != self.vertices or any(type(s) is not int or s not in (0, 1) for s in sides):
            raise ValidationError("one binary side per vertex required")
        return sum(w for a, b, w in self.edges if sides[a] != sides[b])

    def problem(self):
        from .templates import build

        return build(
            "max_cut",
            {
                "nodes": [str(i) for i in range(self.vertices)],
                "edges": [(str(a), str(b), w) for a, b, w in self.edges],
            },
        )

    def solve(
        self,
        seconds=60,
        *,
        workers=8,
        seed=0,
        initial=None,
        executable=None,
        on_incumbent=None,
        warmup_seconds=None,
    ):
        from .engine import Optimizer
        from .registry import default_registry

        started = monotonic()
        if (
            isinstance(seconds, bool)
            or not isinstance(seconds, (int, float))
            or not math.isfinite(seconds)
            or seconds <= 0
        ):
            raise ConfigurationError("seconds must be finite and positive")
        initial = tuple(initial) if initial is not None else (0,) * self.vertices
        self.evaluate(initial)
        registry = default_registry()
        registry.register(
            "generator",
            "maxcut_native",
            lambda warmup_seconds=None: NativeCutGenerator(self, initial, executable, warmup_seconds),
        )
        problem = self.problem()
        remaining = seconds - (monotonic() - started)
        if remaining <= 0:
            raise BudgetExpired("graph setup exhausted the solve budget")
        return Optimizer(registry).solve(
            problem,
            SolveConfig(
                time_limit_s=remaining,
                workers=workers,
                seed=seed,
                alpha=2 * self.vertices,
                checkpoint_interval_s=min(3, max(0.2, seconds / 4)),
                selection_fraction=0.15,
                generators=(PluginSpec(name="maxcut_native", parameters={"warmup_seconds": warmup_seconds}),),
            ),
            full_budget=True,
            on_incumbent=on_incumbent,
        )


def read_maxcut(path):
    values = [int(v) for v in Path(path).read_text().split()]
    if len(values) < 2:
        raise ValueError("missing graph header")
    n, m = values[:2]
    if m < 0 or len(values) != 2 + 3 * m:
        raise ValueError("graph edge count differs from header")
    return MaxCutModel(
        vertices=n,
        edges=tuple((values[i] - 1, values[i + 1] - 1, values[i + 2]) for i in range(2, len(values), 3)),
    )


class NativeCutGenerator:
    cooperative = True

    def __init__(self, graph, initial, executable=None, warmup_seconds=None):
        self.graph, self.initial = graph, initial
        if warmup_seconds is not None and (
            isinstance(warmup_seconds, bool)
            or not isinstance(warmup_seconds, (int, float))
            or not math.isfinite(warmup_seconds)
            or warmup_seconds <= 0
        ):
            raise ConfigurationError("warmup_seconds must be finite and positive")
        self.warmup_seconds = warmup_seconds
        self.executable = executable or os.environ.get("PATHOPT_MAXCUT_BIN")
        if not self.executable or not Path(self.executable).is_file():
            raise ConfigurationError("build pathopt-maxcut and set PATHOPT_MAXCUT_BIN or executable")
        self.calls = self.flips = self.restarts = 0

    def checkpoint_state(self):
        return {**self.diagnostics, "warmup_seconds": self.warmup_seconds}

    def restore_state(self, state):
        if state.get("warmup_seconds") != self.warmup_seconds:
            raise ConfigurationError("graph warmup policy changed")
        values = [state[k] for k in ["calls", "flips", "restarts"]]
        if any(type(v) is not int or v < 0 for v in values):
            raise ConfigurationError("invalid graph search checkpoint")
        self.calls, self.flips, self.restarts = values

    @property
    def diagnostics(self):
        return {"calls": self.calls, "flips": self.flips, "restarts": self.restarts}

    def proposal(self, sides):
        return SolutionProposal(
            paths=tuple(
                PathCandidate(partition=str(i), payload={"side": v}, source="maxcut_native")
                for i, v in enumerate(sides)
            )
        )

    def generate(self, ctx, budget):
        sides = list(self.initial)
        if ctx.incumbent:
            for p in ctx.incumbent:
                sides[int(p.partition)] = p.payload["side"]
        else:
            yield self.proposal(sides)
        self.graph.evaluate(sides)
        if budget.remaining < 0.1:
            return
        self.calls += 1
        try:
            r = json_request(
                self.executable,
                {
                    "schema_version": 1,
                    "vertices": self.graph.vertices,
                    "edges": self.graph.edges,
                    "sides": sides,
                    "seed": ctx.rng.getrandbits(64),
                    "workers": budget.workers,
                    "time_limit_ms": int(min(budget.remaining * 0.7, self.warmup_seconds) * 1000)
                    if self.calls == 1 and self.warmup_seconds is not None
                    else int(budget.remaining * 0.7 * 1000),
                },
                budget,
            )
        except BudgetExpired:
            return
        if (
            r.get("schema_version") != 1
            or r.get("workers") != budget.workers
            or r.get("proof_scope") != "none"
            or type(r.get("objective")) is not int
            or self.graph.evaluate(r["sides"]) != r["objective"]
            or r["objective"] < self.graph.evaluate(sides)
        ):
            raise ValidationError("native cut disagrees with independent graph evaluator")
        for key in ["flips", "restarts"]:
            if type(r.get(key)) is not int or r[key] < 0:
                raise ValidationError("invalid graph diagnostics")
        self.flips += r["flips"]
        self.restarts += r["restarts"]
        yield self.proposal(r["sides"])
