"""Native RCPSP operators produce candidates for the normal validated PATH master."""

from __future__ import annotations

import os
from pathlib import Path
import shutil

from .errors import BudgetExpired, CheckpointError, ConfigurationError, ValidationError
from .models import SolutionProposal
from .native_process import json_request


def executable_path(executable=None):
    value = executable or os.environ.get("PATHOPT_PROJECT_BIN") or shutil.which("pathopt-project")
    if not value or not Path(value).is_file():
        raise ConfigurationError(
            "native project generator is not installed; build native/pathopt-core and set PATHOPT_PROJECT_BIN"
        )
    return str(value)


def native_project(project, starts, budget, seed, *, executable=None, adaptive=False):
    if type(adaptive) is not bool:
        raise ConfigurationError("adaptive must be boolean")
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
    if adaptive:
        payload["adaptive"] = True
    result = json_request(executable, payload, budget)
    try:
        if (
            result["schema_version"] != 1
            or result["workers"] != budget.workers
            or result["proof_scope"] != "none"
            or result.get("adaptive", False) != adaptive
        ):
            raise ValidationError("incompatible native project response")
        for key in ("iterations", "schedules", "lower_bound"):
            if type(result[key]) is not int or result[key] < 0:
                raise ValidationError("invalid native project counter or bound")
        # Verify the analytic bound before using it to stop candidate generation.
        _, predecessors, order = project.indexed()
        earliest = [0] * len(project.activities)
        lower = 0
        for i in order:
            earliest[i] = max(
                (earliest[j] + project.activities[j].duration for j in predecessors[i]), default=0
            )
            lower = max(lower, earliest[i] + project.activities[i].duration)
        for resource, capacity in project.capacities.items():
            budget.check()
            if capacity:
                energy = sum(a.duration * a.demands.get(resource, 0) for a in project.activities)
                lower = max(lower, (energy + capacity - 1) // capacity)
        if result["lower_bound"] != lower:
            raise ValidationError("native project lower bound disagrees with independent calculation")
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
    portfolio = False

    def __init__(self, executable=None, initial=None, adaptive=False):
        if type(adaptive) is not bool:
            raise ConfigurationError("adaptive must be boolean")
        self.adaptive = adaptive
        self.executable = executable_path(executable)
        self.best = initial
        self.exhausted = False
        self.iterations = 0
        self.schedules = 0
        self.operator_calls = [0] * 4
        self.operator_improvements = [0] * 4

    def checkpoint_state(self):
        return dict(
            best=self.best,
            exhausted=self.exhausted,
            iterations=self.iterations,
            schedules=self.schedules,
            adaptive=self.adaptive,
            operator_calls=self.operator_calls,
            operator_improvements=self.operator_improvements,
        )

    def restore_state(self, state):
        if state.get("portfolio", False) is not self.portfolio:
            raise CheckpointError("native project portfolio policy changed")
        if state.get("adaptive", False) != self.adaptive:
            raise CheckpointError("native project search policy changed")
        counts = {}
        for key in ("operator_calls", "operator_improvements"):
            values = state.get(key, [0] * 4)
            if (
                not isinstance(values, (list, tuple))
                or len(values) != 4
                or any(type(v) is not int or v < 0 for v in values)
            ):
                raise CheckpointError("invalid native project operator counts")
            counts[key] = list(values)
        if any(type(state[k]) is not int or state[k] < 0 for k in ("iterations", "schedules")):
            raise CheckpointError("invalid native project search counts")
        if type(state["exhausted"]) is not bool:
            raise CheckpointError("invalid native project exhaustion flag")
        best = state["best"]
        if best is not None and (
            not isinstance(best, (list, tuple)) or any(type(t) is not int or t < 0 for t in best)
        ):
            raise CheckpointError("invalid native project incumbent")
        self.best = list(best) if best is not None else None
        self.exhausted = state["exhausted"]
        self.iterations, self.schedules = state["iterations"], state["schedules"]
        self.operator_calls, self.operator_improvements = (
            counts["operator_calls"],
            counts["operator_improvements"],
        )

    @property
    def diagnostics(self):
        return dict(
            native_iterations=self.iterations,
            generated_schedules=self.schedules,
            adaptive=self.adaptive,
            operator_calls=list(self.operator_calls),
            operator_improvements=list(self.operator_improvements),
        )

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
                adaptive=self.adaptive,
            )
        except BudgetExpired:
            return
        for key in ("operator_calls", "operator_improvements"):
            values = result.get(key, [0] * 4)
            if len(values) != 4 or any(type(v) is not int or v < 0 for v in values):
                raise ValidationError("invalid native project operator counters")
            setattr(self, key, [a + b for a, b in zip(getattr(self, key), values)])
        self.iterations += result["iterations"]
        self.schedules += result["schedules"]
        for event in result["improvements"]:
            if event["objective"] < project.evaluate(self.best):
                self.best = event["starts"]
                yield SolutionProposal(paths=adapter.split(self.best))
        self.exhausted = project.evaluate(self.best) == result["lower_bound"]


