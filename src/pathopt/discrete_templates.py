"""Original public-data adapters for seven discrete catalogue problems.

Models share PATH's algebraic bank pipeline, not a vendor runtime. Original-rule
validators operate on domain solutions, independently of the compiled expressions.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from time import monotonic
from typing import ClassVar

from pydantic import Field, StrictInt, model_validator

from .budget import Budget
from .errors import BudgetExpired, ConfigurationError, ValidationError
from .modeling import Model
from .models import SolutionProposal, SolveResult, Spec, Status


DISCRETE_TEMPLATES = {
    "facility-location-problem-flp": "flp",
    "capacitated-facility-location-problem-cflp": "cflp",
    "quadratic-assignment-problem-qap": "qap",
    "car-sequencing": "car",
    "simple-assembly-line-balancing-problem-salbp": "salbp",
    "steel-mill-slab-design-problem": "steel",
    "social-golfer-problem": "social",
}
MAX_CELLS = 2_000_000


def _matrix(rows, n, m, *, nonnegative=True):
    if not 1 <= n <= 2000 or not 1 <= m <= 2000 or n * m > MAX_CELLS:
        raise ValueError("matrix dimensions exceed supported input limits")
    if len(rows) != n or any(len(r) != m for r in rows):
        raise ValueError("matrix shape mismatch")
    if any(abs(x) > 10**12 or (nonnegative and x < 0) for r in rows for x in r):
        raise ValueError("matrix coefficient out of range")


def _indices(values, n, upper):
    if (
        not isinstance(values, (tuple, list))
        or len(values) != n
        or any(type(x) is not int or not 0 <= x < upper for x in values)
    ):
        raise ValidationError("complete in-range integer assignments required")


def _size_guard(size):
    if size > 250_000:
        raise ConfigurationError("model exceeds 250,000 decision/lookup cells; use a specialized generator")


@dataclass
class BuiltTemplate:
    model: Model
    decode: object
    encode: object


@dataclass(frozen=True)
class TemplateResult:
    raw: object
    solution: object
    objective: float | None
    elapsed_s: float

    @property
    def errors(self):
        return self.raw.errors

    @property
    def proof_scope(self):
        return self.raw.proof_scope

    @property
    def status(self):
        return self.raw.status


class DiscreteInstance(Spec):
    family: ClassVar[str]

    def solve(
        self,
        seconds=10,
        *,
        workers=1,
        seed=0,
        alpha=None,
        initial=None,
        on_incumbent=None,
        continuous=False,
        generation="auto",
        executable=None,
        native_slice_s=None,
        native_continuation=None,
        checkpoint_path=None,
        resume_from=None,
        replan=False,
        cancel=None,
        stop_when_proven=True,
    ):
        started = monotonic()
        if (
            type(seconds) not in (int, float)
            or not math.isfinite(seconds)
            or seconds <= 0
            or type(workers) is not int
            or not 1 <= workers <= 128
        ):
            raise ConfigurationError("positive finite seconds and 1..128 workers required")
        budget = Budget.seconds(seconds, workers, cancel)
        if (
            type(seed) is not int
            or not 0 <= seed < 2**31
            or type(continuous) is not bool
            or type(replan) is not bool
        ):
            raise ConfigurationError("invalid seed or scheduler flag")
        from .discrete_native import NativeDiscreteGenerator, find_discrete_native
        from .registry import default_registry

        if generation not in ("auto", "algebraic", "native", "hybrid") or type(stop_when_proven) is not bool:
            raise ConfigurationError("invalid generation mode or stopping policy")
        available = (
            find_discrete_native(executable)
            if self.family in ("flp", "car", "social") and generation != "algebraic"
            else None
        )
        use_native = available is not None and generation != "algebraic"
        if generation in ("native", "hybrid") and not use_native:
            raise ConfigurationError("selected native generator is unavailable for this family")

        def exhausted():
            elapsed = monotonic() - started
            cancelled = budget.cancelled.is_set()
            raw = SolveResult(
                status=Status.CANCELLED if cancelled else Status.NO_FEASIBLE_SOLUTION,
                elapsed_s=elapsed,
                stop_reason="cancelled" if cancelled else "model_build_deadline",
            )
            return TemplateResult(raw, None, None, elapsed)

        try:
            budget.check()
            built = self.build(budget)
        except BudgetExpired:
            return exhausted()
        common = self.initial() if initial is None else initial
        if common is not None:
            self.evaluate(common)
        names = [v["name"] for v in built.model._variables]

        def generate(ctx, work):
            current = common
            if ctx.incumbent:
                point = ctx.adapter.reconstruct(ctx.problem, ctx.incumbent)
                current = built.decode(dict(zip(names, point)))
            if current is None:
                return
            best = self.evaluate(current)
            encoded = built.encode(current)
            yield SolutionProposal(paths=ctx.adapter.split([encoded[n] for n in names]))
            # Cheap domain-preserving swaps feed additional columns before CP-LNS.
            for _ in range(0 if use_native else 64):
                work.check()
                trial = self.neighbor(current, ctx.rng)
                try:
                    cost = self.evaluate(trial)
                except ValidationError:
                    continue
                if cost < best:
                    current, best = trial, cost
                    encoded = built.encode(current)
                    yield SolutionProposal(paths=ctx.adapter.split([encoded[n] for n in names]))

        built.model.register_generator("domain_seed_swap", generate, cooperative=True, stateless=True)

        def observe(elapsed, values, objective):
            domain = built.decode(values)
            actual = self.evaluate(domain)
            if not math.isclose(actual, objective, rel_tol=1e-12, abs_tol=1e-7):
                raise ValidationError("domain objective disagrees with algebraic objective")
            if on_incumbent:
                on_incumbent(monotonic() - started, domain, actual)

        try:
            budget.check()
        except BudgetExpired:
            return exhausted()
        registry = default_registry()
        strategies = ["domain_seed_swap"]
        native_generator = None
        if use_native:
            native_generator = NativeDiscreteGenerator(
                self, built, common, available, slice_s=native_slice_s, continuation=native_continuation
            )

            def factory():
                return native_generator

            factory.cooperative = True
            registry.register("generator", "discrete_native", factory)
            strategies.append("discrete_native")
        if not use_native or generation == "hybrid":
            if self.family in ("car", "social", "qap"):
                strategies.append("structured_cycles")
            strategies.append("cpsat_lns")
        lower_bound = self.lower_bound()
        result = built.model.solve(
            seconds=budget.remaining,
            workers=workers,
            seed=seed,
            alpha=alpha,
            generators=strategies,
            registry=registry,
            stop_when=(lambda elapsed, values, objective: objective == lower_bound)
            if stop_when_proven
            else None,
            checkpoint_interval_s=min(2, max(0.1, seconds / 4)),
            continuous=continuous,
            checkpoint_path=checkpoint_path,
            resume_from=resume_from,
            replan=replan,
            cancel=cancel,
            on_incumbent=observe,
        )
        solution = built.decode(result.values) if result.values else None
        actual = self.evaluate(solution) if solution is not None else None
        if actual is not None and not math.isclose(actual, result.objective, rel_tol=1e-12, abs_tol=1e-7):
            raise ValidationError("final domain objective mismatch")
        raw = result.raw.model_copy(
            update={
                "diagnostics": dict(
                    result.raw.diagnostics,
                    discrete_generation="native" if use_native else "algebraic",
                    native_discrete=native_generator.diagnostics if native_generator is not None else None,
                    original_lower_bound=lower_bound,
                )
            }
        )
        # Only independent original bounds can promote a bank result.
        # Cancellation and plugin failures retain their original proof semantics.
        if actual == lower_bound and not raw.errors and raw.status == Status.FEASIBLE:
            raw = raw.model_copy(
                update={"proof_scope": "global", "bound": -float(lower_bound), "phase_optimal": (True,)}
            )
        return TemplateResult(raw, solution, actual, monotonic() - started)

    def lower_bound(self):
        """Independent original-problem bounds; no bank-optimality inference."""
        if self.family == "flp":
            return sum(min(row) for row in self.distance)
        if self.family == "cflp":
            return (
                sum(min(row[i] for row in self.costs) for i in range(len(self.demand))) + min(self.opening)
            ) / self.cost_scale
        if self.family == "salbp":
            return (sum(self.durations) + self.cycle - 1) // self.cycle
        if self.family == "social":
            n = self.groups * self.group_size
            return max(0, self.weeks * n * (self.group_size - 1) // 2 - n * (n - 1) // 2)
        if self.family == "car":
            n = sum(self.counts)
            result = 0
            for o, (p, q) in enumerate(zip(self.limits, self.windows)):
                total = sum(count * self.options[c][o] for c, count in enumerate(self.counts))
                coverage = sorted(min(i, n - q) - max(0, i + 1 - q) + 1 for i in range(n))
                result += max(0, sum(coverage[:total]) - p * (n - q + 1))
            return result
        return 0

    def neighbor(self, current, rng):
        result = list(current)
        if len(result) > 1:
            i, j = rng.sample(range(len(result)), 2)
            result[i], result[j] = result[j], result[i]
        return result


class FacilityLocation(DiscreteInstance):
    family = "flp"
    distance: tuple[tuple[StrictInt, ...], ...]
    p: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def valid(self):
        n = len(self.distance)
        _matrix(self.distance, n, n)
        if self.p > n or n * max(max(r) for r in self.distance) > 2**50:
            raise ValueError("invalid facility count or objective envelope")
        return self

    def evaluate(self, opened):
        if not isinstance(opened, (tuple, list)) or not 1 <= len(opened) <= self.p:
            raise ValidationError("one through p facilities required")
        _indices(opened, len(opened), len(self.distance))
        if len(set(opened)) != len(opened):
            raise ValidationError("duplicate facility")
        return sum(min(row[j] for j in opened) for row in self.distance)

    def initial(self):
        return list(range(self.p))

    def neighbor(self, current, rng):
        remaining = sorted(set(range(len(self.distance))) - set(current))
        result = list(current)
        if remaining:
            result[rng.randrange(len(result))] = rng.choice(remaining)
        return result

    def build(self, budget=None):
        n = len(self.distance)
        _size_guard(n * n)
        m = Model("facility_location", candidate_ranking="neutral", cp_presolve=False)
        x = [m.bool_var(name=f"open_{j}") for j in range(n)]
        m.constraint(m.sum(x) >= 1)
        m.constraint(m.sum(x) <= self.p)
        terms = []
        for i, row in enumerate(self.distance):
            if budget:
                budget.check()
            terms.append(m.min_selected(row, x, default=max(row) + 1))
        m.minimize(m.sum(terms))
        for j, v in enumerate(x):
            m.path_block(f"site_{j}", [v])
        return BuiltTemplate(
            m,
            lambda v: [j for j in range(n) if v[f"open_{j}"]],
            lambda s: {f"open_{j}": int(j in s) for j in range(n)},
        )


class CapacitatedFacilityLocation(DiscreteInstance):
    family = "cflp"
    capacity: tuple[StrictInt, ...]
    demand: tuple[StrictInt, ...]
    opening: tuple[StrictInt, ...]
    costs: tuple[tuple[StrictInt, ...], ...]
    cost_scale: StrictInt = Field(default=1, ge=1, le=1_000_000)
    load_scale: StrictInt = Field(default=1, ge=1, le=1_000_000)

    @model_validator(mode="after")
    def valid(self):
        f, n = len(self.capacity), len(self.demand)
        _matrix(self.costs, f, n)
        if len(self.opening) != f or any(
            x < 0 or x > 10**12 for x in (*self.capacity, *self.demand, *self.opening)
        ):
            raise ValueError("invalid facility capacities, demands or opening costs")
        if (
            sum(self.capacity) > 2**50
            or sum(self.demand) > 2**50
            or sum(self.opening) + sum(max(r[i] for r in self.costs) for i in range(n)) > 2**50
        ):
            raise ValueError("facility numerical envelope exceeded")
        return self

    def evaluate(self, assignment):
        f, n = len(self.capacity), len(self.demand)
        _indices(assignment, n, f)
        loads = [0] * f
        for i, j in enumerate(assignment):
            loads[j] += self.demand[i]
        if any(a > b for a, b in zip(loads, self.capacity)):
            raise ValidationError("facility capacity exceeded")
        return (
            sum(self.opening[j] for j in set(assignment))
            + sum(self.costs[j][i] for i, j in enumerate(assignment))
        ) / self.cost_scale

    def initial(self):
        room = list(self.capacity)
        result = [-1] * len(self.demand)
        used = set()
        for i in sorted(range(len(result)), key=lambda i: -self.demand[i]):
            possible = [j for j in range(len(room)) if room[j] >= self.demand[i]]
            if not possible:
                # A failed greedy construction is not an infeasibility certificate.
                return None
            j = min(possible, key=lambda j: self.costs[j][i] + (0 if j in used else self.opening[j]))
            result[i] = j
            used.add(j)
            room[j] -= self.demand[i]
        return result

    def build(self, budget=None):
        f, n = len(self.capacity), len(self.demand)
        _size_guard(f * n)
        m = Model("capacitated_facility_location", candidate_ranking="neutral", cp_presolve=False)
        x = []
        for i in range(n):
            if budget:
                budget.check()
            row = [m.bool_var(name=f"assign_{i}_{j}") for j in range(f)]
            m.constraint(m.sum(row) == 1)
            m.path_block(f"client_{i}", row)
            x.append(row)
        for j in range(f):
            m.constraint(m.sum(self.demand[i] * x[i][j] for i in range(n)) <= self.capacity[j])
        m.minimize(
            (
                m.sum(self.costs[j][i] * x[i][j] for i in range(n) for j in range(f))
                + m.sum(self.opening[j] * m.max([x[i][j] for i in range(n)]) for j in range(f))
            )
            / self.cost_scale
        )
        return BuiltTemplate(
            m,
            lambda v: [next(j for j in range(f) if v[f"assign_{i}_{j}"]) for i in range(n)],
            lambda s: {f"assign_{i}_{j}": int(s[i] == j) for i in range(n) for j in range(f)},
        )


class QuadraticAssignment(DiscreteInstance):
    family = "qap"
    distance: tuple[tuple[StrictInt, ...], ...]
    flow: tuple[tuple[StrictInt, ...], ...]

    @model_validator(mode="after")
    def valid(self):
        n = len(self.distance)
        _matrix(self.distance, n, n)
        _matrix(self.flow, n, n)
        if sum(sum(r) for r in self.distance) * max(max(r) for r in self.flow) > 2**50:
            raise ValueError("quadratic objective envelope exceeded")
        return self

    def evaluate(self, permutation):
        n = len(self.distance)
        _indices(permutation, n, n)
        if len(set(permutation)) != n:
            raise ValidationError("facility assignment must be a permutation")
        return sum(
            self.distance[i][j] * self.flow[permutation[i]][permutation[j]]
            for i in range(n)
            for j in range(n)
        )

    def initial(self):
        return list(range(len(self.distance)))

    def build(self, budget=None):
        n = len(self.distance)
        entries = sum(v != 0 for r in self.distance for v in r)
        if entries * n * n > 8_000_000:
            raise ConfigurationError("QAP lookup expansion exceeds eight million cells")
        m = Model("quadratic_assignment", candidate_ranking="neutral", cp_presolve=False)
        x = [m.int_var(0, n - 1, name=f"facility_{i}") for i in range(n)]
        m.all_different(x)
        table = [v for r in self.flow for v in r]
        terms = []
        for i in range(n):
            if budget:
                budget.check()
            for j in range(n):
                if self.distance[i][j]:
                    terms.append(self.distance[i][j] * m.element(table, n * x[i] + x[j]))
            m.path_block(f"location_{i}", [x[i]])
        m.minimize(m.sum(terms))
        return BuiltTemplate(
            m,
            lambda v: [v[f"facility_{i}"] for i in range(n)],
            lambda s: {f"facility_{i}": s[i] for i in range(n)},
        )


class CarSequencing(DiscreteInstance):
    family = "car"
    counts: tuple[StrictInt, ...]
    options: tuple[tuple[StrictInt, ...], ...]
    limits: tuple[StrictInt, ...]
    windows: tuple[StrictInt, ...]

    @model_validator(mode="after")
    def valid(self):
        n = sum(self.counts)
        k = len(self.counts)
        o = len(self.limits)
        _matrix(self.options, k, o)
        if (
            n < 1
            or n > 3000
            or len(self.windows) != o
            or any(c < 0 for c in self.counts)
            or any(v not in (0, 1) for r in self.options for v in r)
            or any(not 1 <= q <= n or not 0 <= p <= q for p, q in zip(self.limits, self.windows))
        ):
            raise ValueError("invalid car counts/options/ratio windows")
        return self

    def evaluate(self, sequence):
        n = sum(self.counts)
        _indices(sequence, n, len(self.counts))
        observed = [0] * len(self.counts)
        for c in sequence:
            observed[c] += 1
        if tuple(observed) != self.counts:
            raise ValidationError("car class multiplicities changed")
        objective = 0
        for o, (p, q) in enumerate(zip(self.limits, self.windows)):
            prefix = [0]
            for c in sequence:
                prefix.append(prefix[-1] + self.options[c][o])
            objective += sum(max(0, prefix[i + q] - prefix[i] - p) for i in range(n - q + 1))
        return objective

    def initial(self):
        return [c for c, n in enumerate(self.counts) for _ in range(n)]

    def build(self, budget=None):
        n = sum(self.counts)
        k = len(self.counts)
        _size_guard(n * k * (1 + len(self.windows)))
        m = Model("car_sequencing", candidate_ranking="neutral", cp_presolve=False)
        x = [m.int_var(0, k - 1, name=f"car_{i}") for i in range(n)]
        m.global_cardinality(x, self.counts)
        terms = []
        for o, (p, q) in enumerate(zip(self.limits, self.windows)):
            needs = [m.element([r[o] for r in self.options], v) for v in x]
            terms.append(m.window_excess(needs, window=q, capacity=p))
        m.minimize(m.sum(terms))
        for i in range(0, n, 8):
            m.path_block(f"positions_{i}", x[i : i + 8])
        return BuiltTemplate(
            m, lambda v: [v[f"car_{i}"] for i in range(n)], lambda s: {f"car_{i}": s[i] for i in range(n)}
        )


class AssemblyLineBalancing(DiscreteInstance):
    family = "salbp"
    durations: tuple[StrictInt, ...]
    cycle: StrictInt = Field(ge=1, le=10**9)
    precedences: tuple[tuple[StrictInt, StrictInt], ...] = ()

    @model_validator(mode="after")
    def valid(self):
        n = len(self.durations)
        if (
            not 1 <= n <= 1000
            or any(not 1 <= v <= self.cycle for v in self.durations)
            or any(a == b or not 0 <= a < n or not 0 <= b < n for a, b in self.precedences)
            or len(set(self.precedences)) != len(self.precedences)
        ):
            raise ValueError("invalid assembly tasks or precedences")
        if len(self.order()) != n:
            raise ValueError("precedence graph must be acyclic")
        return self

    def order(self):
        n = len(self.durations)
        degree = [0] * n
        children = [[] for _ in range(n)]
        for a, b in self.precedences:
            degree[b] += 1
            children[a].append(b)
        queue = [i for i in range(n) if degree[i] == 0]
        result = []
        while queue:
            i = queue.pop()
            result.append(i)
            for j in children[i]:
                degree[j] -= 1
                if degree[j] == 0:
                    queue.append(j)
        return result

    def evaluate(self, assignment):
        n = len(self.durations)
        _indices(assignment, n, n)
        if any(assignment[a] > assignment[b] for a, b in self.precedences):
            raise ValidationError("assembly precedence violated")
        loads = {}
        for i, j in enumerate(assignment):
            loads[j] = loads.get(j, 0) + self.durations[i]
        if any(v > self.cycle for v in loads.values()):
            raise ValidationError("assembly cycle time exceeded")
        return len(loads)

    def initial(self):
        station = 0
        load = 0
        result = [0] * len(self.durations)
        for i in self.order():
            if load + self.durations[i] > self.cycle:
                station += 1
                load = 0
            result[i] = station
            load += self.durations[i]
        return result

    def build(self, budget=None):
        n = len(self.durations)
        _size_guard(n * n)
        m = Model("assembly_line_balancing", candidate_ranking="neutral", cp_presolve=False)
        x = []
        for i in range(n):
            if budget:
                budget.check()
            row = [m.bool_var(name=f"station_{i}_{j}") for j in range(n)]
            m.constraint(m.sum(row) == 1)
            m.path_block(f"task_{i}", row)
            x.append(row)
        used = []
        for j in range(n):
            m.constraint(m.sum(self.durations[i] * x[i][j] for i in range(n)) <= self.cycle)
            used.append(m.max([x[i][j] for i in range(n)]))
        for j in range(n - 1):
            m.constraint(used[j] >= used[j + 1])
        for a, b in self.precedences:
            m.constraint(m.sum(j * x[a][j] for j in range(n)) <= m.sum(j * x[b][j] for j in range(n)))
        m.minimize(m.sum(used))
        return BuiltTemplate(
            m,
            lambda v: [next(j for j in range(n) if v[f"station_{i}_{j}"]) for i in range(n)],
            lambda s: {f"station_{i}_{j}": int(s[i] == j) for i in range(n) for j in range(n)},
        )


class SteelSlab(DiscreteInstance):
    family = "steel"
    capacities: tuple[StrictInt, ...]
    weights: tuple[StrictInt, ...]
    colors: tuple[StrictInt, ...]
    color_count: StrictInt = Field(ge=1, le=10000)

    @model_validator(mode="after")
    def valid(self):
        if (
            not self.capacities
            or tuple(sorted(set(self.capacities))) != self.capacities
            or not 1 <= self.capacities[0] <= self.capacities[-1] <= 100000
            or not 1 <= len(self.weights) <= 1000
            or len(self.colors) != len(self.weights)
            or any(not 1 <= w <= self.capacities[-1] for w in self.weights)
            or any(not 1 <= c <= self.color_count for c in self.colors)
        ):
            raise ValueError("invalid slab capacities, weights or colors")
        return self

    def evaluate(self, assignment):
        n = len(self.weights)
        _indices(assignment, n, n)
        groups = {}
        for i, j in enumerate(assignment):
            groups.setdefault(j, []).append(i)
        waste = 0
        for ids in groups.values():
            load = sum(self.weights[i] for i in ids)
            if len({self.colors[i] for i in ids}) > 2 or load > self.capacities[-1]:
                raise ValidationError("slab color/capacity violation")
            waste += next(c for c in self.capacities if c >= load) - load
        return waste

    def initial(self):
        return list(range(len(self.weights)))

    def neighbor(self, current, rng):
        result = list(current)
        result[rng.randrange(len(result))] = rng.randrange(len(result))
        # Canonicalize labels, permitting both merges and splits.
        labels = {}
        return [labels.setdefault(v, len(labels)) for v in result]

    def build(self, budget=None):
        n = len(self.weights)
        maximum = self.capacities[-1]
        _size_guard(n * n + n * maximum)
        m = Model("steel_slab", candidate_ranking="neutral", cp_presolve=False)
        x = []
        for i in range(n):
            if budget:
                budget.check()
            row = [m.bool_var(name=f"slab_{i}_{j}") for j in range(n)]
            m.constraint(m.sum(row) == 1)
            m.path_block(f"order_{i}", row)
            x.append(row)
        waste = [0] + [next(c for c in self.capacities if c >= v) - v for v in range(1, maximum + 1)]
        terms = []
        for j in range(n):
            if budget:
                budget.check()
            load = m.int_var(0, maximum, name=f"load_{j}")
            m.constraint(load == m.sum(self.weights[i] * x[i][j] for i in range(n)))
            m.constraint(
                m.sum(
                    m.max([x[i][j] for i in range(n) if self.colors[i] == color])
                    for color in sorted(set(self.colors))
                )
                <= 2
            )
            terms.append(m.element(waste, load))
        m.minimize(m.sum(terms))

        def encode(s):
            v = {f"slab_{i}_{j}": int(s[i] == j) for i in range(n) for j in range(n)}
            v.update({f"load_{j}": sum(self.weights[i] for i in range(n) if s[i] == j) for j in range(n)})
            return v

        return BuiltTemplate(
            m, lambda v: [next(j for j in range(n) if v[f"slab_{i}_{j}"]) for i in range(n)], encode
        )


class SocialGolfer(DiscreteInstance):
    family = "social"
    groups: StrictInt = Field(ge=1, le=40)
    group_size: StrictInt = Field(ge=1, le=40)
    weeks: StrictInt = Field(ge=1, le=40)

    @model_validator(mode="after")
    def valid(self):
        if self.groups * self.group_size > 200:
            raise ValueError("at most 200 golfers supported")
        return self

    def evaluate(self, schedule):
        n = self.groups * self.group_size
        if not isinstance(schedule, (list, tuple)) or len(schedule) != self.weeks:
            raise ValidationError("one group assignment per week required")
        meetings = {}
        for row in schedule:
            _indices(row, n, self.groups)
            if any(row.count(g) != self.group_size for g in range(self.groups)):
                raise ValidationError("incorrect group sizes")
            for a in range(n):
                for b in range(a + 1, n):
                    if row[a] == row[b]:
                        meetings[a, b] = meetings.get((a, b), 0) + 1
        return sum(max(0, v - 1) for v in meetings.values())

    def initial(self):
        return [
            [i // self.group_size for i in range(self.groups * self.group_size)] for _ in range(self.weeks)
        ]

    def neighbor(self, current, rng):
        result = [list(row) for row in current]
        w = rng.randrange(self.weeks)
        if len(result[w]) > 1:
            a, b = rng.sample(range(len(result[w])), 2)
            result[w][a], result[w][b] = result[w][b], result[w][a]
        return result

    def build(self, budget=None):
        n = self.groups * self.group_size
        g = self.groups
        w = self.weeks
        _size_guard(w * n * n)
        m = Model("social_golfer", candidate_ranking="neutral", cp_presolve=False)
        x = []
        for week in range(w):
            if budget:
                budget.check()
            row = [m.int_var(0, g - 1, name=f"group_{week}_{i}") for i in range(n)]
            m.global_cardinality(row, [self.group_size] * g)
            m.path_block(f"week_{week}", row)
            x.append(row)
        for i in range(n):
            m.constraint(x[0][i] == i // self.group_size)
        terms = []
        for a in range(n):
            if budget:
                budget.check()
            for b in range(a + 1, n):
                terms.append(
                    m.max([0, m.sum(m.indicator(x[week][a] == x[week][b]) for week in range(w)) - 1])
                )
        m.minimize(m.sum(terms))

        def encode(schedule):
            # Players are interchangeable in this exact three-parameter family.
            # Relabel all weeks consistently to the canonical first week.
            order = sorted(range(n), key=lambda i: (schedule[0][i], i))
            return {f"group_{week}_{i}": schedule[week][order[i]] for week in range(w) for i in range(n)}

        return BuiltTemplate(
            m,
            lambda v: [[v[f"group_{week}_{i}"] for i in range(n)] for week in range(w)],
            encode,
        )


class Tokens:
    def __init__(self, text):
        self.values = text.split()
        self.pos = 0

    def take(self):
        if self.pos >= len(self.values):
            raise ValueError("truncated public input")
        v = self.values[self.pos]
        self.pos += 1
        return v

    def integer(self):
        v = self.take()
        if not re.fullmatch(r"[+-]?\d+", v):
            raise ValueError("integer token required")
        return int(v)

    def count(self, limit=2000):
        v = self.integer()
        if not 1 <= v <= limit:
            raise ValueError("invalid input dimension")
        return v

    def end(self):
        if self.pos != len(self.values):
            raise ValueError("unexpected trailing input")


def _scaled(values):
    if any(
        len(v) > 128 or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?", v)
        for v in values
    ):
        raise ValueError("finite decimal tokens required")
    try:
        fractions = [Fraction(v) for v in values]
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("finite decimal values required") from exc
    scale = math.lcm(*(v.denominator for v in fractions))
    if scale > 1_000_000 or any(abs(v) > 10**12 for v in fractions):
        raise ValueError("decimal precision/magnitude exceeds supported envelope")
    return tuple(int(v * scale) for v in fractions), scale


def parse_discrete(text, family):
    if not isinstance(text, str) or len(text) > 64 * 1024 * 1024:
        raise ValueError("public input exceeds 64 MiB")
    family = DISCRETE_TEMPLATES.get(family, family)
    t = Tokens(text)
    if family == "flp":
        n = t.count()
        edges = t.integer()
        p = t.count(n)
        if edges < 0 or n * n > MAX_CELLS:
            raise ValueError("invalid facility header")
        model = FacilityLocation(p=p, distance=tuple(tuple(t.integer() for _ in range(n)) for _ in range(n)))
    elif family == "cflp":
        f, n = t.count(), t.count()
        if f * n > MAX_CELLS:
            raise ValueError("facility matrix too large")
        pairs = [(t.take(), t.take()) for _ in range(f)]
        demands = [t.take() for _ in range(n)]
        costs = [t.take() for _ in range(f * n)]
        loads, load_scale = _scaled([p[0] for p in pairs] + demands)
        money, cost_scale = _scaled([p[1] for p in pairs] + costs)
        model = CapacitatedFacilityLocation(
            capacity=loads[:f],
            demand=loads[f:],
            opening=money[:f],
            costs=tuple(tuple(money[f + j * n + i] for i in range(n)) for j in range(f)),
            cost_scale=cost_scale,
            load_scale=load_scale,
        )
    elif family == "qap":
        n = t.count()
        if 2 * n * n > MAX_CELLS:
            raise ValueError("QAP input too large")
        matrices = [tuple(tuple(t.integer() for _ in range(n)) for _ in range(n)) for _ in range(2)]
        model = QuadraticAssignment(distance=matrices[0], flow=matrices[1])
    elif family == "car":
        n, o, k = t.count(3000), t.count(100), t.count(1000)
        limits = tuple(t.integer() for _ in range(o))
        windows = tuple(t.integer() for _ in range(o))
        rows = {}
        for _ in range(k):
            index = t.integer()
            count = t.integer()
            options = tuple(t.integer() for _ in range(o))
            if not 0 <= index < k or index in rows:
                raise ValueError("car class IDs must permute 0..k-1")
            rows[index] = (count, options)
        model = CarSequencing(
            counts=tuple(rows[i][0] for i in range(k)),
            options=tuple(rows[i][1] for i in range(k)),
            limits=limits,
            windows=windows,
        )
        if sum(model.counts) != n:
            raise ValueError("car counts do not match header")
    elif family == "steel":
        k = t.count(1000)
        capacities = tuple(t.integer() for _ in range(k))
        c = t.count(10000)
        n = t.count(1000)
        rows = [(t.integer(), t.integer()) for _ in range(n)]
        model = SteelSlab(
            capacities=capacities,
            weights=tuple(r[0] for r in rows),
            colors=tuple(r[1] for r in rows),
            color_count=c,
        )
    elif family == "social":
        model = SocialGolfer(groups=t.count(40), group_size=t.count(40), weeks=t.count(40))
    elif family == "salbp":
        sections = {}
        current = None
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("<") and line.endswith(">"):
                if line in sections:
                    raise ValueError("duplicate assembly section")
                sections[line] = []
                current = line
            elif current is None:
                raise ValueError("assembly data before section")
            else:
                sections[current].append(line)
        if set(sections) - {
            "<number of tasks>",
            "<cycle time>",
            "<order strength>",
            "<task times>",
            "<precedence relations>",
            "<end>",
        }:
            raise ValueError("unsupported assembly section")
        try:
            n = int(" ".join(sections["<number of tasks>"]))
            cycle = int(" ".join(sections["<cycle time>"]))
            if not 1 <= n <= 1000 or sections.get("<end>") != []:
                raise ValueError("invalid assembly header/end")
            rows = [tuple(map(int, line.split())) for line in sections["<task times>"]]
            if any(len(r) != 2 for r in rows) or sorted(r[0] for r in rows) != list(range(1, n + 1)):
                raise ValueError("task IDs must permute 1..n")
            times = dict(rows)
            precedences = tuple(
                tuple(int(v) - 1 for v in line.split(",")) for line in sections["<precedence relations>"]
            )
            model = AssemblyLineBalancing(
                durations=tuple(times[i] for i in range(1, n + 1)), cycle=cycle, precedences=precedences
            )
        except (KeyError, TypeError) as exc:
            raise ValueError("missing/malformed assembly section") from exc
        return model
    else:
        raise ValueError("unknown discrete catalogue family")
    t.end()
    return model


def read_discrete(path, family):
    path = Path(path)
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("public input exceeds 64 MiB")
    return parse_discrete(path.read_text(encoding="utf-8"), family)
