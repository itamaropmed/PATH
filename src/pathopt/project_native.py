"""Native RCPSP operators produce candidates for the normal validated PATH master."""

from __future__ import annotations

import os
from pathlib import Path
import shutil

from .errors import BudgetExpired, ConfigurationError, ValidationError
from .models import SolutionProposal
from .native_process import json_request


def executable_path(executable=None):
    value = executable or os.environ.get("PATHOPT_PROJECT_BIN") or shutil.which("pathopt-project")
    if not value or not Path(value).is_file():
        raise ConfigurationError(
            "native project generator is not installed; build native/pathopt-core and set PATHOPT_PROJECT_BIN"
        )
    return str(value)


def native_project(project, starts, budget, seed, *, executable=None):
    executable = executable_path(executable)
    budget.check()
    previous = project.evaluate(starts)
    resources = tuple(project.capacities)
    positions = {a.id: i for i, a in enumerate(project.activities)}
    payload = dict(
        schema_version=1,
        durations=[a.duration for a in project.activities],
        demands=[[a.demands.get(r, 0) for r in resources] for a in project.activities],
        capacities=[project.capacities[r] for r in resources],
        precedence=[[positions[a], positions[b]] for a, b in project.precedence],
        starts=starts,
        workers=budget.workers,
        seed=seed,
        time_limit_ms=max(0, int((budget.remaining * 0.8 - 0.03) * 1000)),
    )
    result = json_request(executable, payload, budget)
    try:
        if (
            result["schema_version"] != 1
            or result["workers"] != budget.workers
            or result["proof_scope"] != "none"
        ):
            raise ValidationError("incompatible native project response")
        if not result["improvements"]:
            raise ValidationError("native project omitted its validated warm start")
        for event in result["improvements"]:
            actual = project.evaluate(event["starts"])
            if actual != event["objective"] or actual > previous:
                raise ValidationError("native project objective disagrees with independent validator")
            previous = actual
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError("invalid native project response") from exc
    budget.check()
    return result


class ProjectNativeGenerator:
    cooperative = True

    def __init__(self, executable=None, initial=None):
        self.executable = executable_path(executable)
        self.best = initial
        self.exhausted = False
        self.iterations = 0
        self.schedules = 0

    def checkpoint_state(self):
        return dict(
            best=self.best, exhausted=self.exhausted, iterations=self.iterations, schedules=self.schedules
        )

    def restore_state(self, state):
        self.best, self.exhausted = state["best"], state["exhausted"]
        self.iterations, self.schedules = state["iterations"], state["schedules"]

    @property
    def diagnostics(self):
        return dict(native_iterations=self.iterations, generated_schedules=self.schedules)

    def generate(self, ctx, budget):
        from .project import serial_schedule

        adapter = ctx.adapter
        project = adapter.project
        warm = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else self.best
        if warm is None:
            warm = serial_schedule(project, budget=budget)
        if self.best is None or project.evaluate(warm) < project.evaluate(self.best):
            self.best = warm
        yield SolutionProposal(paths=adapter.split(self.best))
        if budget.remaining < 0.15:
            return
        try:
            result = native_project(
                project,
                self.best,
                budget.child(budget.remaining * 0.85),
                ctx.rng.getrandbits(64),
                executable=self.executable,
            )
        except BudgetExpired:
            return
        self.iterations += result["iterations"]
        self.schedules += result["schedules"]
        for event in result["improvements"]:
            if event["objective"] < project.evaluate(self.best):
                self.best = event["starts"]
                yield SolutionProposal(paths=adapter.split(self.best))
        self.exhausted = project.evaluate(self.best) == result["lower_bound"]
