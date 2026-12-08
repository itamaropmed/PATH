"""Mode-aware renewable/nonrenewable scheduling with joint candidate blocks.

FJSP, fixed-machine job/flow/open shops and multi-mode resource projects share
this exact core; calendars, setup/state transitions and preemption are separate features.
"""

from __future__ import annotations

import itertools
import math
from collections import defaultdict
from time import monotonic

from ortools.sat.python import cp_model
from pydantic import Field, StrictInt, model_validator

from .errors import BudgetExpired, CheckpointError, ConfigurationError, UnsupportedFeature, ValidationError
from .hypergraph import CandidateHypergraph, SymbolicRelation, partition_edges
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
from .selectors import solve_cp


class ExecutionMode(Spec):
    duration: StrictInt = Field(ge=0)
    demands: dict[str, StrictInt] = Field(default_factory=dict)
    consumption: dict[str, StrictInt] = Field(default_factory=dict)


class ModeTask(Spec):
    id: str = Field(min_length=1)
    modes: tuple[ExecutionMode, ...] = Field(min_length=1)
    release: StrictInt = Field(default=0, ge=0)
    latest_end: StrictInt | None = Field(default=None, ge=0)


class ModeScheduleModel(Spec):
    id: str = "mode_schedule"
    tasks: tuple[ModeTask, ...] = Field(min_length=1)
    capacities: dict[str, StrictInt] = Field(default_factory=dict)
    budgets: dict[str, StrictInt] = Field(default_factory=dict)
    precedence: tuple[tuple[str, str], ...] = ()
    blocks: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    permutation_groups: tuple[tuple[str, ...], ...] = ()
    horizon_limit: StrictInt | None = Field(default=None, ge=0)

    @property
    def horizon(self):
        if self.horizon_limit is not None:
            return self.horizon_limit
        return max(t.release for t in self.tasks) + sum(max(m.duration for m in t.modes) for t in self.tasks)

    def indexed(self):
        ids = {t.id: i for i, t in enumerate(self.tasks)}
        pred = [[] for _ in self.tasks]
        succ = [[] for _ in self.tasks]
        for a, b in set(self.precedence):
            if a not in ids or b not in ids or a == b:
                raise ValueError("invalid precedence")
            pred[ids[b]].append(ids[a])
            succ[ids[a]].append(ids[b])
        degree = [len(p) for p in pred]
        order = [i for i, n in enumerate(degree) if n == 0]
        for i in order:
            for j in succ[i]:
                degree[j] -= 1
                if degree[j] == 0:
                    order.append(j)
        if len(order) != len(self.tasks):
            raise ValueError("cyclic precedence")
        return pred, succ, order

    @model_validator(mode="after")
    def valid_model(self):
        ids = {t.id for t in self.tasks}
        if len(ids) != len(self.tasks):
            raise ValueError("task IDs must be unique")
        if self.horizon > 10**12 or any(
            v < 0 or v > 2**50 for v in [*self.capacities.values(), *self.budgets.values()]
        ):
            raise ValueError("unsupported time/resource integer range")
        for t in self.tasks:
            for mode in t.modes:
                if (
                    not set(mode.demands) <= self.capacities.keys()
                    or not set(mode.consumption) <= self.budgets.keys()
                ):
                    raise ValueError("unknown resource or nonrenewable budget")
                if any(v < 0 for v in [*mode.demands.values(), *mode.consumption.values()]):
                    raise ValueError("negative resource demand")
        for r in self.capacities:
            if sum(max(m.duration * m.demands.get(r, 0) for m in t.modes) for t in self.tasks) > 2**60:
                raise ValueError("resource-energy arithmetic limit")
            if sum(max(m.demands.get(r, 0) for m in t.modes) for t in self.tasks) > 2**60:
                raise ValueError("renewable arithmetic limit")
        for r in self.budgets:
            if sum(max(m.consumption.get(r, 0) for m in t.modes) for t in self.tasks) > 2**60:
                raise ValueError("nonrenewable arithmetic limit")
        members = [i for block in self.blocks.values() for i in block]
        if self.blocks and (
            any(not k or not v for k, v in self.blocks.items())
            or len(members) != len(set(members))
            or set(members) != ids
        ):
            raise ValueError("blocks must partition all tasks exactly once")
        if any(cap * max(1, self.horizon) > 2**60 for cap in self.capacities.values()):
            raise ValueError("resource-time arithmetic limit")
        if self.permutation_groups:
            width = len(self.permutation_groups[0])
            if not width or any(
                len(g) != width or len(set(g)) != width or not set(g) <= ids for g in self.permutation_groups
            ):
                raise ValueError("permutation groups must have equal width and known unique tasks")
        self.indexed()
        return self

    def partition_blocks(self):
        return self.blocks or {t.id: (t.id,) for t in self.tasks}

    def evaluate(self, solution):
        horizon = self.horizon
        if len(solution) != len(self.tasks):
            raise ValueError("one mode/start pair required per task")
        ends = []
        occupancy = defaultdict(list)
        consumed = defaultdict(int)
        for task, point in zip(self.tasks, solution):
            if not isinstance(point, (tuple, list)) or len(point) != 2:
                raise ValueError("invalid mode/start pair")
            mode, start = point
            if type(mode) is not int or type(start) is not int or not 0 <= mode < len(task.modes):
                raise ValueError("invalid mode or start type")
            option = task.modes[mode]
            end = start + option.duration
            if start < task.release or end > horizon or task.latest_end is not None and end > task.latest_end:
                raise ValueError("task window violation")
            ends.append(end)
            for r, amount in option.consumption.items():
                consumed[r] += amount
            if option.duration:
                for r, demand in option.demands.items():
                    occupancy[r].extend(((start, demand), (end, -demand)))
        positions = {t.id: i for i, t in enumerate(self.tasks)}
        if any(ends[positions[a]] > solution[positions[b]][1] for a, b in self.precedence):
            raise ValueError("precedence violation")
        for r, events in occupancy.items():
            loads = defaultdict(int)
            for time, change in events:
                loads[time] += change
            current = 0
            for time in sorted(loads):
                current += loads[time]
                if not 0 <= current <= self.capacities[r]:
                    raise ValueError("renewable capacity violation")
        if any(consumed[r] > cap for r, cap in self.budgets.items()):
            raise ValueError("nonrenewable budget violation")
        groups = self.permutation_groups
        if groups and all(ends[positions[t]] > solution[positions[t]][1] for t in groups[0]):
            # Positive first-stage intervals imply a unique order. Adjacent checks
            # on every stage imply every pairwise order by transitivity.
            order = sorted(range(len(groups[0])), key=lambda j: solution[positions[groups[0][j]]][1])
            for group in groups:
                if any(
                    ends[positions[group[j]]] > solution[positions[group[k]]][1]
                    for j, k in itertools.pairwise(order)
                ):
                    raise ValueError("inconsistent common permutation order")
        else:
            for j in range(len(groups[0]) if groups else 0):
                for k in range(j + 1, len(groups[0])):
                    forward = all(ends[positions[g[j]]] <= solution[positions[g[k]]][1] for g in groups)
                    backward = all(ends[positions[g[k]]] <= solution[positions[g[j]]][1] for g in groups)
                    if not (forward or backward):
                        raise ValueError("inconsistent common permutation order")
        return max(ends, default=0)

    def construct(self, budget, rng=None):
        """Feasible list scheduling; failure is not an infeasibility certificate."""
        if self.permutation_groups:
            from .flow_search import flow_points, flow_structure

            structure = flow_structure(self)
            if structure is not None:
                budget.check()
                order = list(range(len(structure[0])))
                if rng:
                    rng.shuffle(order)
                points = flow_points(self, structure, order)
                budget.check()
                return points
        horizon = self.horizon
        if self.permutation_groups:
            order = list(range(len(self.permutation_groups[0])))
            if rng:
                rng.shuffle(order)
            edges = list(self.precedence)
            for group in self.permutation_groups:
                edges.extend((group[a], group[b]) for a, b in itertools.pairwise(order))
            augmented = self.model_copy(update={"precedence": tuple(edges), "permutation_groups": ()})
            try:
                points = augmented.construct(budget, rng)
                if points is not None:
                    self.evaluate(points)
                return points
            except ValueError:
                return None
        pred, succ, _ = self.indexed()
        degree = [len(p) for p in pred]
        ready = [i for i, n in enumerate(degree) if n == 0]
        points = [None] * len(self.tasks)
        occupied = defaultdict(list)
        consumed = defaultdict(int)
        while ready:
            budget.check()
            i = ready.pop(rng.randrange(len(ready)) if rng else 0)
            task = self.tasks[i]
            earliest = max(
                [task.release, *[points[j][1] + self.tasks[j].modes[points[j][0]].duration for j in pred[i]]]
            )
            options = []
            for mode, m in enumerate(task.modes):
                if (m.duration and any(d > self.capacities[r] for r, d in m.demands.items())) or any(
                    consumed[r] + d > self.budgets[r] for r, d in m.consumption.items()
                ):
                    continue
                start = earliest
                while start + m.duration <= min(
                    horizon, task.latest_end if task.latest_end is not None else horizon
                ):
                    budget.check()
                    ends = []
                    for r, d in m.demands.items():
                        if not d or not m.duration:
                            continue
                        events = defaultdict(int)
                        events[start] += d
                        events[start + m.duration] -= d
                        overlap = []
                        for a, b, w in occupied[r]:
                            if a < start + m.duration and b > start:
                                events[max(a, start)] += w
                                events[min(b, start + m.duration)] -= w
                                overlap.append(b)
                        level = 0
                        bad = False
                        for time in sorted(events):
                            level += events[time]
                            if level > self.capacities[r]:
                                bad = True
                                break
                        if bad:
                            ends.extend(overlap)
                    if not ends:
                        options.append((start + m.duration, start, mode))
                        break
                    start = min(t for t in ends if t > start)
            if not options:
                return None
            _, start, mode = min(options)
            m = task.modes[mode]
            points[i] = (mode, start)
            for r, d in m.consumption.items():
                consumed[r] += d
            if m.duration:
                for r, d in m.demands.items():
                    occupied[r].append((start, start + m.duration, d))
            for j in succ[i]:
                degree[j] -= 1
                if degree[j] == 0:
                    ready.append(j)
        self.evaluate(points)
        return points

    def problem(self, registry):
        adapter = ModeAdapter(self)
        registry.register("adapter", "mode_schedule", adapter)
        registry.register("constraint", "mode_schedule_rules", ModeRules(adapter))
        registry.register("selector", "mode_schedule_master", ModeSelector)
        registry.register("generator", "mode_schedule_cp", ModeCPGenerator)
        registry.register("generator", "mode_schedule_construct", ModeConstructGenerator)
        registry.register("generator", "mode_schedule_seed", ModeSeedGenerator)
        from .flow_search import FlowInsertionGenerator

        registry.register("generator", "mode_schedule_flow", FlowInsertionGenerator)
        from .flow_native import FlowNativeGenerator

        registry.register("generator", "mode_schedule_flow_native", FlowNativeGenerator)
        from .jobshop_native import JobShopNativeGenerator

        registry.register("generator", "mode_schedule_jobshop_native", JobShopNativeGenerator)
        from .jobshop_cooperative import JobShopCooperativeGenerator

        registry.register("generator", "mode_schedule_jobshop_cooperative", JobShopCooperativeGenerator)
        problem = ProblemSpec(
            id=self.id,
            family="mode_schedule",
            adapter="mode_schedule",
            partitions=tuple(self.partition_blocks()),
            data=self.model_dump(mode="json"),
            features={
                "tasks": len(self.tasks),
                "partitions": len(self.partition_blocks()),
                "modes": sum(len(t.modes) for t in self.tasks),
                "resources": len(self.capacities),
            },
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
            constraints=(ConstraintSpec(id="all_rules", plugin="mode_schedule_rules"),),
        )
        return problem, adapter

    def lower_bound(self):
        """Original makespan relaxation: releases/precedence and renewable-resource work."""
        predecessors, _, order = self.indexed()
        ends = [0] * len(self.tasks)
        for i in order:
            task = self.tasks[i]
            ends[i] = max(task.release, max((ends[j] for j in predecessors[i]), default=0)) + min(
                mode.duration for mode in task.modes
            )
        bound = max(ends, default=0)
        for resource, capacity in self.capacities.items():
            if capacity:
                energy = sum(
                    min(mode.duration * mode.demands.get(resource, 0) for mode in task.modes)
                    for task in self.tasks
                )
                bound = max(bound, (energy + capacity - 1) // capacity)
        capacity = sum(self.capacities.values())
        if capacity:
            energy = sum(
                min(mode.duration * sum(mode.demands.values()) for mode in task.modes) for task in self.tasks
            )
            bound = max(bound, (energy + capacity - 1) // capacity)
        return bound

    def solve(
        self,
        seconds=60,
        *,
        workers=8,
        seed=0,
        continuous=False,
        alpha=None,
        capture_hypergraph=False,
        on_incumbent=None,
        registry=None,
        generators=None,
        selector=None,
        initial=None,
        cancel=None,
        master_workers=None,
        native_flow=False,
        native_executable=None,
        stop_when_proven=True,
        jobshop_cooperative=False,
        checkpoint_interval_s=None,
    ):
        """Solve with the default portfolio or application-registered generation/selection plugins.

        Initial values are (mode index, start) pairs in task order and must be feasible.
        Registrations are forked per run; the caller's registry is not modified.
        """
        started = monotonic()
        if type(stop_when_proven) is not bool:
            raise ConfigurationError("stop_when_proven must be boolean")
        certificate_model = self.model_copy(deep=True)
        original_bound = certificate_model.lower_bound()
        if (
            isinstance(seconds, bool)
            or not isinstance(seconds, (int, float))
            or not math.isfinite(seconds)
            or seconds <= 0
        ):
            raise ConfigurationError("seconds must be a finite positive number")
        from .engine import Optimizer
        from .registry import default_registry

        if type(jobshop_cooperative) is not bool:
            raise ConfigurationError("jobshop_cooperative must be boolean")
        if jobshop_cooperative and (native_flow or generators is not None):
            raise ConfigurationError("choose jobshop_cooperative or native_flow/explicit generators")
        registry = registry.fork() if registry is not None else default_registry()
        problem, certificate_adapter = certificate_model.problem(registry)
        from .flow_search import flow_structure

        if native_flow:
            if generators is not None:
                raise ConfigurationError("choose native_flow or explicit generators, not both")
            if flow_structure(self) is None:
                raise UnsupportedFeature("native_flow requires an exact permutation flow shop")
            from .flow_native import executable_path

            native_executable = executable_path(native_executable)
        certificate_source = None
        if jobshop_cooperative:
            from .jobshop_cooperative import JobShopCooperativeGenerator
            from .jobshop_native import structure

            structure(certificate_model)
            certificate_source = JobShopCooperativeGenerator(executable=native_executable)
            registry.register(
                "generator", "mode_schedule_jobshop_cooperative_run", lambda: certificate_source
            )
            generation = [PluginSpec(name="mode_schedule_jobshop_cooperative_run")]
        elif generators is None:
            if native_flow:
                generation = [
                    PluginSpec(name="mode_schedule_flow_native", parameters={"executable": native_executable})
                ]
            else:
                generation = [PluginSpec(name="mode_schedule_construct"), PluginSpec(name="mode_schedule_cp")]
                if flow_structure(self) is not None:
                    generation.insert(0, PluginSpec(name="mode_schedule_flow"))
        else:
            generation = list(generators)
        if certificate_source is None:
            cooperative_specs = [
                spec for spec in generation if spec.name == "mode_schedule_jobshop_cooperative"
            ]
            if cooperative_specs:
                if len(cooperative_specs) != 1 or cooperative_specs[0].execution == "process":
                    raise ConfigurationError("one inline cooperative proof source is supported per solve")
                from .jobshop_cooperative import JobShopCooperativeGenerator
                from .jobshop_native import structure

                structure(certificate_model)
                spec = cooperative_specs[0]
                certificate_source = JobShopCooperativeGenerator(**spec.parameters)
                registry.replace(
                    "generator", "mode_schedule_jobshop_cooperative", lambda **kwargs: certificate_source
                )
        if initial is not None:
            self.evaluate(initial)
            owned = [[mode, start] for mode, start in initial]
            generation.insert(0, PluginSpec(name="mode_schedule_seed", parameters={"initial": owned}))
        remaining = seconds - (monotonic() - started)
        if remaining <= 0:
            raise BudgetExpired("scheduling setup exhausted the solve budget")
        if checkpoint_interval_s is not None and (
            type(checkpoint_interval_s) not in (int, float)
            or not math.isfinite(checkpoint_interval_s)
            or checkpoint_interval_s <= 0
        ):
            raise ConfigurationError("checkpoint_interval_s must be finite and positive")
        interval = (
            checkpoint_interval_s
            if checkpoint_interval_s is not None
            else (min(12, seconds) if certificate_source is not None else min(8, max(1, seconds / 4)))
        )
        config = SolveConfig(
            time_limit_s=remaining,
            workers=workers,
            seed=seed,
            alpha=alpha if alpha is not None else 8 * len(problem.partitions),
            checkpoint_interval_s=interval,
            selection_fraction=0.25,
            scheduler="asynchronous" if continuous else "checkpointed",
            capture_hypergraph=capture_hypergraph,
            selector=selector or PluginSpec(name="mode_schedule_master"),
            master_workers=master_workers,
            generators=tuple(generation),
        )
        from .scheduling_bounds import at_makespan_bound, finish_makespan

        result = Optimizer(registry).solve(
            problem,
            config,
            full_budget=True,
            on_incumbent=on_incumbent,
            cancel=cancel,
            stop_when=at_makespan_bound(
                certificate_model, certificate_adapter, problem, original_bound, source=certificate_source
            )
            if stop_when_proven
            else None,
        )
        return finish_makespan(
            result,
            certificate_model,
            certificate_adapter,
            problem,
            original_bound,
            started,
            cancel=cancel,
            source=certificate_source,
        )


def fixed_jobshop_cp_model(data, budget, warm=None):
    """Complete fixed-machine encoding with mandatory intervals and precedence windows.

    A validated incumbent can cap the horizon because a makespan minimizer
    never needs a worse schedule. No machine order or operation start is fixed.
    """
    from .jobshop_native import structure

    resources, owners = structure(data)
    predecessors, successors, order = data.indexed()
    durations = [task.modes[0].duration for task in data.tasks]
    horizon = min(data.horizon, data.evaluate(warm)) if warm is not None else data.horizon
    head, tail = [0] * len(durations), [0] * len(durations)
    for i in order:
        budget.check()
        head[i] = max((head[j] + durations[j] for j in predecessors[i]), default=0)
    for i in reversed(order):
        tail[i] = durations[i] + max((tail[j] for j in successors[i]), default=0)
    model = cp_model.CpModel()
    starts, ends, intervals = [], [], [[] for _ in resources]
    for i, task in enumerate(data.tasks):
        budget.check()
        latest = horizon - tail[i]
        if latest < head[i]:
            model.add(False)
        start = model.new_int_var(head[i], max(head[i], latest), "start_" + task.id)
        end = model.new_int_var(
            head[i] + durations[i], max(head[i] + durations[i], horizon), "end_" + task.id
        )
        intervals[owners[i]].append(model.new_interval_var(start, durations[i], end, "interval_" + task.id))
        starts.append(start)
        ends.append(end)
    for i, row in enumerate(predecessors):
        for j in row:
            budget.check()
            model.add(starts[i] >= ends[j])
    load = [0] * len(resources)
    for i, duration in enumerate(durations):
        budget.check()
        load[owners[i]] += duration
    bound = max(max(load, default=0), max(tail, default=0))
    for row in intervals:
        budget.check()
        model.add_no_overlap(row)
    if bound > horizon:
        model.add(False)
    makespan = model.new_int_var(min(bound, horizon), horizon, "makespan")
    model.add_max_equality(makespan, ends)
    model.minimize(makespan)
    zero = model.new_constant(0)
    modes = [zero for _ in starts]
    if warm is not None:
        for i, (_, start) in enumerate(warm):
            model.add_hint(starts[i], start)
            model.add_hint(ends[i], start + durations[i])
        model.add_hint(makespan, horizon)
    return model, starts, modes, makespan


def mode_cp_model(data, budget, warm=None, *, compact_jobshop=False):
    if compact_jobshop:
        try:
            return fixed_jobshop_cp_model(data, budget, warm)
        except UnsupportedFeature:
            pass  # Other scheduling variants retain the complete general encoding.
    horizon = data.horizon
    model = cp_model.CpModel()
    starts = []
    ends = []
    modes = []
    flags = []
    intervals = defaultdict(list)
    demands = defaultdict(list)
    for i, task in enumerate(data.tasks):
        budget.check()
        start = model.new_int_var(0, horizon, "start_" + task.id)
        end = model.new_int_var(0, horizon, "end_" + task.id)
        model.add(start >= task.release)
        if task.latest_end is not None:
            model.add(end <= task.latest_end)
        choice = model.new_int_var(0, len(task.modes) - 1, "mode_" + task.id)
        row = [model.new_bool_var(f"option_{i}_{k}") for k in range(len(task.modes))]
        model.add_exactly_one(row)
        model.add(choice == sum(k * p for k, p in enumerate(row)))
        model.add(end == start + sum(option.duration * p for option, p in zip(task.modes, row)))
        for k, (option, present) in enumerate(zip(task.modes, row)):
            interval = model.new_optional_interval_var(
                start, option.duration, end, present, f"interval_{i}_{k}"
            )
            for r, d in option.demands.items():
                if d and option.duration:
                    intervals[r].append(interval)
                    demands[r].append(d)
            if option.duration and any(d > data.capacities[r] for r, d in option.demands.items()):
                model.add(present == 0)
        starts.append(start)
        ends.append(end)
        modes.append(choice)
        flags.append(row)
    positions = {t.id: i for i, t in enumerate(data.tasks)}
    for a, b in data.precedence:
        model.add(starts[positions[b]] >= ends[positions[a]])
    groups = data.permutation_groups
    if groups:
        for j in range(len(groups[0])):
            for k in range(j + 1, len(groups[0])):
                budget.check()
                before = model.new_bool_var(f"permutation_{j}_{k}")
                for group in groups:
                    a, b = positions[group[j]], positions[group[k]]
                    model.add(starts[b] >= ends[a]).only_enforce_if(before)
                    model.add(starts[a] >= ends[b]).only_enforce_if(before.Not())
    for r in intervals:
        budget.check()
        model.add_cumulative(intervals[r], demands[r], data.capacities[r])
    for r, cap in data.budgets.items():
        model.add(
            sum(
                m.consumption.get(r, 0) * p
                for task, row in zip(data.tasks, flags)
                for m, p in zip(task.modes, row)
            )
            <= cap
        )
    makespan = model.new_int_var(0, horizon, "makespan")
    model.add_max_equality(makespan, ends)
    predecessors, _, order = data.indexed()
    earliest_ends = [0] * len(data.tasks)
    for i in order:
        earliest_ends[i] = max([data.tasks[i].release, *[earliest_ends[j] for j in predecessors[i]]]) + min(
            m.duration for m in data.tasks[i].modes
        )
    model.add(makespan >= min(max(earliest_ends, default=0), horizon + 1))
    for r, capacity in data.capacities.items():
        if capacity:
            energy = sum(min(m.duration * m.demands.get(r, 0) for m in t.modes) for t in data.tasks)
            model.add(makespan >= min((energy + capacity - 1) // capacity, horizon + 1))
    aggregate_capacity = sum(data.capacities.values())
    if aggregate_capacity:
        energy = sum(min(m.duration * sum(m.demands.values()) for m in t.modes) for t in data.tasks)
        model.add(makespan >= min((energy + aggregate_capacity - 1) // aggregate_capacity, horizon + 1))
    model.minimize(makespan)
    if warm is not None:
        value = data.evaluate(warm)
        for i, (option, start) in enumerate(warm):
            model.add_hint(starts[i], start)
            model.add_hint(ends[i], start + data.tasks[i].modes[option].duration)
            model.add_hint(modes[i], option)
            for k, p in enumerate(flags[i]):
                model.add_hint(p, int(k == option))
        model.add_hint(makespan, value)
    return model, starts, modes, makespan


class ModeAdapter:
    version = "1"

    def __init__(self, data):
        self.data = data.model_copy(deep=True)
        self.blocks = self.data.partition_blocks()
        self.positions = {t.id: i for i, t in enumerate(self.data.tasks)}

    def validate_problem(self, problem):
        if (
            problem.family != "mode_schedule"
            or problem.adapter_version != "1"
            or problem.data != self.data.model_dump(mode="json")
            or problem.partitions != tuple(self.blocks)
        ):
            raise ConfigurationError("mode adapter differs from problem")

    def split(self, points):
        paths = []
        for block, ids in self.blocks.items():
            values = [[self.positions[t], *points[self.positions[t]]] for t in ids]
            end = max(start + self.data.tasks[i].modes[mode].duration for i, mode, start in values)
            paths.append(PathCandidate(partition=block, tasks=ids, payload={"values": values, "end": end}))
        return tuple(paths)

    def reconstruct(self, problem, selected):
        points = [None] * len(self.data.tasks)
        for path in selected:
            for i, mode, start in path.payload["values"]:
                points[i] = (mode, start)
        return points

    def validate_candidate(self, problem, path):
        try:
            horizon = self.data.horizon
            ids = self.blocks[path.partition]
            values = path.payload["values"]
            if (
                path.tasks != ids
                or len(values) != len(ids)
                or path.metrics
                or path.usage
                or set(path.payload) != {"values", "end"}
            ):
                return ["invalid mode path"]
            for task_id, (i, mode, start) in zip(ids, values):
                if (
                    type(i) is not int
                    or i != self.positions[task_id]
                    or type(mode) is not int
                    or type(start) is not int
                ):
                    return ["invalid block decisions"]
                task = self.data.tasks[i]
                if not 0 <= mode < len(task.modes):
                    return ["invalid execution mode"]
                option = task.modes[mode]
                if (
                    start < task.release
                    or start + option.duration > horizon
                    or task.latest_end is not None
                    and start + option.duration > task.latest_end
                ):
                    return ["invalid time window"]
                if option.duration and any(d > self.data.capacities[r] for r, d in option.demands.items()):
                    return ["infeasible mode"]
            if path.payload["end"] != max(
                start + self.data.tasks[i].modes[mode].duration for i, mode, start in values
            ):
                return ["invalid block end"]
            # Path-local checks use the original horizon and exact event sums.
            events = defaultdict(lambda: defaultdict(int))
            consumed = defaultdict(int)
            by_task = {self.data.tasks[i].id: (mode, start) for i, mode, start in values}
            for i, mode, start in values:
                option = self.data.tasks[i].modes[mode]
                for r, amount in option.consumption.items():
                    consumed[r] += amount
                if option.duration:
                    for r, amount in option.demands.items():
                        events[r][start] += amount
                        events[r][start + option.duration] -= amount
            for r, points in events.items():
                current = 0
                for time in sorted(points):
                    current += points[time]
                    if current > self.data.capacities[r]:
                        return ["internal renewable conflict"]
            if any(consumed[r] > cap for r, cap in self.data.budgets.items()):
                return ["internal budget violation"]
            for a, b in self.data.precedence:
                if a in by_task and b in by_task:
                    mode, start = by_task[a]
                    b_start = by_task[b][1]
                    if start + self.data.tasks[self.positions[a]].modes[mode].duration > b_start:
                        return ["internal precedence violation"]
            groups = self.data.permutation_groups
            present = [
                j for j in range(len(groups[0]) if groups else 0) if all(g[j] in by_task for g in groups)
            ]
            for j, k in itertools.combinations(present, 2):

                def finish(task_id):
                    mode, start = by_task[task_id]
                    return start + self.data.tasks[self.positions[task_id]].modes[mode].duration

                forward = all(finish(g[j]) <= by_task[g[k]][1] for g in groups)
                backward = all(finish(g[k]) <= by_task[g[j]][1] for g in groups)
                if not (forward or backward):
                    return ["internal permutation violation"]
            return []
        except KeyError, ValueError, TypeError, IndexError:
            return ["invalid mode path"]

    def validate_solution(self, problem, selected, budget):
        budget.check()
        try:
            self.data.evaluate(self.reconstruct(problem, selected))
            return []
        except ValueError, TypeError, IndexError:
            return ["infeasible mode schedule"]

    def candidate_score(self, problem, path):
        return -path.payload["end"]


class ModeRules:
    def __init__(self, adapter):
        self.adapter = adapter

    def validate_spec(self, spec):
        if spec.kind != "hard" or spec.scope != "global" or spec.parameters:
            raise UnsupportedFeature("mode rules require unmodified hard global scope")

    def violation(self, problem, selected, spec):
        try:
            self.adapter.data.evaluate(self.adapter.reconstruct(problem, selected))
            return 0
        except ValueError, KeyError, TypeError, IndexError:
            return 1


class ModeSelector:
    cooperative = True

    def __init__(self):
        self.hypergraph = CandidateHypergraph()

    def validate_capabilities(self, problem, registry):
        if problem.family != "mode_schedule" or problem.constraints != (
            ConstraintSpec(id="all_rules", plugin="mode_schedule_rules"),
        ):
            raise UnsupportedFeature("mode master requires its original rules")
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
        if problem.objective != expected:
            raise UnsupportedFeature("mode master implements declared makespan only")

    def prepare_hypergraph(self, ctx, bank, budget):
        budget.check()
        nodes = tuple(p.id for p in bank)
        relations = [
            SymbolicRelation(
                "rules", "exact_mode_schedule", nodes, {"model": ctx.adapter.data.model_dump(mode="json")}
            ),
            SymbolicRelation("objective", "global_maximum_end", nodes),
        ]
        self.hypergraph.update(bank, partition_edges(ctx.problem, bank), relations)
        budget.check()

    def solve(self, ctx, bank, budget, warm_start=()):
        self.validate_capabilities(ctx.problem, ctx.registry)
        data = ctx.adapter.data
        self.prepare_hypergraph(ctx, bank, budget)
        warm = ctx.adapter.reconstruct(ctx.problem, warm_start) if warm_start else None
        model, starts, modes, _ = mode_cp_model(data, budget, warm)
        choices = {p.id: model.new_bool_var("path_" + str(i)) for i, p in enumerate(bank)}
        self.hypergraph.encode_edges(model, choices, budget)
        warm_ids = {p.id for p in warm_start}
        for path in bank:
            budget.check()
            for i, mode, start in path.payload["values"]:
                model.add(starts[i] == start).only_enforce_if(choices[path.id])
                model.add(modes[i] == mode).only_enforce_if(choices[path.id])
            model.add_hint(choices[path.id], int(path.id in warm_ids))
        solver, status = solve_cp(model, budget, ctx.rng.randrange(2**30))
        self.hypergraph.solved_revision = self.hypergraph.revision
        selected = (
            tuple(p for p in bank if solver.value(choices[p.id]))
            if status in (cp_model.FEASIBLE, cp_model.OPTIMAL)
            else ()
        )
        return SelectionResult(
            selected=selected,
            status="INFEASIBLE_RESTRICTED_BANK"
            if status == cp_model.INFEASIBLE
            else solver.status_name(status),
            proof_scope="bank" if status == cp_model.OPTIMAL else "none",
            phase_optimal=(status == cp_model.OPTIMAL,),
        )


class ModeSeedGenerator:
    cooperative = True

    def __init__(self, initial):
        self.initial = tuple(tuple(point) for point in initial)
        self.emitted = False

    @property
    def exhausted(self):
        return self.emitted

    def checkpoint_state(self):
        return {"emitted": self.emitted}

    def restore_state(self, state):
        self.emitted = state["emitted"]

    def generate(self, ctx, budget):
        if self.emitted:
            return
        budget.check()
        ctx.adapter.data.evaluate(self.initial)
        budget.check()
        self.emitted = True
        yield SolutionProposal(paths=ctx.adapter.split(self.initial))


class ModeConstructGenerator:
    cooperative = True
    stateless = True

    def generate(self, ctx, budget):
        try:
            points = ctx.adapter.data.construct(budget, ctx.rng)
            if points is not None:
                yield SolutionProposal(paths=ctx.adapter.split(points))
        except BudgetExpired:
            return


class ModeCPGenerator:
    cooperative = True

    def __init__(self, adaptive=False, patience=2, fix_starts=True, neighborhood="random", fix_order=False):
        if (
            type(adaptive) is not bool
            or type(fix_starts) is not bool
            or type(fix_order) is not bool
            or (fix_order and fix_starts)
            or type(patience) is not int
            or patience < 1
            or neighborhood not in ("random", "critical")
        ):
            raise ConfigurationError(
                "adaptive/fix_starts/fix_order must be boolean; patience positive; neighborhood random or critical; "
                "fix_order requires fix_starts=False"
            )
        self.adaptive, self.patience, self.fix_starts = adaptive, patience, fix_starts
        self.neighborhood, self.fix_order = neighborhood, fix_order
        self.round = self.stalls = self.full_relaxations = 0
        self.best = None

    def checkpoint_state(self):
        return {
            "round": self.round,
            "adaptive": self.adaptive,
            "patience": self.patience,
            "fix_starts": self.fix_starts,
            "neighborhood": self.neighborhood,
            "fix_order": self.fix_order,
            "stalls": self.stalls,
            "best": self.best,
            "full_relaxations": self.full_relaxations,
        }

    def restore_state(self, state):
        if (
            state.get("fix_order", False) != self.fix_order
            or state.get("neighborhood", "random") != self.neighborhood
            or state.get("adaptive", False) != self.adaptive
            or state.get("patience", 2) != self.patience
            or state.get("fix_starts", True) != self.fix_starts
        ):
            raise CheckpointError("mode neighborhood policy changed")
        values = [state["round"], state.get("stalls", 0), state.get("full_relaxations", 0)]
        best = state.get("best")
        if (
            any(type(v) is not int or v < 0 for v in values)
            or best is not None
            and (type(best) is not int or best < 0)
        ):
            raise CheckpointError("invalid mode neighborhood state")
        self.round, self.stalls, self.full_relaxations = values
        self.best = best

    @property
    def diagnostics(self):
        return {
            "adaptive": self.adaptive,
            "fix_starts": self.fix_starts,
            "neighborhood": self.neighborhood,
            "fix_order": self.fix_order,
            "rounds": self.round,
            "stalled_rounds": self.stalls,
            "full_relaxations": self.full_relaxations,
            "best_observed_makespan": self.best,
        }

    def critical_blocks(self, adapter, warm):
        """Trace tight precedence/unit-capacity arcs back from latest finishes.

        For cumulative resources, only precedence arcs are used: a pairwise
        machine order would be an incorrect description of those resources.
        This graph guides search only; the complete CP model enforces feasibility.
        """
        data = adapter.data
        ends = [s + t.modes[k].duration for t, (k, s) in zip(data.tasks, warm)]
        incoming = [[] for _ in data.tasks]
        for a, b in data.precedence:
            i, j = adapter.positions[a], adapter.positions[b]
            if ends[i] == warm[j][1]:
                incoming[j].append(i)
        for resource, capacity in data.capacities.items():
            if capacity != 1:
                continue
            users = sorted(
                (
                    i
                    for i, t in enumerate(data.tasks)
                    if t.modes[warm[i][0]].demands.get(resource, 0) == 1 and ends[i] > warm[i][1]
                ),
                key=lambda i: (warm[i][1], i),
            )
            for i, j in itertools.pairwise(users):
                if ends[i] == warm[j][1]:
                    incoming[j].append(i)
        last = max(ends)
        pending = [i for i, end in enumerate(ends) if end == last]
        critical = set(pending)
        while pending:
            for i in incoming[pending.pop()]:
                if i not in critical:
                    critical.add(i)
                    pending.append(i)
        return {b for b, ids in adapter.blocks.items() if any(adapter.positions[t] in critical for t in ids)}

    def relaxed_blocks(self, adapter, warm, rng):
        """Expand on observed global stalls; periodically remove every incumbent fixing."""
        value = adapter.data.evaluate(warm)
        if self.best is None or value < self.best:
            self.best, self.stalls = value, 0
        else:
            self.stalls += 1
        blocks = list(adapter.blocks)
        fraction = (0.2, 0.4, 0.7, 1.0)[min(3, self.stalls // self.patience)]
        count = len(blocks) if self.round % 4 == 0 else max(1, math.ceil(len(blocks) * fraction))
        if count == len(blocks):
            self.full_relaxations += 1
            return set(blocks)
        if self.neighborhood == "critical":
            # Keep random peers so that a critical-chain heuristic cannot exclude
            # mode changes on currently noncritical jobs. Full release still occurs.
            critical = sorted(self.critical_blocks(adapter, warm))
            chosen = set(rng.sample(critical, min(len(critical), max(1, (count + 1) // 2))))
            chosen.update(rng.sample([b for b in blocks if b not in chosen], count - len(chosen)))
            return chosen
        # Always include a terminal block; random peers explore coupled mode/resource changes.
        anchor = max(
            blocks,
            key=lambda b: max(
                warm[adapter.positions[t]][1]
                + adapter.data.tasks[adapter.positions[t]].modes[warm[adapter.positions[t]][0]].duration
                for t in adapter.blocks[b]
            ),
        )
        return {anchor, *rng.sample([b for b in blocks if b != anchor], count - 1)}

    def generate(self, ctx, budget):
        self.round += 1
        adapter = ctx.adapter
        data = adapter.data
        warm = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else None
        work = budget.child(budget.remaining * 0.8)
        try:
            from .schedule_templates import parallel_cp_model, parallel_structure

            if parallel_structure(data) is not None:
                model, _, decode = parallel_cp_model(data, work, warm)
                solver, status = solve_cp(model, work, ctx.rng.randrange(2**30))
                if status in (cp_model.FEASIBLE, cp_model.OPTIMAL):
                    points = decode(solver)
                    if data.evaluate(points) != round(solver.objective_value):
                        raise ValidationError("parallel objective mismatch")
                    yield SolutionProposal(paths=adapter.split(points))
                return
            model, starts, modes, makespan = mode_cp_model(data, work, warm)
            if warm is not None and (self.adaptive or self.neighborhood == "critical" or self.round % 4):
                blocks = list(adapter.blocks)
                relaxed = (
                    self.relaxed_blocks(adapter, warm, ctx.rng)
                    if self.adaptive or self.neighborhood == "critical"
                    else set(ctx.rng.sample(blocks, max(1, len(blocks) // 2)))
                )
                if self.adaptive or self.neighborhood == "critical":
                    model.add(makespan < data.evaluate(warm))
                fixed = set()
                for block, ids in adapter.blocks.items():
                    if block not in relaxed:
                        for task in ids:
                            i = adapter.positions[task]
                            fixed.add(i)
                            model.add(modes[i] == warm[i][0])
                            if self.fix_starts:
                                model.add(starts[i] == warm[i][1])
                if self.fix_order:
                    # Retain the unary-resource order of fixed tasks, not their
                    # absolute times. Relaxed tasks may move across that order.
                    for resource, capacity in data.capacities.items():
                        work.check()
                        if capacity != 1:
                            continue
                        users = sorted(
                            (
                                i
                                for i in fixed
                                if data.tasks[i].modes[warm[i][0]].demands.get(resource, 0) == 1
                                and data.tasks[i].modes[warm[i][0]].duration > 0
                            ),
                            key=lambda i: (warm[i][1], i),
                        )
                        for i, j in itertools.pairwise(users):
                            model.add(starts[j] >= starts[i] + data.tasks[i].modes[warm[i][0]].duration)
            solver, status = solve_cp(model, work, ctx.rng.randrange(2**30))
            if status in (cp_model.FEASIBLE, cp_model.OPTIMAL):
                points = [(solver.value(m), solver.value(s)) for m, s in zip(modes, starts)]
                if data.evaluate(points) != round(solver.objective_value):
                    raise ValidationError("native mode objective mismatch")
                yield SolutionProposal(paths=adapter.split(points))
        except BudgetExpired:
            return
