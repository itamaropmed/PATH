"""Validated pattern-bank adapter for scalar/vector bin packing and conflicts."""

from __future__ import annotations

from collections import defaultdict
import time

import numpy as np
from ortools.sat.python import cp_model
from pydantic import Field, StrictInt, model_validator

from .budget import Budget
from .errors import BudgetExpired, ConfigurationError, ValidationError
from .hypergraph import Hyperedge
from .models import (
    ConstraintSpec,
    KPISpec,
    ObjectiveSpec,
    PathCandidate,
    PluginSpec,
    ProblemSpec,
    SolutionProposal,
    SolveConfig,
    SolveResult,
    Status,
    Spec,
)


class PackingModel(Spec):
    id: str = "packing"
    sizes: tuple[tuple[StrictInt, ...], ...] = Field(min_length=1)
    capacities: tuple[StrictInt, ...] = Field(min_length=1)
    conflicts: tuple[tuple[StrictInt, StrictInt], ...] = ()

    @model_validator(mode="after")
    def validate_packing(self):
        if any(c <= 0 or c > 10**12 for c in self.capacities):
            raise ValueError("positive bounded capacities required")
        if any(
            len(row) != len(self.capacities) or any(v < 0 or v > c for v, c in zip(row, self.capacities))
            for row in self.sizes
        ):
            raise ValueError("item dimensions must fit the declared capacities")
        n = len(self.sizes)
        if any(a == b or not 0 <= a < n or not 0 <= b < n for a, b in self.conflicts):
            raise ValueError("invalid conflict")
        if any(sum(row[d] for row in self.sizes) > 2**60 for d in range(len(self.capacities))):
            raise ValueError("resource arithmetic exceeds supported integer range")
        return self

    def lower_bound(self):
        return max(
            [
                1,
                *[
                    (sum(row[d] for row in self.sizes) + cap - 1) // cap
                    for d, cap in enumerate(self.capacities)
                ],
                *[sum(2 * row[d] > cap for row in self.sizes) for d, cap in enumerate(self.capacities)],
            ]
        )

    def evaluate(self, bins):
        bins = tuple(tuple(items) for items in bins)
        seen = set()
        for items in bins:
            for item in items:
                if type(item) is not int or not 0 <= item < len(self.sizes) or item in seen:
                    raise ValueError("invalid or duplicate item")
                seen.add(item)
            if any(sum(self.sizes[item][d] for item in items) > cap for d, cap in enumerate(self.capacities)):
                raise ValueError("bin capacity violation")
            members = set(items)
            if any(a in members and b in members for a, b in self.conflicts):
                raise ValueError("bin conflict")
        if seen != set(range(len(self.sizes))):
            raise ValueError("missing items")
        return sum(bool(items) for items in bins)

    def canonical(self, bins, upper):
        nonempty = sorted((sorted(items) for items in bins if items), key=lambda items: items[0])
        if len(nonempty) > upper:
            raise ValueError("too many bins")
        return nonempty + [[] for _ in range(upper - len(nonempty))]

    def first_fit(self, priorities=None, budget=None):
        sizes = np.array(self.sizes, dtype=np.int64)
        capacity = np.array(self.capacities, dtype=np.int64)
        scores = np.max(sizes / capacity, axis=1)
        order = (
            sorted(range(len(sizes)), key=lambda i: (-float(scores[i]), i))
            if priorities is None
            else sorted(range(len(sizes)), key=lambda i: priorities[i])
        )
        remaining = np.empty((max(1, len(sizes)), len(capacity)), dtype=np.int64)
        bins = []
        assigned = {}
        adjacency = defaultdict(set)
        for a, b in self.conflicts:
            adjacency[a].add(b)
            adjacency[b].add(a)
        for item in order:
            if budget:
                budget.check()
            fits = np.flatnonzero(np.all(remaining[: len(bins)] >= sizes[item], axis=1))
            blocked = {assigned[j] for j in adjacency[item] if j in assigned}
            chosen = next((int(k) for k in fits if int(k) not in blocked), len(bins))
            if chosen == len(bins):
                bins.append([])
                remaining[chosen] = capacity
            bins[chosen].append(item)
            remaining[chosen] -= sizes[item]
            assigned[item] = chosen
        self.evaluate(bins)
        return self.canonical(bins, len(bins))

    def problem(self, registry, seed):
        self.evaluate(seed)
        upper = len(seed)
        adapter = PackingAdapter(self, upper, seed)
        registry.register("adapter", "packing", adapter)
        registry.register("constraint", "packing_rules", PackingRules(adapter))
        registry.register("generator", "packing_seed", PackingSeedGenerator)
        registry.register("generator", "packing_patterns", PackingGenerator)
        registry.register("generator", "packing_lns", PackingCPGenerator)
        from .packing_native import PackingNativeGenerator

        registry.register("generator", "packing_native", PackingNativeGenerator)
        problem = ProblemSpec(
            id=self.id,
            family="pattern_packing",
            adapter="packing",
            partitions=tuple(map(str, range(upper))),
            data={"model": self.model_dump(mode="json"), "upper": upper},
            objective=ObjectiveSpec(kpis=(KPISpec(id="bins", role="penalty"),)),
            constraints=(ConstraintSpec(id="item_coverage", plugin="packing_rules"),),
        )
        return problem, adapter

    def solve(
        self,
        seconds=60,
        *,
        workers=8,
        seed=0,
        continuous=False,
        on_incumbent=None,
        native=False,
        native_executable=None,
        initial=None,
        stop_when_proven=True,
    ):
        from .engine import Optimizer
        from .registry import default_registry

        started = time.monotonic()
        if type(stop_when_proven) is not bool:
            raise ConfigurationError("stop_when_proven must be boolean")
        SolveConfig(
            time_limit_s=seconds,
            workers=workers,
            seed=seed,
            scheduler="asynchronous" if continuous else "checkpointed",
        )
        budget = Budget.seconds(seconds, workers)
        try:
            if initial is None:
                initial = self.first_fit(budget=budget)
            else:
                initial = [list(items) for items in initial]
                initial = self.canonical(initial, self.evaluate(initial))
                budget.check()
        except BudgetExpired:
            return SolveResult(
                status=Status.NO_FEASIBLE_SOLUTION,
                elapsed_s=time.monotonic() - started,
                stop_reason="initialization_deadline",
            )
        registry = default_registry()
        problem, _ = self.problem(registry, initial)
        strategies = [{"name": "packing_patterns"}, {"name": "packing_lns"}]
        weights = [1, 7]
        if native:
            from .packing_native import executable_path

            native_executable = executable_path(native_executable)
            strategies = [{"name": "packing_native", "parameters": {"executable": native_executable}}]
            weights = [1]
        generator_specs = (
            (PluginSpec(name="packing_native", parameters={"executable": native_executable}),)
            if native
            else (
                PluginSpec(
                    name="parallel",
                    parameters={
                        "strategies": strategies,
                        "worker_weights": weights,
                        "timeout_policy": "continue",
                    },
                ),
            )
        )
        config = SolveConfig(
            time_limit_s=max(1e-9, budget.remaining),
            workers=workers,
            seed=seed,
            alpha=max(8 * len(initial), len(initial)),
            checkpoint_interval_s=min(12, max(3, seconds / 4)),
            selection_fraction=0.2,
            scheduler="asynchronous" if continuous else "checkpointed",
            selector=PluginSpec(name="hypergraph"),
            generators=(PluginSpec(name="packing_seed"), *generator_specs),
        )
        original_bound = self.lower_bound()

        def reached(elapsed, paths, report):
            if report.raw.get("bins") != original_bound:
                return False
            return self.evaluate(p.payload["items"] for p in paths) == original_bound

        result = Optimizer(registry).solve(
            problem,
            config,
            full_budget=not native,
            on_incumbent=on_incumbent,
            stop_when=reached if stop_when_proven else None,
        )
        update = {"elapsed_s": time.monotonic() - started}
        if result.selected and result.status == Status.FEASIBLE and not result.errors:
            actual = self.evaluate(p.payload["items"] for p in result.selected)
            if (
                result.objective is None
                or result.objective.raw != {"bins": actual}
                or result.objective.value != -actual
            ):
                raise ValidationError("original packing score disagrees with SDK objective")
            if actual == original_bound:
                update.update(proof_scope="global", bound=-float(actual), phase_optimal=(True,))
                if result.stop_reason == "target_reached":
                    update["stop_reason"] = "global_bound"
        return result.model_copy(update=update)