class ProjectNativePortfolioGenerator(ProjectNativeGenerator):
    """Share validated incumbents between complementary native policies at a fixed CPU ceiling."""

    portfolio = True

    def __init__(self, executable=None, initial=None, warmup_seconds=0.3):
        import math

        if (
            type(warmup_seconds) not in (int, float)
            or not math.isfinite(warmup_seconds)
            or warmup_seconds <= 0
        ):
            raise ConfigurationError("warmup_seconds must be finite and positive")
        super().__init__(executable=executable, initial=initial)
        self.round = 0
        self.warmup_seconds = warmup_seconds
        self.policy_calls = [0, 0]

    def checkpoint_state(self):
        return dict(
            super().checkpoint_state(),
            portfolio=True,
            round=self.round,
            warmup_seconds=self.warmup_seconds,
            policy_calls=list(self.policy_calls),
        )

    def restore_state(self, state):
        if (
            state.get("portfolio") is not True
            or state.get("warmup_seconds") != self.warmup_seconds
            or type(state.get("round")) is not int
            or state["round"] < 0
        ):
            raise CheckpointError("native project portfolio policy changed or invalid round")
        calls = state.get("policy_calls")
        if (
            not isinstance(calls, (list, tuple))
            or len(calls) != 2
            or any(type(v) is not int or v < 0 for v in calls)
        ):
            raise CheckpointError("invalid native project portfolio counts")
        super().restore_state(state)
        self.round, self.policy_calls = state["round"], list(calls)

    @property
    def diagnostics(self):
        return dict(
            super().diagnostics, portfolio=True, policy_calls=list(self.policy_calls), rounds=self.round
        )

    def generate(self, ctx, budget):
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from .budget import Budget
        from .project import serial_schedule

        adapter = ctx.adapter
        project = adapter.project
        warm = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else self.best
        if warm is None:
            warm = serial_schedule(project, budget=budget)
        if self.best is None or project.evaluate(warm) < project.evaluate(self.best):
            self.best = list(warm)
        yield SolutionProposal(paths=adapter.split(self.best))
        if budget.remaining < 0.15:
            return
        self.round += 1
        work = budget.child(self.warmup_seconds if self.round == 1 else budget.remaining * 0.85)
        policies = (
            [(bool(self.round % 2), work.workers)]
            if work.workers == 1
            else [(False, work.workers // 2), (True, work.workers - work.workers // 2)]
        )
        initial = list(self.best)
        with ThreadPoolExecutor(max_workers=len(policies)) as pool:
            futures = {}
            for adaptive, workers in policies:
                self.policy_calls[int(adaptive)] += 1
                future = pool.submit(
                    native_project,
                    project,
                    initial,
                    Budget(work.deadline, workers, work.cancelled),
                    ctx.rng.getrandbits(64),
                    executable=self.executable,
                    adaptive=adaptive,
                )
                futures[future] = adaptive
            for future in as_completed(futures):
                try:
                    result = future.result()
                except BudgetExpired:
                    continue
                self.iterations += result["iterations"]
                self.schedules += result["schedules"]
                for key in ("operator_calls", "operator_improvements"):
                    values = result.get(key, [0] * 4)
                    if len(values) != 4 or any(type(v) is not int or v < 0 for v in values):
                        raise ValidationError("invalid native project operator counters")
                    setattr(self, key, [a + b for a, b in zip(getattr(self, key), values)])
                for event in result["improvements"]:
                    if event["objective"] < project.evaluate(self.best):
                        self.best = list(event["starts"])
                        yield SolutionProposal(paths=adapter.split(self.best))
                if project.evaluate(self.best) == result["lower_bound"]:
                    self.exhausted = True
