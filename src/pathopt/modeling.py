"""Algebraic modeling facade for explicit PATH generation and bank selection.

Bounded integer decisions, rational constant coefficients and fixed-duration
intervals. Expressions are data, not executable strings. Unsupported operations
fail at declaration/compilation instead of being silently omitted.
"""

from __future__ import annotations

import copy
import math
import time
from dataclasses import dataclass
from fractions import Fraction

from ortools.sat.python import cp_model

from .budget import Budget
from .errors import BudgetExpired, ConfigurationError, UnsupportedFeature, ValidationError
from .hypergraph import CandidateHypergraph, model_hypergraph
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
    SolveResult,
    Status,
)

LIMIT = 2**60


def scalar(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, Fraction)):
        raise ConfigurationError("expression coefficients must be finite numeric constants")
    if isinstance(value, float) and not math.isfinite(value):
        raise ConfigurationError("expression coefficients must be finite")
    result = Fraction(str(value)) if isinstance(value, float) else Fraction(value)
    if result.denominator > 1_000_000 or abs(result.numerator) > LIMIT:
        raise ConfigurationError("coefficient precision or magnitude exceeds supported limits")
    return result


def number(value):
    f = scalar(value)
    return {"op": "constant", "numerator": f.numerator, "denominator": f.denominator}


def evaluate_node(node, values):
    op = node["op"]
    if op == "constant":
        return Fraction(node["numerator"], node["denominator"])
    if op == "variable":
        return Fraction(values[node["index"]])
    if op == "add":
        return sum((evaluate_node(x, values) for x in node["args"]), Fraction(0))
    if op == "multiply":
        return Fraction(node["numerator"], node["denominator"]) * evaluate_node(node["arg"], values)
    if op == "max":
        return max(evaluate_node(x, values) for x in node["args"])
    if op == "abs":
        return abs(evaluate_node(node["arg"], values))
    if op == "indicator":
        a, b = evaluate_node(node["left"], values), evaluate_node(node["right"], values)
        comparisons = {"le": a <= b, "ge": a >= b, "eq": a == b, "ne": a != b, "lt": a < b, "gt": a > b}
        return Fraction(int(comparisons[node["operation"]]))
    if op == "window_excess":
        demands = [evaluate_node(n, values) for n in node["args"]]
        if any(v.denominator != 1 or v < 0 for v in demands):
            raise ValidationError("rolling window demands must be nonnegative integers")
        q, capacity = node["window"], node["capacity"]
        load = sum(demands[:q], Fraction(0))
        result = max(0, load - capacity)
        for i in range(q, len(demands)):
            load += demands[i] - demands[i - q]
            result += max(0, load - capacity)
        return Fraction(result)
    if op == "selected_min":
        chosen = [values[i] for i in node["indices"]]
        if any(type(v) is not int or v not in (0, 1) for v in chosen):
            raise ValidationError("selected minimum requires Boolean decisions")
        return Fraction(min((c for c, yes in zip(node["values"], chosen) if yes), default=node["default"]))
    if op == "element":
        index = evaluate_node(node["index"], values)
        if index.denominator != 1 or not 0 <= index < len(node["values"]):
            raise ValidationError("lookup index outside its table")
        return Fraction(node["values"][int(index)])
    raise UnsupportedFeature("unknown expression operator: " + str(op))


class Expression:
    __slots__ = ("_owner", "_node")
    __hash__ = None

    def __init__(self, owner, node):
        self._owner, self._node = owner, node

    def _coerce(self, value):
        return self._owner._expression(value)

    def __add__(self, other):
        other = self._coerce(other)
        left = self._node["args"] if self._node["op"] == "add" else [self._node]
        right = other._node["args"] if other._node["op"] == "add" else [other._node]
        return Expression(self._owner, {"op": "add", "args": [*left, *right]})

    __radd__ = __add__

    def __neg__(self):
        return self * -1

    def __sub__(self, other):
        return self + -self._coerce(other)

    def __rsub__(self, other):
        return self._coerce(other) - self

    def __mul__(self, coefficient):
        if isinstance(coefficient, Expression):
            raise UnsupportedFeature("decision-by-decision products require a nonlinear backend")
        f = scalar(coefficient)
        return Expression(
            self._owner,
            {"op": "multiply", "numerator": f.numerator, "denominator": f.denominator, "arg": self._node},
        )

    __rmul__ = __mul__

    def __truediv__(self, coefficient):
        f = scalar(coefficient)
        if f == 0:
            raise ConfigurationError("division by zero")
        return self * (1 / f)

    def __abs__(self):
        return Expression(self._owner, {"op": "abs", "arg": self._node})

    def _compare(self, other, operation):
        return Relation(self, self._coerce(other), operation)

    def __le__(self, other):
        return self._compare(other, "le")

    def __ge__(self, other):
        return self._compare(other, "ge")

    def __eq__(self, other):
        return self._compare(other, "eq")

    def __ne__(self, other):
        return self._compare(other, "ne")

    def __lt__(self, other):
        return self._compare(other, "lt")

    def __gt__(self, other):
        return self._compare(other, "gt")

    def __bool__(self):
        raise ConfigurationError("symbolic expressions have no Python truth value")


@dataclass(eq=False, frozen=True)
class Relation:
    left: Expression
    right: Expression
    operation: str

    def __bool__(self):
        raise ConfigurationError(
            "add symbolic constraints separately; do not use Python and/or or chained comparisons"
        )


@dataclass(eq=False, frozen=True)
class Interval:
    start: Expression
    duration: int

    @property
    def end(self):
        return self.start + self.duration