class PackingSeedGenerator:
    cooperative = True

    def __init__(self):
        self.exhausted = False

    def checkpoint_state(self):
        return {"exhausted": self.exhausted}

    def restore_state(self, state):
        from .errors import CheckpointError

        if not isinstance(state, dict) or type(state.get("exhausted")) is not bool:
            raise CheckpointError("invalid packing seed checkpoint")
        self.exhausted = state["exhausted"]

    def generate(self, ctx, budget):
        if self.exhausted:
            return
        budget.check()
        paths = ctx.adapter.split(ctx.adapter.seed)
        self.exhausted = True
        yield SolutionProposal(paths=paths)


def packing_cp_model(data, upper, budget, warm=None):
    """Linear-size interval/cumulative formulation with exact bin-count symmetry."""
    model = cp_model.CpModel()
    n = len(data.sizes)
    assignments = []
    intervals = []
    prefix = []
    for i in range(n):
        budget.check()
        variable = model.new_int_var(0, upper - 1, "bin_" + str(i))
        assignments.append(variable)
        intervals.append(model.new_fixed_size_interval_var(variable, 1, "item_" + str(i)))
        maximum = model.new_int_var(0, upper - 1, "prefix_" + str(i))
        prefix.append(maximum)
        if i == 0:
            model.add(variable == 0)
            model.add(maximum == 0)
        else:
            # First-appearance labels represent every packing and prohibit gaps.
            model.add(variable <= prefix[i - 1] + 1)
            model.add_max_equality(maximum, [prefix[i - 1], variable])
    for d, capacity in enumerate(data.capacities):
        budget.check()
        model.add_cumulative(intervals, [row[d] for row in data.sizes], capacity)
        large = [intervals[i] for i, row in enumerate(data.sizes) if 2 * row[d] > capacity]
        if len(large) > 1:
            model.add_no_overlap(large)
    for a, b in data.conflicts:
        model.add(assignments[a] != assignments[b])
    used = model.new_int_var(data.lower_bound(), upper, "bins_used")
    model.add(used == prefix[-1] + 1)
    model.minimize(used)
    if warm is not None:
        canonical = data.canonical(warm, upper)
        point = {item: k for k, items in enumerate(canonical) for item in items}
        for i, variable in enumerate(assignments):
            model.add_hint(variable, point[i])
        model.add_hint(used, data.evaluate(warm))
    return model, assignments, used


