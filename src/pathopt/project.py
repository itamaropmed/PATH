"""Interval-based single-mode RCPSP model and validated PATH domain plugins.

Renewable-resource projects only. Multimode/nonrenewable and calendar extensions
need explicit additional models; they are never inferred from unknown input fields.
"""

from __future__ import annotations

import heapq
import math
from time import monotonic
from collections import defaultdict

import numpy as np
from ortools.sat.python import cp_model
from pydantic import Field, StrictInt, model_validator

from .errors import BudgetExpired, ConfigurationError, UnsupportedFeature
from .hypergraph import CandidateHypergraph, project_hypergraph
from .models import (
    ConstraintSpec,
    KPISpec,
    ObjectiveSpec,
    PathCandidate,
    PluginSpec,
    ProblemSpec,
    SelectionResult,
    SolutionProposal,
    SolveConfig,
    Spec,
)


class Activity(Spec):
    id: str = Field(min_length=1)
    duration: StrictInt = Field(ge=0)
    demands: dict[str, StrictInt] = Field(default_factory=dict)


class ProjectModel(Spec):
    """Declare activities, renewable capacities and finish-to-start precedences."""

    id: str = "project"
    activities: tuple[Activity, ...] = Field(min_length=1)
    capacities: dict[str, StrictInt]
    precedence: tuple[tuple[str, str], ...] = ()

    @model_validator(mode="after")
    def validate_project(self):
        if len({a.id for a in self.activities}) != len(self.activities):
            raise ValueError("activity identifiers must be unique")
        if any(v < 0 for v in self.capacities.values()):
            raise ValueError("resource capacities must be nonnegative")
        for a in self.activities:
            if not set(a.demands) <= self.capacities.keys():
                raise ValueError("activity references an unknown resource")
            if any(v < 0 or v > self.capacities[r] for r, v in a.demands.items()):
                raise ValueError("demand must lie between zero and its resource capacity")
        if self.horizon > 10**12:
            raise ValueError("project horizon exceeds the supported integer range")
        if any(
            capacity > 2**60 or capacity * max(1, self.horizon) > 2**60
            for capacity in self.capacities.values()
        ):
            raise ValueError("resource-time arithmetic exceeds the supported integer range")
        self.indexed()
        return self

    @property
    def horizon(self):
        return sum(a.duration for a in self.activities)

    def indexed(self):
        ids = {a.id: i for i, a in enumerate(self.activities)}
        successors = [[] for _ in ids]
        predecessors = [[] for _ in ids]
        for a, b in set(self.precedence):
            if a not in ids or b not in ids or a == b:
                raise ValueError("invalid precedence")
            i, j = ids[a], ids[b]
            successors[i].append(j)
            predecessors[j].append(i)
        degrees = [len(p) for p in predecessors]
        order = [i for i, d in enumerate(degrees) if not d]
        for i in order:
            for j in successors[i]:
                degrees[j] -= 1
                if degrees[j] == 0:
                    order.append(j)
        if len(order) != len(ids):
            raise ValueError("cyclic precedence graph")
        return successors, predecessors, order

    def evaluate(self, starts):
        """Independent event-sweep validator, separate from CP and SGS implementations."""
        if len(starts) != len(self.activities):
            raise ValueError("exactly one start per activity is required")
        if any(
            type(t) is not int or t < 0 or t + a.duration > self.horizon
            for t, a in zip(starts, self.activities)
        ):
            raise ValueError("invalid start time")
        ids = {a.id: i for i, a in enumerate(self.activities)}
        for a, b in self.precedence:
            if starts[ids[a]] + self.activities[ids[a]].duration > starts[ids[b]]:
                raise ValueError("precedence violation")
        changes = defaultdict(lambda: defaultdict(int))
        for start, a in zip(starts, self.activities):
            if not a.duration:
                continue
            for r, demand in a.demands.items():
                changes[start][r] += demand
                changes[start + a.duration][r] -= demand
        used = defaultdict(int)
        for t in sorted(changes):
            for r, delta in changes[t].items():
                used[r] += delta
                if used[r] < 0 or used[r] > self.capacities[r]:
                    raise ValueError("renewable resource capacity violation")
        return max(t + a.duration for t, a in zip(starts, self.activities))

    def lower_bound(self):
        """Original-problem makespan bound from precedence and renewable energy."""
        _, predecessors, order = self.indexed()
        ends = [0] * len(self.activities)
        for i in order:
            ends[i] = self.activities[i].duration + max((ends[j] for j in predecessors[i]), default=0)
        bound = max(ends, default=0)
        for resource, capacity in self.capacities.items():
            energy = sum(a.duration * a.demands.get(resource, 0) for a in self.activities)
            if capacity:
                bound = max(bound, (energy + capacity - 1) // capacity)
        return bound

    def problem(self, registry):
        adapter = ProjectAdapter(self)
        registry.register("adapter", "project", adapter)
        registry.register("constraint", "project_rules", ProjectRules(adapter))
        registry.register("generator", "project_sgs", ProjectSGSGenerator)
        registry.register("generator", "project_lns", ProjectLNSGenerator)
        from .project_native import ProjectNativeGenerator, ProjectNativePortfolioGenerator

        registry.register("generator", "project_native", ProjectNativeGenerator)
        registry.register("generator", "project_native_portfolio", ProjectNativePortfolioGenerator)
        registry.register("selector", "project_master", ProjectSelector)
        problem = ProblemSpec(
            id=self.id,
            family="rcpsp_interval",
            adapter="project",
            partitions=tuple(a.id for a in self.activities),
            data=self.model_dump(mode="json"),
            objective=ObjectiveSpec(
                kpis=(
                    KPISpec(
                        id="makespan",
                        role="penalty",
                        scope="global",
                        plugin="max_payload",
                        parameters={"field": "end"},
                    ),
                )
            ),
            constraints=(ConstraintSpec(id="project_feasibility", plugin="project_rules"),),
        )
        return problem, adapter

    def solve(
        self,
        seconds=60,
        *,
        workers=1,
        seed=0,
        alpha=None,
        generators=None,
        on_incumbent=None,
        continuous=False,
        master_workers=None,
        capture_hypergraph=False,
        native=False,
        native_adaptive=False,
        native_portfolio=False,
        native_executable=None,
        initial=None,
        stop_when_proven=True,
    ):
        """Default domain portfolio, or any registered generator specs supplied by the client.

        For application-owned plugins call problem(registry) and Optimizer(registry)
        directly; no SDK edits are needed to register a custom search method.
        """
        from .engine import Optimizer
        from .registry import default_registry

        started = monotonic()
        if type(stop_when_proven) is not bool:
            raise ConfigurationError("stop_when_proven must be boolean")
        certificate_model = self.model_copy(deep=True)
        original_bound = certificate_model.lower_bound()
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
            raise ConfigurationError("seconds must be finite and positive")
        registry = default_registry()
        problem, certificate_adapter = certificate_model.problem(registry)
        if type(native_portfolio) is not bool or native_portfolio and (not native or native_adaptive):
            raise ConfigurationError(
                "native_portfolio requires native=True and cannot combine with native_adaptive"
            )
        if type(native_adaptive) is not bool or native_adaptive and not native:
            raise ConfigurationError("native_adaptive requires native=True and a boolean value")
        if native and generators is not None:
            raise ConfigurationError("choose native=True or explicit generators, not both")
        if initial is not None and not native:
            raise ConfigurationError("initial is currently supported by the native project generator")
        if native:
            from .project_native import executable_path

            if initial is not None:
                self.evaluate(initial)
            generators = (
                PluginSpec(
                    name="project_native_portfolio" if native_portfolio else "project_native",
                    parameters={
                        "executable": executable_path(native_executable),
                        "initial": initial,
                        **({} if native_portfolio else {"adaptive": native_adaptive}),
                    },
                ),
            )
        if generators is None:
            if seconds < 8:
                # Short budgets use inline cooperative operators rather than pay spawn costs.
                generators = (PluginSpec(name="project_sgs"), PluginSpec(name="project_lns"))
            else:
                generators = (
                    PluginSpec(
                        name="parallel",
                        parameters={
                            "strategies": [{"name": "project_sgs"}, {"name": "project_lns"}],
                            "worker_weights": [1, 7],
                            "timeout_policy": "continue",
                        },
                    ),
                )
        remaining = seconds - (monotonic() - started)
        if remaining <= 0:
            raise BudgetExpired("project setup exhausted budget")
        config = SolveConfig(
            time_limit_s=remaining,
            workers=workers,
            seed=seed,
            alpha=alpha if alpha is not None else 6 * len(self.activities),
            checkpoint_interval_s=min(12, max(1, seconds / 4)),
            selection_fraction=0.15,
            generators=tuple(generators),
            selector=PluginSpec(name="project_master"),
            scheduler="asynchronous" if continuous else "checkpointed",
            master_workers=master_workers,
            capture_hypergraph=capture_hypergraph,
        )
        from .scheduling_bounds import at_makespan_bound, finish_makespan

        result = Optimizer(registry).solve(
            problem,
            config,
            full_budget=not native,
            on_incumbent=on_incumbent,
            stop_when=at_makespan_bound(certificate_model, certificate_adapter, problem, original_bound)
            if stop_when_proven
            else None,
        )
        return finish_makespan(
            result, certificate_model, certificate_adapter, problem, original_bound, started
        )


def serial_schedule(project, priorities=None, budget=None):
    """Precedence-feasible priority scheduling with renewable capacity profiles."""
    successors, predecessors, _ = project.indexed()
    tasks = project.activities
    if priorities is None:
        tails = [0] * len(tasks)
        for i in reversed(project.indexed()[2]):
            tails[i] = tasks[i].duration + max((tails[j] for j in successors[i]), default=0)
        priorities = [-t for t in tails]
    if len(priorities) != len(tasks):
        raise ValueError("priority dimension mismatch")
    resources = tuple(project.capacities)
    horizon = project.horizon
    if len(resources) * max(1, horizon) > 20_000_000:
        raise UnsupportedFeature("default SGS profile limit exceeded; use a custom sparse generator")
    profile = np.zeros((len(resources), horizon), dtype=np.int64)
    capacity = np.array([project.capacities[r] for r in resources], dtype=np.int64)
    degree = [len(p) for p in predecessors]
    ready = [(priorities[i], i) for i, degree_i in enumerate(degree) if degree_i == 0]
    heapq.heapify(ready)
    starts, ends = [0] * len(tasks), [0] * len(tasks)
    while ready:
        if budget:
            budget.check()
        _, i = heapq.heappop(ready)
        a = tasks[i]
        earliest = max((ends[j] for j in predecessors[i]), default=0)
        start = earliest
        if a.duration and resources:
            demands = np.array([a.demands.get(r, 0) for r in resources], dtype=np.int64)
            bad = np.any(profile[:, earliest:] > (capacity - demands)[:, None], axis=0)
            prefix = np.concatenate(([0], np.cumsum(bad)))
            available = np.flatnonzero(prefix[a.duration :] - prefix[: -a.duration] == 0)
            if not len(available):
                raise ValueError("no feasible SGS insertion")
            start += int(available[0])
            profile[:, start : start + a.duration] += demands[:, None]
        starts[i], ends[i] = start, start + a.duration
        for j in successors[i]:
            degree[j] -= 1
            if degree[j] == 0:
                heapq.heappush(ready, (priorities[j], j))
    project.evaluate(starts)
    return starts


def justify_schedule(project, starts, budget=None):
    """Right-then-left priority justification with full independent validation."""
    project.evaluate(starts)
    reverse = project.model_copy(update={"precedence": tuple((b, a) for a, b in project.precedence)})
    backward = serial_schedule(reverse, [-t - a.duration for t, a in zip(starts, project.activities)], budget)
    span = reverse.evaluate(backward)
    right = [span - t - a.duration for t, a in zip(backward, project.activities)]
    project.evaluate(right)
    left = serial_schedule(project, right, budget)
    return min((list(starts), left), key=project.evaluate)


def project_cp_model(project, budget, warm=None, allowed=None):
    """Exact interval/cumulative formulation; optional restricted-bank start domains."""
    model = cp_model.CpModel()
    horizon = project.horizon
    starts, intervals = [], []
    ids = {a.id: i for i, a in enumerate(project.activities)}
    for a in project.activities:
        budget.check()
        if allowed is None:
            t = model.new_int_var(0, horizon - a.duration, "start_" + a.id)
        else:
            values = sorted(set(allowed[a.id]))
            if not values:
                raise ValueError("bank misses an activity")
            t = model.new_int_var_from_domain(cp_model.Domain.from_values(values), "start_" + a.id)
        starts.append(t)
        intervals.append(model.new_fixed_size_interval_var(t, a.duration, "task_" + a.id))
    for a, b in project.precedence:
        model.add(starts[ids[b]] >= starts[ids[a]] + project.activities[ids[a]].duration)
    for r, cap in project.capacities.items():
        budget.check()
        active = [i for i, a in enumerate(project.activities) if a.duration and a.demands.get(r, 0)]
        if active:
            model.add_cumulative(
                [intervals[i] for i in active], [project.activities[i].demands[r] for i in active], cap
            )
    makespan = model.new_int_var(0, horizon, "makespan")
    model.add_max_equality(makespan, [t + a.duration for t, a in zip(starts, project.activities)])
    # Valid precedence and resource-work lower bounds aid proof/search uniformly.
    _, predecessors, topological = project.indexed()
    earliest = [0] * len(starts)
    for i in topological:
        earliest[i] = max((earliest[j] + project.activities[j].duration for j in predecessors[i]), default=0)
        model.add(starts[i] >= earliest[i])
    for r, cap in project.capacities.items():
        work = sum(a.duration * a.demands.get(r, 0) for a in project.activities)
        if cap:
            model.add(makespan >= (work + cap - 1) // cap)
    if warm is not None:
        cost = project.evaluate(warm)
        for t, v in zip(starts, warm):
            model.add_hint(t, v)
        model.add_hint(makespan, cost)
    model.minimize(makespan)
    return model, starts, makespan


class ProjectAdapter:
    version = "1"

    def __init__(self, project):
        self.project = project.model_copy(deep=True)
        self.positions = {a.id: i for i, a in enumerate(self.project.activities)}

    def validate_problem(self, problem):
        if (
            problem.family != "rcpsp_interval"
            or problem.data != self.project.model_dump(mode="json")
            or problem.partitions != tuple(a.id for a in self.project.activities)
        ):
            raise ConfigurationError("project adapter and problem differ")

    def split(self, starts):
        return tuple(
            PathCandidate(
                partition=a.id, tasks=(a.id,), payload={"start": int(t), "end": int(t) + a.duration}
            )
            for a, t in zip(self.project.activities, starts)
        )

    def reconstruct(self, problem, selected):
        by_id = {p.partition: p.payload["start"] for p in selected}
        return [by_id[a.id] for a in self.project.activities]

    def validate_candidate(self, problem, path):
        try:
            a = self.project.activities[self.positions[path.partition]]
            t = path.payload["start"]
            if (
                type(t) is not int
                or not 0 <= t <= self.project.horizon - a.duration
                or path.tasks != (a.id,)
                or path.metrics
                or path.usage
                or path.payload != {"start": t, "end": t + a.duration}
            ):
                return ["invalid project candidate"]
            return []
        except KeyError, IndexError, TypeError:
            return ["invalid project candidate"]

    def validate_solution(self, problem, selected, budget):
        budget.check()
        try:
            self.project.evaluate(self.reconstruct(problem, selected))
            return []
        except ValueError, KeyError, TypeError:
            return ["infeasible project schedule"]

    def candidate_score(self, problem, path):
        return -path.payload["end"]


class ProjectRules:
    def __init__(self, adapter):
        self.adapter = adapter

    def validate_spec(self, spec):
        if spec.kind != "hard" or spec.scope != "global" or spec.parameters:
            raise UnsupportedFeature("project rules require the declared hard global scope")

    def violation(self, problem, selected, spec):
        try:
            self.adapter.project.evaluate(self.adapter.reconstruct(problem, selected))
            return 0
        except ValueError, KeyError, TypeError:
            return 1


class ProjectSelector:
    cooperative = True
    # Keep ordinary async project preparation in its worker; the target-return
    # hook can still capture the final graph without launching an optimization.
    prepare_hypergraph_in_parent = False

    def __init__(self, max_pair_checks=10_000):
        if type(max_pair_checks) is not int or max_pair_checks < 0:
            raise ConfigurationError("max_pair_checks must be a nonnegative integer")
        self.hypergraph = CandidateHypergraph()
        self.max_pair_checks = max_pair_checks

    @property
    def diagnostics(self):
        return {"hypergraph": self.hypergraph.stats()}

    def validate_capabilities(self, problem, registry):
        expected = ObjectiveSpec(
            kpis=(
                KPISpec(
                    id="makespan",
                    role="penalty",
                    scope="global",
                    plugin="max_payload",
                    parameters={"field": "end"},
                ),
            )
        )
        if (
            problem.family != "rcpsp_interval"
            or problem.objective != expected
            or len(problem.constraints) != 1
            or problem.constraints[0].plugin != "project_rules"
        ):
            raise UnsupportedFeature("project master supports renewable makespan projects only")

    def prepare_hypergraph(self, ctx, bank, budget):
        project_hypergraph(
            self.hypergraph,
            ctx.problem,
            bank,
            ctx.adapter.project,
            budget=budget,
            max_pair_checks=self.max_pair_checks,
        )

    def solve(self, ctx, bank, budget, warm_start=()):
        project = ctx.adapter.project
        warm = ctx.adapter.reconstruct(ctx.problem, warm_start) if warm_start else None
        self.prepare_hypergraph(ctx, bank, budget)
        model, starts, _ = project_cp_model(project, budget, warm)
        choices = {p.id: model.new_bool_var("path_" + str(i)) for i, p in enumerate(bank)}
        self.hypergraph.encode_edges(model, choices, budget)
        positions = {a.id: i for i, a in enumerate(project.activities)}
        warm_ids = {q.id for q in warm_start}
        for p in bank:
            budget.check()
            model.add(starts[positions[p.partition]] == p.payload["start"]).only_enforce_if(choices[p.id])
            model.add_hint(choices[p.id], int(p.id in warm_ids))
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = budget.remaining
        solver.parameters.num_search_workers = budget.workers
        solver.parameters.random_seed = ctx.rng.randrange(2**30)
        status = solver.solve(model)
        self.hypergraph.solved_revision = self.hypergraph.revision
        selected = ()
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            selected = tuple(p for p in bank if solver.value(choices[p.id]))
        return SelectionResult(
            selected=selected,
            status=solver.status_name(status),
            phase_optimal=(status == cp_model.OPTIMAL,),
            proof_scope="bank" if status == cp_model.OPTIMAL else "none",
        )


class ProjectSGSGenerator:
    cooperative = True
    stateless = True

    def generate(self, ctx, budget):
        project = ctx.adapter.project
        best = (
            ctx.adapter.reconstruct(ctx.problem, ctx.incumbent)
            if ctx.incumbent
            else serial_schedule(project, budget=budget)
        )
        yield SolutionProposal(paths=ctx.adapter.split(best))
        best_value = project.evaluate(best)
        try:
            justified = justify_schedule(project, best, budget)
        except BudgetExpired:
            return
        if project.evaluate(justified) < best_value:
            yield SolutionProposal(paths=ctx.adapter.split(justified))
            return  # deliver the coordinated improvement without waiting for the whole wave
        round_ = 0
        emitted = 0
        work = budget.child(budget.remaining * 0.7)
        while work.remaining > 0.02:
            round_ += 1
            priorities = [t + ctx.rng.uniform(-max(2, best_value / 4), max(2, best_value / 4)) for t in best]
            if round_ % 7 == 0:
                priorities = [ctx.rng.random() for _ in best]
            try:
                starts = serial_schedule(project, priorities, work)
            except BudgetExpired:
                return
            value = project.evaluate(starts)
            if (value <= best_value * 1.05 or round_ % 5 == 0) and work.remaining > 0.1:
                try:
                    starts = justify_schedule(project, starts, work)
                except BudgetExpired:
                    return
                value = project.evaluate(starts)
            if value < best_value:
                best, best_value = starts, value
                yield SolutionProposal(paths=ctx.adapter.split(starts))
                emitted += 1
            elif round_ % 100 == 0:
                yield SolutionProposal(paths=ctx.adapter.split(starts))
                emitted += 1
            if emitted >= 4:
                return


class ProjectLNSGenerator:
    cooperative = True

    def __init__(self):
        self.round = 0

    def checkpoint_state(self):
        return {"round": self.round}

    def restore_state(self, state):
        self.round = state["round"]

    def generate(self, ctx, budget):
        self.round += 1
        project = ctx.adapter.project
        warm = (
            ctx.adapter.reconstruct(ctx.problem, ctx.incumbent)
            if ctx.incumbent
            else serial_schedule(project, budget=budget)
        )
        # Preserve validated progress if the bounded solve finds nothing.
        yield SolutionProposal(paths=ctx.adapter.split(warm))
        work = budget.child(budget.remaining * 0.75)
        try:
            model, starts, makespan = project_cp_model(project, work, warm)
            model.add(makespan <= project.evaluate(warm))
            if self.round > 3 and self.round % 2 != 0:
                order = sorted(range(len(starts)), key=lambda i: (warm[i], i))
                width = max(4, len(starts) * (2 + self.round % 4) // 10)
                begin = ctx.rng.randrange(max(1, len(starts) - width + 1))
                free = set(order[begin : begin + width])
                for i, t in enumerate(starts):
                    if i not in free:
                        model.add(t == warm[i])
            solver = cp_model.CpSolver()
            solver.parameters.num_search_workers = work.workers
            solver.parameters.random_seed = ctx.rng.randrange(2**30)
            solver.parameters.max_time_in_seconds = work.remaining
            status = solver.solve(model)
            if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                solution = [solver.value(t) for t in starts]
                project.evaluate(solution)
                yield SolutionProposal(paths=ctx.adapter.split(solution))
        except BudgetExpired:
            return


def read_patterson(path):
    """Read the strict single-mode renewable Patterson format; no unsupported variants inferred."""
    from pathlib import Path

    values = [int(v) for v in Path(path).read_text().split()]
    cursor = 0

    def read():
        nonlocal cursor
        if cursor >= len(values):
            raise ValueError("truncated Patterson instance")
        value = values[cursor]
        cursor += 1
        return value

    n, m = read(), read()
    if not 1 <= n <= 10000 or not 0 <= m <= 1000:
        raise ValueError("invalid Patterson dimensions")
    capacities = {str(r): read() for r in range(m)}
    activities = []
    edges = []
    for i in range(n):
        duration = read()
        demands = {str(r): read() for r in range(m)}
        count = read()
        if not 0 <= count <= n:
            raise ValueError("invalid successor count")
        for _ in range(count):
            j = read() - 1
            if not 0 <= j < n:
                raise ValueError("invalid successor id")
            edges.append((str(i), str(j)))
        activities.append(Activity(id=str(i), duration=duration, demands=demands))
    if cursor != len(values):
        raise ValueError("unexpected Patterson trailing values")
    return ProjectModel(
        id=Path(path).stem, activities=tuple(activities), capacities=capacities, precedence=tuple(edges)
    )