@dataclass(frozen=True)
class ModelResult:
    raw: object
    values: dict[str, int]
    objective: float | None
    _owner: object
    _point: tuple[int, ...]

    @property
    def hypergraph(self):
        return self.raw.hypergraph

    @property
    def status(self):
        return self.raw.status

    @property
    def errors(self):
        return self.raw.errors

    def value(self, expression):
        if not self._point:
            raise ConfigurationError("no feasible assignment is available")
        expression = self._owner._expression(expression)
        try:
            value = evaluate_node(expression._node, self._point)
        except IndexError as exc:
            raise ConfigurationError("expression was declared after this result was solved") from exc
        return value.numerator if value.denominator == 1 else float(value)


class Model:
    """Declare decisions, constraints, objectives and path decomposition explicitly."""

    def __init__(self, name="model", *, candidate_ranking="objective", cp_presolve=True):
        if candidate_ranking not in {"objective", "neutral"}:
            raise ConfigurationError("candidate_ranking must be objective or neutral")
        if type(cp_presolve) is not bool:
            raise ConfigurationError("cp_presolve must be boolean")
        self.cp_presolve = cp_presolve
        self.candidate_ranking = candidate_ranking
        self.name = name
        self._variables, self._rules, self._soft, self._blocks = [], [], {}, []
        self._objective = None
        self._sense = 1
        self._custom = {}

    def _expression(self, value):
        if isinstance(value, Expression):
            if value._owner is not self:
                raise ConfigurationError("cannot combine expressions from different models")
            return value
        return Expression(self, number(value))

    def int_var(self, lower, upper, *, name):
        if (
            type(lower) is not int
            or type(upper) is not int
            or lower > upper
            or max(abs(lower), abs(upper)) > LIMIT
        ):
            raise ConfigurationError("finite ordered integer bounds required")
        if not isinstance(name, str) or not name or any(v["name"] == name for v in self._variables):
            raise ConfigurationError("decision names must be nonempty and unique")
        index = len(self._variables)
        self._variables.append({"name": name, "lower": lower, "upper": upper})
        return Expression(self, {"op": "variable", "index": index})

    def bool_var(self, *, name):
        return self.int_var(0, 1, name=name)

    def interval(self, *, duration, horizon, name):
        if type(duration) is not int or type(horizon) is not int or not 0 <= duration <= horizon:
            raise ConfigurationError("intervals require fixed nonnegative integer duration and horizon")
        return Interval(self.int_var(0, horizon - duration, name=name + ".start"), duration)

    def sum(self, expressions):
        return Expression(self, {"op": "add", "args": [self._expression(x)._node for x in expressions]})

    def max(self, expressions):
        nodes = [self._expression(x)._node for x in expressions]
        if not nodes:
            raise ConfigurationError("maximum requires at least one expression")
        return Expression(self, {"op": "max", "args": nodes})

    def min(self, expressions):
        return -self.max([-self._expression(x) for x in expressions])

    def element(self, values, index):
        """Exact integer constant-table lookup with an integer index in range.

        Bounds are checked during compilation; out-of-range values never wrap.
        """
        values = tuple(values)
        if not values or len(values) > 1_000_000 or any(type(v) is not int or abs(v) > LIMIT for v in values):
            raise ConfigurationError("lookup requires 1..1,000,000 bounded integer constants")
        return Expression(
            self, {"op": "element", "values": list(values), "index": self._expression(index)._node}
        )

    def window_excess(self, demands, *, window, capacity):
        """Sum excess over a fixed capacity in every contiguous full window.

        Demands must compile to nonnegative integer expressions. Boundary windows
        are not padded or wrapped. Weights can be applied to the resulting penalty.
        """
        nodes = [self._expression(x)._node for x in demands]
        if (
            not nodes
            or len(nodes) > 1_000_000
            or type(window) is not int
            or not 1 <= window <= len(nodes)
            or type(capacity) is not int
            or not 0 <= capacity <= LIMIT
        ):
            raise ConfigurationError(
                "rolling windows need nonempty demands, a valid integer window and capacity"
            )
        return Expression(
            self, {"op": "window_excess", "args": nodes, "window": window, "capacity": capacity}
        )

    def min_selected(self, values, selected, *, default=None):
        """Minimum integer cost among active Boolean decisions, or default if none.

        The explicit default must be at least every cost. This compact operator
        retains all selector dependencies and has an exact CP-SAT encoding.
        """
        values, selected = tuple(values), tuple(selected)
        if (
            not values
            or len(values) != len(selected)
            or len(values) > 1_000_000
            or any(type(v) is not int or abs(v) > LIMIT for v in values)
        ):
            raise ConfigurationError("selected minimum needs matching bounded integer costs and selectors")
        default = max(values) if default is None else default
        if type(default) is not int or not max(values) <= default <= LIMIT:
            raise ConfigurationError("selected minimum default must be bounded and at least every cost")
        bound(default - min(values))
        indices = []
        for item in selected:
            node = self._expression(item)._node
            if node["op"] != "variable":
                raise ConfigurationError("selected minimum selectors must be Boolean variables")
            i = node["index"]
            v = self._variables[i]
            if not 0 <= v["lower"] <= v["upper"] <= 1:
                raise ConfigurationError("selected minimum selectors must have Boolean bounds")
            indices.append(i)
        return Expression(
            self, {"op": "selected_min", "values": list(values), "indices": indices, "default": default}
        )

    def indicator(self, relation):
        """An exact 0/1 expression for a symbolic comparison."""
        if not isinstance(relation, Relation) or relation.operation not in {
            "le",
            "ge",
            "eq",
            "ne",
            "lt",
            "gt",
        }:
            raise ConfigurationError("indicator requires a supported symbolic comparison")
        self._expression(relation.left)
        self._expression(relation.right)
        return Expression(
            self,
            {
                "op": "indicator",
                "operation": relation.operation,
                "left": relation.left._node,
                "right": relation.right._node,
            },
        )

    def constraint(self, relation, *, name=None):
        if not isinstance(relation, Relation):
            raise ConfigurationError("constraint requires a symbolic relation")
        self._expression(relation.left)
        self._expression(relation.right)
        self._rules.append(
            {
                "kind": "relation",
                "name": name or f"constraint_{len(self._rules)}",
                "operation": relation.operation,
                "left": relation.left._node,
                "right": relation.right._node,
            }
        )
        return relation

    add = constraint

    def soft_constraint(self, relation, *, name):
        """Return the nonnegative violation expression; price it explicitly in the objective."""
        if not isinstance(relation, Relation) or relation.operation not in {"le", "ge", "eq"}:
            raise UnsupportedFeature("soft constraints support <=, >= and ==")
        if not isinstance(name, str) or not name or name in self._soft:
            raise ConfigurationError("soft-constraint names must be nonempty and unique")
        left, right = self._expression(relation.left), self._expression(relation.right)
        if relation.operation == "eq":
            violation = abs(left - right)
        else:
            difference = left - right if relation.operation == "le" else right - left
            violation = self.max([0, difference])
        self._soft[name] = violation._node
        return violation

    def global_cardinality(self, variables, counts):
        """Exact multiplicities for labels 0..len(counts)-1 over integer variables."""
        args, counts = [self._expression(v)._node for v in variables], tuple(counts)
        if (
            not args
            or not counts
            or len(args) * len(counts) > 250_000
            or any(type(c) is not int or c < 0 for c in counts)
            or sum(counts) != len(args)
        ):
            raise ConfigurationError(
                "global cardinality needs matching nonnegative counts within model limits"
            )
        for node in args:
            if node["op"] != "variable":
                raise ConfigurationError("global cardinality requires integer variables")
            v = self._variables[node["index"]]
            if not 0 <= v["lower"] <= v["upper"] < len(counts):
                raise ConfigurationError("global cardinality variable bounds must fit the label range")
        self._rules.append({"kind": "global_cardinality", "args": args, "counts": list(counts)})

    def cumulative(self, intervals, demands, capacity):
        intervals, demands = tuple(intervals), tuple(demands)
        if len(intervals) != len(demands) or type(capacity) is not int or not 0 <= capacity <= LIMIT:
            raise ConfigurationError("cumulative needs matching intervals/demands and a nonnegative capacity")
        if any(type(d) is not int or not 0 <= d <= LIMIT for d in demands):
            raise ConfigurationError("resource demands must be nonnegative integer constants")
        tasks = []
        for interval, demand in zip(intervals, demands):
            if not isinstance(interval, Interval):
                raise ConfigurationError("cumulative requires fixed-duration intervals")
            self._expression(interval.start)
            tasks.append({"start": interval.start._node, "duration": interval.duration, "demand": demand})
        self._rules.append({"kind": "cumulative", "tasks": tasks, "capacity": capacity})

    def no_overlap(self, intervals):
        intervals = tuple(intervals)
        self.cumulative(intervals, [1] * len(intervals), 1)

    def all_different(self, expressions):
        self._rules.append(
            {"kind": "all_different", "args": [self._expression(x)._node for x in expressions]}
        )

    def path_block(self, name, variables):
        """A candidate assigns the whole block; the master cannot mix its internal decisions."""
        indices = []
        for variable in variables:
            variable = self._expression(variable)
            if variable._node["op"] != "variable":
                raise ConfigurationError("path blocks require decision variables")
            indices.append(variable._node["index"])
        used = {i for block in self._blocks for i in block["indices"]}
        if (
            not isinstance(name, str)
            or not name
            or not indices
            or len(indices) != len(set(indices))
            or used.intersection(indices)
            or any(b["name"] == name for b in self._blocks)
        ):
            raise ConfigurationError("path blocks must be named, disjoint and nonempty")
        self._blocks.append({"name": name, "indices": indices})

    def minimize(self, expression):
        self._objective, self._sense = self._expression(expression)._node, -1

    def maximize(self, expression):
        self._objective, self._sense = self._expression(expression)._node, 1

    def register_generator(self, name, function, *, cooperative=False, stateless=False):
        if not isinstance(name, str) or not name or not callable(function):
            raise ConfigurationError("custom generators require a name and callable")
        if name in self._custom:
            raise ConfigurationError("custom generator already registered")
        self._custom[name] = (function, cooperative, stateless)

    def _data(self):
        if not self._variables or self._objective is None:
            raise ConfigurationError("declare decisions and an objective before solving")
        blocks = copy.deepcopy(self._blocks)
        used = {i for block in blocks for i in block["indices"]}
        names = {b["name"] for b in blocks}
        for i, variable in enumerate(self._variables):
            if i not in used:
                name = "variable:" + variable["name"]
                if name in names:
                    raise ConfigurationError("path-block name collides with an automatic decision block")
                blocks.append({"name": name, "indices": [i]})
                names.add(name)
        return copy.deepcopy(
            {
                "ir_version": "1.0",
                **({"cp_presolve": False} if not self.cp_presolve else {}),
                **({"candidate_ranking": "neutral"} if self.candidate_ranking == "neutral" else {}),
                "variables": self._variables,
                "rules": self._rules,
                "soft": self._soft,
                "blocks": blocks,
                "objective": self._objective,
                "sense": self._sense,
            }
        )

    def problem(self, registry, *, budget=None):
        data = self._data()
        compile_model(data, budget=budget)
        registrations = [
            ("adapter", "algebraic"),
            ("constraint", "algebraic_rules"),
            ("metric", "algebraic_utility"),
            ("selector", "algebraic_master"),
            ("generator", "algebraic_cpsat_lns"),
            ("generator", "algebraic_structured_cycles"),
            *[("generator", name) for name in self._custom],
        ]
        if any(name in registry.names(kind) for kind, name in registrations):
            raise ConfigurationError("model plugin names collide with the supplied registry")
        adapter = ModelAdapter(data)
        registry.register("adapter", "algebraic", adapter)
        registry.register("constraint", "algebraic_rules", ModelRules(adapter))
        registry.register("metric", "algebraic_utility", ModelMetric(adapter))
        registry.register("selector", "algebraic_master", ModelSelector)
        registry.register("generator", "algebraic_cpsat_lns", ModelCPGenerator)
        from .model_structured import StructuredCycleGenerator

        registry.register("generator", "algebraic_structured_cycles", StructuredCycleGenerator)
        from .extensions import register_generator_function

        for name, (function, cooperative, stateless) in self._custom.items():
            register_generator_function(
                registry, name, function, cooperative=cooperative, stateless=stateless
            )
        problem = ProblemSpec(
            id=self.name,
            family="algebraic_integer",
            adapter="algebraic",
            partitions=tuple(b["name"] for b in data["blocks"]),
            data=data,
            objective=ObjectiveSpec(
                kpis=(KPISpec(id="utility", scope="global", plugin="algebraic_utility"),)
            ),
            constraints=(ConstraintSpec(id="model_rules", plugin="algebraic_rules"),),
        )
        return problem, adapter

    def solve(
        self,
        *,
        seconds=60,
        workers=1,
        seed=0,
        alpha=None,
        generators=None,
        selection="hypergraph",
        parallel=False,
        capture_hypergraph=False,
        continuous=False,
        master_workers=None,
        registry=None,
        checkpoint_interval_s=None,
        selection_fraction=0.2,
        checkpoint_path=None,
        resume_from=None,
        replan=False,
        cancel=None,
        on_progress=None,
        on_incumbent=None,
        stop_when=None,
    ):
        from .engine import Optimizer
        from .registry import default_registry

        started = time.monotonic()
        if stop_when is not None and not callable(stop_when):
            raise ConfigurationError("stop_when must be callable or None")
        SolveConfig(time_limit_s=seconds, workers=workers, seed=seed)
        budget = Budget.seconds(seconds, workers, cancel)
        registry = registry or default_registry()
        try:
            problem, adapter = self.problem(registry, budget=budget)
        except BudgetExpired:
            raw = SolveResult(
                status=Status.CANCELLED if budget.cancelled.is_set() else Status.NO_FEASIBLE_SOLUTION,
                elapsed_s=time.monotonic() - started,
                stop_reason="cancelled" if budget.cancelled.is_set() else "model_build_deadline",
            )
            return ModelResult(raw, {}, None, self, ())
        preflight_seconds = time.monotonic() - started
        generators = generators if generators is not None else ("cpsat_lns",)
        if isinstance(generators, (str, PluginSpec, dict)):
            generators = (generators,)
        specs = []
        for item in generators:
            spec = PluginSpec(name=item) if isinstance(item, str) else PluginSpec.model_validate(item)
            if spec.name in {"cpsat", "cpsat_lns"}:
                spec = spec.model_copy(update={"name": "algebraic_cpsat_lns"})
            if spec.name in {"structured", "structured_cycles"}:
                spec = spec.model_copy(update={"name": "algebraic_structured_cycles"})
            specs.append(spec)
        if not specs:
            raise ConfigurationError("choose at least one generator")
        needs_spawn = parallel
        if parallel:
            specs = [
                PluginSpec(
                    name="parallel",
                    parameters={"strategies": [s.model_dump() for s in specs], "timeout_policy": "continue"},
                )
            ]
        else:
            guarded = []
            for spec in specs:
                factory = registry.get("generator", spec.name)
                cooperative = (
                    self._custom[spec.name][1]
                    if spec.name in self._custom
                    else getattr(factory, "cooperative", False)
                )
                isolated = spec.execution == "process" or (spec.execution == "auto" and not cooperative)
                if isolated:
                    needs_spawn = True
                    guarded.append(
                        PluginSpec(
                            name="parallel",
                            parameters={
                                "strategies": [spec.model_dump()],
                                "max_parallel": 1,
                                "timeout_policy": "continue",
                            },
                        )
                    )
                else:
                    guarded.append(spec)
            specs = guarded
        selected = (
            PluginSpec(name=selection) if isinstance(selection, str) else PluginSpec.model_validate(selection)
        )
        if selected.name in {"cpsat", "hypergraph"}:
            selected = selected.model_copy(update={"name": "algebraic_master"})
        config = SolveConfig(
            time_limit_s=max(1e-9, budget.remaining),
            workers=workers,
            seed=seed,
            alpha=alpha if alpha is not None else 8 * len(problem.partitions),
            checkpoint_interval_s=(
                checkpoint_interval_s
                if checkpoint_interval_s is not None
                else min(12, max(3 * len(specs) if needs_spawn else 0.25, seconds / 4))
            ),
            selection_fraction=selection_fraction,
            checkpoint_path=checkpoint_path,
            capture_hypergraph=capture_hypergraph,
            scheduler="asynchronous" if continuous else "checkpointed",
            master_workers=master_workers,
            generators=tuple(specs),
            selector=selected,
        )

        def observe(elapsed, paths, report):
            if on_incumbent:
                point = adapter.reconstruct(problem, paths)
                on_incumbent(
                    elapsed + preflight_seconds,
                    {v["name"]: point[i] for i, v in enumerate(problem.data["variables"])},
                    float(evaluate_node(problem.data["objective"], point)),
                )

        def reached(elapsed, paths, report):
            point = adapter.reconstruct(problem, paths)
            return stop_when(
                elapsed + preflight_seconds,
                {v["name"]: point[i] for i, v in enumerate(problem.data["variables"])},
                float(evaluate_node(problem.data["objective"], point)),
            )

        def progress(event):
            if on_progress:
                on_progress(event.model_copy(update={"elapsed_s": event.elapsed_s + preflight_seconds}))

        raw = Optimizer(registry).solve(
            problem,
            config,
            full_budget=True,
            stop_when=reached if stop_when is not None else None,
            on_incumbent=observe,
            on_progress=progress,
            cancel=cancel,
            resume_from=resume_from,
            replan=replan,
        )
        raw = raw.model_copy(update={"elapsed_s": time.monotonic() - started})
        point = tuple(adapter.reconstruct(problem, raw.selected)) if raw.selected else ()
        values = {v["name"]: point[i] for i, v in enumerate(problem.data["variables"])} if point else {}
        objective = float(evaluate_node(problem.data["objective"], point)) if point else None
        return ModelResult(raw, values, objective, self, point)