class PackingAdapter:
    version = "1"

    def __init__(self, data, upper, seed):
        self.data = data.model_copy(deep=True)
        self.upper = upper
        self.seed = seed

    def validate_problem(self, problem):
        if problem.data != {"model": self.data.model_dump(mode="json"), "upper": self.upper}:
            raise ConfigurationError("packing input differs from its adapter")

    def path(self, index, items):
        items = sorted(items)
        return PathCandidate(
            partition=str(index),
            tasks=tuple(map(str, items)),
            payload={"items": items},
            metrics={"bins": int(bool(items))},
        )

    def split(self, bins):
        bins = self.data.canonical(bins, self.upper)
        return tuple(self.path(k, items) for k, items in enumerate(bins))

    def reconstruct(self, problem, selected):
        return [p.payload["items"] for p in sorted(selected, key=lambda p: int(p.partition))]

    def validate_candidate(self, problem, path):
        try:
            items = path.payload["items"]
            index = int(path.partition)
            if (
                not 0 <= index < self.upper
                or path.partition != str(index)
                or path.tasks != tuple(map(str, items))
                or sorted(items) != items
            ):
                return ["invalid bin pattern"]
            if len(items) != len(set(items)) or any(
                type(i) is not int or not 0 <= i < len(self.data.sizes) for i in items
            ):
                return ["invalid items"]
            if path.metrics != {"bins": float(bool(items))} or path.usage or set(path.payload) != {"items"}:
                return ["invalid pattern metrics"]
            if any(
                sum(self.data.sizes[i][d] for i in items) > cap for d, cap in enumerate(self.data.capacities)
            ):
                return ["capacity violation"]
            members = set(items)
            if any(a in members and b in members for a, b in self.data.conflicts):
                return ["conflict violation"]
            return []
        except KeyError, ValueError, TypeError:
            return ["invalid bin pattern"]

    def validate_solution(self, problem, selected, budget):
        budget.check()
        try:
            self.data.evaluate(self.reconstruct(problem, selected))
            return []
        except ValueError:
            return ["invalid packing"]

    def candidate_score(self, problem, path):
        return (
            -path.metrics["bins"],
            sum(
                self.data.sizes[i][d] / cap
                for i in path.payload["items"]
                for d, cap in enumerate(self.data.capacities)
            ),
        )


