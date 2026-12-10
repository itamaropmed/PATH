"""Optional native packing search; validated proposals feed the normal PATH bank."""

from __future__ import annotations

import os
from pathlib import Path
import shutil

from .errors import BudgetExpired, ConfigurationError, ValidationError
from .models import SolutionProposal
from .native_process import json_request


def executable_path(executable=None):
    value = executable or os.environ.get("PATHOPT_PACKING_BIN") or shutil.which("pathopt-packing")
    if not value or not Path(value).is_file():
        raise ConfigurationError(
            "native packing generator is not installed; build native/pathopt-core and set PATHOPT_PACKING_BIN"
        )
    return str(value)


def native_packing(data, bins, budget, seed, *, executable=None):
    executable = executable_path(executable)
    budget.check()
    data.evaluate(bins)
    budget.check()
    payload = dict(
        schema_version=1,
        sizes=data.sizes,
        capacities=data.capacities,
        conflicts=data.conflicts,
        bins=bins,
        seed=seed,
        workers=budget.workers,
        time_limit_ms=max(0, int((budget.remaining * 0.8 - 0.03) * 1000)),
    )
    result = json_request(executable, payload, budget)
    try:
        if result["schema_version"] != 1 or result["workers"] != budget.workers:
            raise ValidationError("incompatible native packing response")
        previous = data.evaluate(bins)
        for event in result["improvements"]:
            actual = data.evaluate(event["bins"])
            if actual != event["objective"] or actual > previous:
                raise ValidationError("native packing score disagrees with independent validator")
            previous = actual
        if not result["improvements"]:
            raise ValidationError("native packing omitted its validated warm start")
        if result["proof_scope"] != "none":
            raise ValidationError("native heuristic cannot claim an optimality proof")
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError("invalid native packing response") from exc
    budget.check()
    return result


class PackingNativeGenerator:
    cooperative = True

    def __init__(self, executable=None):
        self.executable = executable_path(executable)
        self.best = None
        self.iterations = 0
        self.successes = 0
        self.exhausted = False

    def checkpoint_state(self):
        return dict(
            best=self.best, iterations=self.iterations, successes=self.successes, exhausted=self.exhausted
        )

    def restore_state(self, state):
        self.best, self.iterations, self.successes = state["best"], state["iterations"], state["successes"]
        self.exhausted = state.get("exhausted", False)

    @property
    def diagnostics(self):
        return dict(native_iterations=self.iterations, successful_chains=self.successes)

    def generate(self, ctx, budget):
        adapter = ctx.adapter
        data = adapter.data
        warm = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else adapter.seed
        if self.best is None or data.evaluate(warm) < data.evaluate(self.best):
            self.best = warm
        yield SolutionProposal(paths=adapter.split(self.best))
        if data.evaluate(self.best) == data.lower_bound():
            self.exhausted = True
            return
        if budget.remaining < 0.15:
            return
        try:
            result = native_packing(
                data,
                self.best,
                budget.child(budget.remaining * 0.85),
                ctx.rng.getrandbits(64),
                executable=self.executable,
            )
        except BudgetExpired:
            return
        self.iterations += result["iterations"]
        self.successes += result["successful_chains"]
        for event in result["improvements"]:
            if event["objective"] < data.evaluate(self.best):
                self.best = event["bins"]
                self.exhausted = event["objective"] == data.lower_bound()
                yield SolutionProposal(paths=adapter.split(self.best))