def check_schedule(data, point):
    if len(point) != len(data["variables"]):
        return False
    if any(type(x) is not int or not v["lower"] <= x <= v["upper"] for x, v in zip(point, data["variables"])):
        return False
    for rule in data["rules"]:
        kind = rule["kind"]
        if kind == "relation":
            a, b = evaluate_node(rule["left"], point), evaluate_node(rule["right"], point)
            operation = rule["operation"]
            valid = {"le": a <= b, "ge": a >= b, "eq": a == b, "ne": a != b, "lt": a < b, "gt": a > b}[
                operation
            ]
            if not valid:
                return False
        elif kind == "global_cardinality":
            counts = [0] * len(rule["counts"])
            for node in rule["args"]:
                value = evaluate_node(node, point)
                if value.denominator != 1 or not 0 <= value < len(counts):
                    return False
                counts[int(value)] += 1
            if counts != rule["counts"]:
                return False
        elif kind == "all_different":
            values = [evaluate_node(n, point) for n in rule["args"]]
            if len(set(values)) != len(values):
                return False
        elif kind == "cumulative":
            changes = {}
            for task in rule["tasks"]:
                t = evaluate_node(task["start"], point)
                if t.denominator != 1:
                    return False
                if task["duration"]:
                    t = int(t)
                    end = t + task["duration"]
                    changes[t] = changes.get(t, 0) + task["demand"]
                    changes[end] = changes.get(end, 0) - task["demand"]
            used = 0
            for t in sorted(changes):
                used += changes[t]
                if not 0 <= used <= rule["capacity"]:
                    return False
        else:
            raise UnsupportedFeature("unknown model constraint " + kind)
    return True