class PackingRules:
    def __init__(self, adapter):
        self.adapter = adapter

    def validate_spec(self, spec):
        if spec.kind != "hard" or spec.scope != "global" or spec.parameters:
            raise ConfigurationError("packing rules require hard global scope")

    def violation(self, problem, selected, spec):
        try:
            self.adapter.data.evaluate(self.adapter.reconstruct(problem, selected))
            return 0
        except ValueError, KeyError, TypeError:
            return 1

    def hypergraph_edges(self, problem, paths, spec):
        membership = defaultdict(list)
        for path in paths:
            key = path.id
            for item in path.tasks:
                membership[item].append((key, 1))
        return [
            Hyperedge("item:" + str(i), tuple(membership[str(i)]), 1, 1, "item_coverage")
            for i in range(len(self.adapter.data.sizes))
        ]


class PackingGenerator:
    cooperative = True

    def __init__(self):
        self.best = None

    def checkpoint_state(self):
        return {"best": self.best}

    def restore_state(self, state):
        self.best = state["best"]

    def generate(self, ctx, budget):
        a = ctx.adapter
        data = a.data
        if self.best is None:
            self.best = a.seed
            yield SolutionProposal(paths=a.split(self.best))
            for k in range(a.upper):
                if budget.expired:
                    return
                yield a.path(k, [])
            return
        if ctx.incumbent:
            current = a.reconstruct(ctx.problem, ctx.incumbent)
            if data.evaluate(current) < data.evaluate(self.best):
                self.best = current
        best = data.evaluate(self.best)
        if best == data.lower_bound():
            return
        work = budget.child(budget.remaining * 0.6)
        variants = 0
        while work.remaining > 0.05 and variants < 3:
            scores = [
                -max(size / cap for size, cap in zip(row, data.capacities)) * (0.8 + 0.4 * ctx.rng.random())
                for row in data.sizes
            ]
            try:
                packing = data.first_fit(scores, work)
            except BudgetExpired:
                return
            value = data.evaluate(packing)
            if value <= a.upper:
                if value < best:
                    self.best = packing
                    best = value
                yield SolutionProposal(paths=a.split(packing))
                variants += 1


class PackingCPGenerator:
    cooperative = True

    def __init__(self):
        self.round = 0

    def checkpoint_state(self):
        return {"round": self.round}

    def restore_state(self, state):
        self.round = state["round"]

    def generate(self, ctx, budget):
        a = ctx.adapter
        data = a.data
        self.round += 1
        warm = a.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else a.seed
        yield SolutionProposal(paths=a.split(warm))
        if data.evaluate(warm) == data.lower_bound():
            return
        work = budget.child(budget.remaining * 0.7)
        try:
            bins = repack_neighbourhood(data, warm, ctx.rng, work, full_refresh=self.round % 5 == 0)
            if bins is not None:
                yield SolutionProposal(paths=a.split(bins))
        except BudgetExpired:
            return


def repack_neighbourhood(data, warm, rng, budget, *, full_refresh=False):
    """Repack only destroyed bins, retaining every fixed bin outside the subproblem.

    Low-slack neighbourhoods cannot remove a bin even in principle. Select a
    dimensionally promising set before spending CP time; periodic full refreshes
    retain access to moves beyond this heuristic neighbourhood.
    """
    count = data.evaluate(warm)
    nonempty = [list(items) for items in warm if items]
    if count <= data.lower_bound():
        return None
    loads = [
        tuple(sum(data.sizes[i][d] for i in items) / cap for d, cap in enumerate(data.capacities))
        for items in nonempty
    ]
    ranked = sorted(range(count), key=lambda k: (max(loads[k]), sum(loads[k]), rng.random()))
    if full_refresh or count <= 8:
        free = set(range(count))
    else:
        # Keep mostly underfilled bins, with random replacements for exploration.
        free = set()
        for size in (8, 16, 32, 64, 96):
            size = min(size, count)
            chosen = ranked[:size]
            if rng.random() < 0.3:
                chosen = rng.sample(ranked[: min(count, size * 3)], size)
            if all(sum(loads[k][d] for k in chosen) <= size - 1 + 1e-12 for d in range(len(data.capacities))):
                free = set(chosen)
                break
        if not free:
            return None
    items = sorted(i for k in free for i in nonempty[k])
    local = {item: i for i, item in enumerate(items)}
    subproblem = PackingModel(
        sizes=tuple(data.sizes[i] for i in items),
        capacities=data.capacities,
        conflicts=tuple((local[a], local[b]) for a, b in data.conflicts if a in local and b in local),
    )
    seed = [[local[i] for i in nonempty[k]] for k in sorted(free)]
    if subproblem.lower_bound() >= len(free):
        return None
    model, variables, used = packing_cp_model(subproblem, len(free), budget, seed)
    model.add(used <= len(free) - 1)
    budget.check()
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = budget.remaining
    solver.parameters.num_search_workers = budget.workers
    solver.parameters.random_seed = rng.randrange(2**30)
    status = solver.solve(model)
    if status not in (cp_model.FEASIBLE, cp_model.OPTIMAL):
        return None
    replacement = [[] for _ in free]
    for i, variable in enumerate(variables):
        replacement[solver.value(variable)].append(items[i])
    merged = [bin_items for k, bin_items in enumerate(nonempty) if k not in free] + replacement
    if data.evaluate(merged) != count - len(free) + solver.value(used):
        raise ValidationError("repacked objective disagrees with full packing validator")
    return data.canonical(merged, len(warm))


def packing_assignment_model(data, upper, budget, warm=None, *, max_variables=250_000):
    """Alternative exact Boolean formulation with bin activation and clique symmetry.

    Explicitly size-gated: a compact interval formulation remains available for
    cases where an item-by-bin matrix cannot be built within a sensible budget.
    """
    from .errors import UnsupportedFeature

    n = len(data.sizes)
    if n * upper > max_variables or len(data.conflicts) * upper > 2_000_000:
        raise UnsupportedFeature("packing assignment matrix exceeds configured size limit")
    model = cp_model.CpModel()
    variables = []
    for i in range(n):
        budget.check()
        row = [model.new_bool_var(f"item_{i}_bin_{b}") for b in range(upper)]
        model.add_exactly_one(row)
        variables.append(row)
    used = [model.new_bool_var("used_" + str(b)) for b in range(upper)]
    for b in range(upper):
        budget.check()
        count = sum(row[b] for row in variables)
        model.add(count >= used[b])
        model.add(count <= n * used[b])
        for d, capacity in enumerate(data.capacities):
            model.add(sum(data.sizes[i][d] * variables[i][b] for i in range(n)) <= capacity * used[b])
        if b:
            model.add(used[b - 1] >= used[b])
        for a, c in data.conflicts:
            model.add(variables[a][b] + variables[c][b] <= 1)
    # A set of items exceeding half capacity in one dimension is a proven clique.
    cliques = [
        [i for i, row in enumerate(data.sizes) if 2 * row[d] > cap] for d, cap in enumerate(data.capacities)
    ]
    anchors = max(cliques, key=len)
    if not anchors:
        anchors = [0]
    if len(anchors) > upper:
        raise ConfigurationError("upper bound is smaller than a proven incompatibility clique")
    for b, i in enumerate(anchors):
        model.add(variables[i][b] == 1)
    total = sum(used)
    model.add(total >= data.lower_bound())
    model.minimize(total)
    if warm is not None:
        data.evaluate(warm)
        owner = {i: b for b, items in enumerate(warm) for i in items}
        renumber = {owner[item]: b for b, item in enumerate(anchors)}
        if len(renumber) != len(anchors):
            raise ValidationError("warm start violates the anchor clique")
        for b, items in enumerate(warm):
            if items and b not in renumber:
                renumber[b] = len(renumber)
        for i, row in enumerate(variables):
            budget.check()
            for b, variable in enumerate(row):
                model.add_hint(variable, int(renumber[owner[i]] == b))
        warm_count = data.evaluate(warm)
        for b, variable in enumerate(used):
            model.add_hint(variable, int(b < warm_count))
    return model, variables, total