@dataclass
class Compiled:
    expression: object
    scale: int
    lower: int
    upper: int


def bound(value):
    if abs(value) > LIMIT:
        raise ConfigurationError("expression bounds exceed safe native integer arithmetic")
    return value


class Compiler:
    def __init__(self, data, budget=None):
        self.budget = budget
        if budget:
            budget.check()
        self.model = cp_model.CpModel()
        self.variables = [
            self.model.new_int_var(v["lower"], v["upper"], v["name"]) for v in data["variables"]
        ]
        self.data = data
        self.cache = {}

    def expression(self, node):
        if self.budget:
            self.budget.check()
        from .models import canonical

        # Leaf keys avoid repeatedly serializing the most frequent tiny nodes.
        op = node["op"]
        key = (
            (op, node["index"])
            if op == "variable"
            else ((op, node["numerator"], node["denominator"]) if op == "constant" else canonical(node))
        )
        if key in self.cache:
            return self.cache[key]
        op = node["op"]
        if op == "variable":
            i = node["index"]
            v = self.data["variables"][i]
            result = Compiled(self.variables[i], 1, v["lower"], v["upper"])
        elif op == "constant":
            result = Compiled(node["numerator"], node["denominator"], node["numerator"], node["numerator"])
        elif op == "multiply":
            arg = self.expression(node["arg"])
            n, d = node["numerator"], node["denominator"]
            values = (arg.lower * n, arg.upper * n)
            result = Compiled(arg.expression * n, arg.scale * d, min(values), max(values))
        elif op in {"add", "max"}:
            args = [self.expression(n) for n in node["args"]]
            scale = math.lcm(*(a.scale for a in args)) if args else 1
            expressions = [a.expression * (scale // a.scale) for a in args]
            lows = [bound(a.lower * (scale // a.scale)) for a in args]
            highs = [bound(a.upper * (scale // a.scale)) for a in args]
            if op == "add":
                result = Compiled(sum(expressions), scale, sum(lows), sum(highs))
            else:
                lower, upper = max(lows), max(highs)
                variable = self.model.new_int_var(bound(lower), bound(upper), "maximum")
                self.model.add_max_equality(variable, expressions)
                result = Compiled(variable, scale, lower, upper)
        elif op == "indicator":
            a, b = self.expression(node["left"]), self.expression(node["right"])
            scale = math.lcm(a.scale, b.scale)
            if scale > 1_000_000:
                raise ConfigurationError("indicator comparison precision exceeds 1e-6")
            left, right = a.expression * (scale // a.scale), b.expression * (scale // b.scale)
            for arg in (a, b):
                bound(arg.lower * (scale // arg.scale))
                bound(arg.upper * (scale // arg.scale))
            op_name = node["operation"]
            conditions = {
                "eq": (left == right, left != right),
                "ne": (left != right, left == right),
                "le": (left <= right, left > right),
                "lt": (left < right, left >= right),
                "ge": (left >= right, left < right),
                "gt": (left > right, left <= right),
            }
            if op_name not in conditions:
                raise UnsupportedFeature("unsupported indicator comparison")
            yes, no = conditions[op_name]
            variable = self.model.new_bool_var("indicator")
            self.model.add(yes).only_enforce_if(variable)
            self.model.add(no).only_enforce_if(variable.Not())
            result = Compiled(variable, 1, 0, 1)
        elif op == "window_excess":
            nodes, q, capacity = node["args"], node["window"], node["capacity"]
            if (
                not nodes
                or len(nodes) > 1_000_000
                or type(q) is not int
                or not 1 <= q <= len(nodes)
                or type(capacity) is not int
                or not 0 <= capacity <= LIMIT
            ):
                raise ConfigurationError("invalid rolling-window expression")
            args = [self.expression(n) for n in nodes]
            if any(a.scale != 1 or a.lower < 0 for a in args):
                raise ConfigurationError("rolling window demands must have nonnegative integer bounds")
            prefix, lower, upper = [0], 0, 0
            for arg in args:
                lower, upper = bound(lower + arg.lower), bound(upper + arg.upper)
                nxt = self.model.new_int_var(lower, upper, "window_prefix")
                self.model.add(nxt == prefix[-1] + arg.expression)
                prefix.append(nxt)
            lows = [a.lower for a in args]
            highs = [a.upper for a in args]
            lo_load, hi_load = sum(lows[:q]), sum(highs[:q])
            terms, total_lo, total_hi = [], 0, 0
            for i in range(len(args) - q + 1):
                if self.budget:
                    self.budget.check()
                if i:
                    lo_load += lows[i + q - 1] - lows[i - 1]
                    hi_load += highs[i + q - 1] - highs[i - 1]
                lo, hi = max(0, lo_load - capacity), max(0, hi_load - capacity)
                excess = self.model.new_int_var(lo, hi, "window_excess")
                self.model.add_max_equality(excess, [0, prefix[i + q] - prefix[i] - capacity])
                terms.append(excess)
                total_lo, total_hi = bound(total_lo + lo), bound(total_hi + hi)
            result = Compiled(sum(terms), 1, total_lo, total_hi)
        elif op == "selected_min":
            values, indices, default = node["values"], node["indices"], node["default"]
            if (
                not values
                or len(values) != len(indices)
                or len(values) > 1_000_000
                or any(type(v) is not int or abs(v) > LIMIT for v in values)
                or type(default) is not int
                or not max(values) <= default <= LIMIT
                or any(type(i) is not int or not 0 <= i < len(self.variables) for i in indices)
                or any(
                    not 0 <= self.data["variables"][i]["lower"] <= self.data["variables"][i]["upper"] <= 1
                    for i in indices
                )
            ):
                raise ConfigurationError("invalid selected-minimum expression")
            lower = min(values)
            bound(default - lower)
            variable = self.model.new_int_var(lower, default, "selected_minimum")
            self.model.add_min_equality(
                variable, [default + (v - default) * self.variables[i] for v, i in zip(values, indices)]
            )
            result = Compiled(variable, 1, lower, default)
        elif op == "element":
            values = node["values"]
            if (
                not values
                or len(values) > 1_000_000
                or any(type(v) is not int or abs(v) > LIMIT for v in values)
            ):
                raise ConfigurationError("invalid integer lookup table")
            index = self.expression(node["index"])
            if index.scale != 1 or index.lower < 0 or index.upper >= len(values):
                raise ConfigurationError("lookup index must have integer bounds within its table")
            # CP-SAT's element index accepts an affine single-variable expression.
            # Materialize composite indices (for example n*x+y) explicitly.
            position = self.model.new_int_var(index.lower, index.upper, "lookup_index")
            self.model.add(position == index.expression)
            lower, upper = min(values), max(values)
            variable = self.model.new_int_var(lower, upper, "lookup_value")
            self.model.add_element(position, values, variable)
            result = Compiled(variable, 1, lower, upper)
        elif op == "abs":
            arg = self.expression(node["arg"])
            upper = max(abs(arg.lower), abs(arg.upper))
            variable = self.model.new_int_var(0, bound(upper), "absolute")
            self.model.add_abs_equality(variable, arg.expression)
            result = Compiled(variable, arg.scale, 0, upper)
        else:
            raise UnsupportedFeature("unsupported expression " + op)
        if result.scale > 1_000_000:
            raise ConfigurationError("combined expression precision exceeds 1e-6")
        bound(result.lower)
        bound(result.upper)
        self.cache[key] = result
        return result

    def rules(self):
        m = self.model
        for rule in self.data["rules"]:
            if self.budget:
                self.budget.check()
            kind = rule["kind"]
            if kind == "relation":
                a, b = self.expression(rule["left"]), self.expression(rule["right"])
                scale = math.lcm(a.scale, b.scale)
                if scale > 1_000_000:
                    raise ConfigurationError("comparison precision exceeds 1e-6")
                left, right = a.expression * (scale // a.scale), b.expression * (scale // b.scale)
                operation = rule["operation"]
                if operation == "le":
                    m.add(left <= right)
                elif operation == "ge":
                    m.add(left >= right)
                elif operation == "eq":
                    m.add(left == right)
                elif operation == "ne":
                    m.add(left != right)
                elif operation == "lt":
                    m.add(left < right)
                elif operation == "gt":
                    m.add(left > right)
                else:
                    raise UnsupportedFeature("unknown comparison")
            elif kind == "global_cardinality":
                nodes, counts = rule["args"], rule["counts"]
                if (
                    not nodes
                    or not counts
                    or len(nodes) * len(counts) > 250_000
                    or any(type(c) is not int or c < 0 for c in counts)
                    or sum(counts) != len(nodes)
                    or any(
                        not isinstance(node, dict)
                        or node.get("op") != "variable"
                        or type(node.get("index")) is not int
                        or not 0 <= node["index"] < len(self.variables)
                        for node in nodes
                    )
                ):
                    raise ConfigurationError("invalid global cardinality")
                args = [self.expression(node) for node in nodes]
                if any(a.scale != 1 or a.lower < 0 or a.upper >= len(counts) for a in args):
                    raise ConfigurationError("global cardinality variable outside label range")
                columns = [[] for _ in counts]
                for arg in args:
                    if self.budget:
                        self.budget.check()
                    row = [m.new_bool_var("label") for _ in counts]
                    m.add_exactly_one(row)
                    for label, flag in enumerate(row):
                        m.add(arg.expression == label).only_enforce_if(flag)
                        columns[label].append(flag)
                for column, count in zip(columns, counts):
                    m.add(sum(column) == count)
            elif kind == "all_different":
                args = [self.expression(node) for node in rule["args"]]
                scale = math.lcm(*(a.scale for a in args)) if args else 1
                values = []
                for arg in args:
                    k = scale // arg.scale
                    variable = m.new_int_var(bound(arg.lower * k), bound(arg.upper * k), "distinct")
                    m.add(variable == arg.expression * k)
                    values.append(variable)
                m.add_all_different(values)
            elif kind == "cumulative":
                intervals, demands = [], []
                for task in rule["tasks"]:
                    start = self.expression(task["start"])
                    if start.scale != 1:
                        raise UnsupportedFeature("interval starts must use integer time units")
                    intervals.append(
                        m.new_fixed_size_interval_var(start.expression, task["duration"], "interval")
                    )
                    demands.append(task["demand"])
                if intervals:
                    m.add_cumulative(intervals, demands, rule["capacity"])
            else:
                raise UnsupportedFeature("unsupported rule " + kind)


def compile_model(data, bank=None, warm=None, budget=None):
    if data.get("ir_version") != "1.0":
        raise UnsupportedFeature("unsupported algebraic intermediate-representation version")
    if data.get("candidate_ranking", "objective") not in {"objective", "neutral"}:
        raise ConfigurationError("unknown algebraic candidate ranking")
    if type(data.get("cp_presolve", True)) is not bool:
        raise ConfigurationError("invalid CP presolve policy")
    compiler = Compiler(data, budget)
    compiler.rules()
    m = compiler.model
    objective = compiler.expression(data["objective"])
    compiler.objective = objective
    if max(abs(objective.lower), abs(objective.upper)) > 2**50:
        raise ConfigurationError("objective magnitude/precision exceeds exact report comparison limits")
    if data["sense"] == 1:
        m.maximize(objective.expression)
    else:
        m.minimize(objective.expression)
    if bank is not None:
        for block in data["blocks"]:
            rows = [p.payload["values"] for p in bank if p.partition == block["name"]]
            if not rows:
                raise ConfigurationError("bank does not cover every decision block")
            m.add_allowed_assignments([compiler.variables[i] for i in block["indices"]], rows)
    if warm is not None:
        for variable, value in zip(compiler.variables, warm):
            m.add_hint(variable, value)
    error = m.validate()
    if error:
        raise ConfigurationError("unsupported or invalid CP model: " + error)
    return compiler


class ModelAdapter:
    version = "1"

    def __init__(self, data):
        self.data = copy.deepcopy(data)
        self.blocks = {b["name"]: b["indices"] for b in self.data["blocks"]}

    def validate_problem(self, problem):
        if problem.data != self.data or problem.partitions != tuple(self.blocks):
            raise ConfigurationError("algebraic adapter and problem differ")

    def split(self, values):
        if len(values) != len(self.data["variables"]) or any(type(v) is not int for v in values):
            raise ConfigurationError("complete integer assignments are required")
        return tuple(
            PathCandidate(partition=name, payload={"values": [int(values[i]) for i in indices]})
            for name, indices in self.blocks.items()
        )

    def reconstruct(self, problem, selected):
        data = problem.data
        blocks = {block["name"]: block["indices"] for block in data["blocks"]}
        point = [None] * len(data["variables"])
        for path in selected:
            for i, value in zip(blocks[path.partition], path.payload["values"]):
                point[i] = value
        return point

    def validate_candidate(self, problem, path):
        try:
            indices = self.blocks[path.partition]
            values = path.payload["values"]
            if (
                set(path.payload) != {"values"}
                or len(values) != len(indices)
                or path.tasks
                or path.metrics
                or path.usage
                or any(
                    type(v) is not int
                    or not self.data["variables"][i]["lower"] <= v <= self.data["variables"][i]["upper"]
                    for i, v in zip(indices, values)
                )
            ):
                return ["invalid algebraic path"]
            return []
        except KeyError, TypeError:
            return ["invalid algebraic path"]

    def validate_search_state(self, problem):
        if self.data != problem.data:
            raise ValidationError("generator mutated the original algebraic model")

    def validate_solution(self, problem, selected, budget):
        budget.check()
        self.validate_search_state(problem)
        return (
            []
            if check_schedule(self.data, self.reconstruct(problem, selected))
            else ["model constraints violated"]
        )

    def candidate_score(self, problem, path):
        if self.data.get("candidate_ranking") == "neutral":
            # Ranking is a retention heuristic, not the objective. In coupled
            # models, a partial block's counterfactual score can be misleading
            # and require evaluating the entire objective once per bank node.
            # The selector and full-solution evaluator still use the exact KPI.
            return 0
        values = [v["lower"] for v in self.data["variables"]]
        for i, value in zip(self.blocks[path.partition], path.payload["values"]):
            values[i] = value
        return self.data["sense"] * float(evaluate_node(self.data["objective"], values))

    def random_candidate(self, problem, partition, rng):
        return PathCandidate(
            partition=partition,
            payload={
                "values": [
                    rng.randint(self.data["variables"][i]["lower"], self.data["variables"][i]["upper"])
                    for i in self.blocks[partition]
                ]
            },
        )

    def mutate(self, problem, path, rng):
        values = list(path.payload["values"])
        indices = self.blocks[path.partition]
        k = rng.randrange(len(indices))
        v = self.data["variables"][indices[k]]
        values[k] = rng.randint(v["lower"], v["upper"])
        return PathCandidate(partition=path.partition, payload={"values": values})

    def crossover(self, problem, a, b, rng):
        return PathCandidate(
            partition=a.partition,
            payload={
                "values": [
                    x if rng.random() < 0.5 else y for x, y in zip(a.payload["values"], b.payload["values"])
                ]
            },
        )

    def repair(self, problem, path, rng):
        return path if not self.validate_candidate(problem, path) else None


class ModelRules:
    def __init__(self, adapter):
        self.adapter = adapter

    def validate_spec(self, spec):
        if spec.kind != "hard" or spec.scope != "global" or spec.parameters:
            raise UnsupportedFeature("model rules require hard global scope")

    def violation(self, problem, selected, spec):
        if self.adapter.data != problem.data:
            raise ValidationError("generator mutated the original algebraic model")
        try:
            return 0 if check_schedule(self.adapter.data, self.adapter.reconstruct(problem, selected)) else 1
        except KeyError, TypeError, ValueError:
            return 1


class ModelMetric:
    def __init__(self, adapter):
        self.adapter = adapter

    def evaluate(self, problem, selected, parameters):
        point = self.adapter.reconstruct(problem, selected)
        return problem.data["sense"] * float(evaluate_node(problem.data["objective"], point))


class ModelSelector:
    cooperative = True

    def __init__(self):
        self.hypergraph = CandidateHypergraph()

    @property
    def diagnostics(self):
        return {"hypergraph": self.hypergraph.stats()}

    def validate_capabilities(self, problem, registry):
        expected = ObjectiveSpec(kpis=(KPISpec(id="utility", scope="global", plugin="algebraic_utility"),))
        if (
            problem.family != "algebraic_integer"
            or problem.objective != expected
            or len(problem.constraints) != 1
            or problem.constraints[0].plugin != "algebraic_rules"
        ):
            raise UnsupportedFeature("algebraic master cannot omit custom objectives or rules")

    def solve(self, ctx, bank, budget, warm_start=()):
        adapter = ctx.adapter
        data = adapter.data
        warm = adapter.reconstruct(ctx.problem, warm_start) if warm_start else None
        budget.check()
        model_hypergraph(self.hypergraph, ctx.problem, bank, budget=budget)
        if self.hypergraph.additive and not self.hypergraph.relations:
            result = self.hypergraph.solve_mwis(
                budget, seed=ctx.rng.randrange(2**30), warm_start=[p.id for p in warm_start]
            )
            selected = tuple(self.hypergraph.nodes[key].model_copy(deep=True) for key in result["selected"])
            if selected:
                point = adapter.reconstruct(ctx.problem, selected)
                if not check_schedule(data, point):
                    raise ValidationError("hypergraph result violates the original model")
            return SelectionResult(
                selected=selected,
                status=result["status"],
                phase_optimal=(result["proof_scope"] == "bank",),
                proof_scope=result["proof_scope"],
            )
        compiler = compile_model(data, warm=warm, budget=budget)
        choices = {p.id: compiler.model.new_bool_var("path_" + str(i)) for i, p in enumerate(bank)}
        self.hypergraph.encode_edges(compiler.model, choices, budget)
        for p in bank:
            for index, value in zip(adapter.blocks[p.partition], p.payload["values"]):
                compiler.model.add(compiler.variables[index] == value).only_enforce_if(choices[p.id])
            compiler.model.add_hint(choices[p.id], int(p.id in {q.id for q in warm_start}))
        budget.check()
        solver = cp_model.CpSolver()
        solver.parameters.cp_model_presolve = data.get("cp_presolve", True)
        solver.parameters.max_time_in_seconds = budget.remaining
        solver.parameters.num_search_workers = budget.workers
        solver.parameters.random_seed = ctx.rng.randrange(2**30)
        status = solver.solve(compiler.model)
        self.hypergraph.solved_revision = self.hypergraph.revision
        selected = ()
        if status in (cp_model.FEASIBLE, cp_model.OPTIMAL):
            values = [solver.value(v) for v in compiler.variables]
            objective = compiler.objective
            if Fraction(solver.value(objective.expression), objective.scale) != evaluate_node(
                data["objective"], values
            ):
                raise ValidationError("encoded objective disagrees with independent evaluation")
            selected = tuple(p for p in bank if solver.value(choices[p.id]))
        return SelectionResult(
            selected=selected,
            status=solver.status_name(status),
            phase_optimal=(status == cp_model.OPTIMAL,),
            proof_scope="bank" if status == cp_model.OPTIMAL else "none",
        )


class ModelCPGenerator:
    cooperative = True

    def __init__(self, relax_fraction=0.4, restart_every=4):
        if not 0 < relax_fraction <= 1 or type(restart_every) is not int or restart_every < 1:
            raise ConfigurationError("invalid CP-LNS generator settings")
        self.relax_fraction, self.restart_every = relax_fraction, restart_every
        self.round = 0

    def checkpoint_state(self):
        return {"round": self.round}

    def restore_state(self, state):
        self.round = state["round"]

    def generate(self, ctx, budget):
        self.round += 1
        adapter = ctx.adapter
        data = adapter.data
        warm = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else None
        if ctx.incumbent:
            yield SolutionProposal(paths=tuple(ctx.incumbent))
        work = budget.child(budget.remaining * 0.75)
        try:
            work.check()
            compiler = compile_model(data, warm=warm, budget=work)
            work.check()
            if warm is not None and (self.round - 1) % self.restart_every != 0:
                blocks = data["blocks"]
                count = max(1, math.ceil(len(blocks) * self.relax_fraction))
                free = set(ctx.rng.sample(range(len(blocks)), count))
                for k, block in enumerate(blocks):
                    if k not in free:
                        for i in block["indices"]:
                            compiler.model.add(compiler.variables[i] == warm[i])
            solver = cp_model.CpSolver()
            solver.parameters.cp_model_presolve = data.get("cp_presolve", True)
            solver.parameters.max_time_in_seconds = work.remaining
            solver.parameters.num_search_workers = work.workers
            solver.parameters.random_seed = ctx.rng.randrange(2**30)
            status = solver.solve(compiler.model)
            if status in (cp_model.FEASIBLE, cp_model.OPTIMAL):
                values = [solver.value(v) for v in compiler.variables]
                objective = compiler.objective
                if Fraction(solver.value(objective.expression), objective.scale) != evaluate_node(
                    data["objective"], values
                ):
                    raise ValidationError("generator objective disagrees with independent evaluation")
                if not check_schedule(data, values):
                    raise RuntimeError("generator returned an invalid original-model solution")
                yield SolutionProposal(paths=adapter.split(values))
        except BudgetExpired:
            return
