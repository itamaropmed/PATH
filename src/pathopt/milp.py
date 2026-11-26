"""MILP bank selection with explicit native encodings and independent objective checks."""

from __future__ import annotations

import math
import threading

from ortools.linear_solver import pywraplp

from .constraints import Capacity, Coverage, Incompatible, Activation, Precedence, ActiveLimit
from .errors import ConfigurationError, UnsupportedFeature, ValidationError
from .evaluation import evaluate, validate_capabilities
from .models import SelectionResult


def solve_milp(model, budget):
    budget.check()
    model.SetTimeLimit(max(1, int(budget.remaining * 1000)))
    done = threading.Event()

    def watch():
        while not done.wait(0.005):
            if budget.expired:
                model.InterruptSolve()
                break

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        return model.Solve()
    finally:
        done.set()
        watcher.join()


class MILPCompilation:
    def __init__(self, problem, paths, backend):
        self.problem, self.paths = problem, paths
        self.model = pywraplp.Solver.CreateSolver(backend)
        if self.model is None or not self.model.IsMip():
            raise UnsupportedFeature(f"MILP backend {backend!r} is not available in this runtime")
        if backend.upper().startswith("HIGHS") and "highs" not in self.model.SolverVersion().lower():
            raise UnsupportedFeature("runtime does not expose a verified HiGHS backend; use a HiGHS plugin")
        self.choices = [self.model.BoolVar("p_" + str(i)) for i in range(len(paths))]
        self._active = {}

    def usage(self, key):
        return self.model.Sum(p.usage.get(key, 0) * v for p, v in zip(self.paths, self.choices))

    def active(self, key):
        if key not in self._active:
            v = self.model.BoolVar("active_" + key)
            upper = sum(p.usage.get(key, 0) for p in self.paths)
            self.model.Add(self.usage(key) >= v)
            self.model.Add(self.usage(key) <= upper * v)
            self._active[key] = v
        return self._active[key]

    def tasks_active(self, tasks):
        terms = [v for p, v in zip(self.paths, self.choices) if set(tasks).intersection(p.tasks)]
        active = self.model.BoolVar("tasks_active")
        self.model.Add(active <= self.model.Sum(terms))
        for term in terms:
            self.model.Add(active >= term)
        return active

    def threshold(self, key, threshold):
        threshold = math.ceil(threshold)
        if threshold <= 0:
            return 1
        upper = sum(p.usage.get(key, 0) for p in self.paths)
        active = self.model.BoolVar("threshold_" + key)
        self.model.Add(self.usage(key) >= threshold * active)
        self.model.Add(self.usage(key) <= threshold - 1 + max(0, upper - threshold + 1) * active)
        return active

    def maximum_selected(self, values):
        if not values:
            return 0
        if any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
            raise ConfigurationError("MILP maximum needs finite numeric payloads")
        lo, hi = min(values), max(values)
        maximum = self.model.NumVar(lo, hi, "maximum_selected")
        witnesses = []
        for value, choice in zip(values, self.choices):
            witness = self.model.BoolVar("maximum_witness")
            witnesses.append(witness)
            self.model.Add(witness <= choice)
            self.model.Add(maximum >= value - (hi - lo) * (1 - choice))
            self.model.Add(maximum <= value + (hi - lo) * (1 - witness))
        self.model.Add(self.model.Sum(witnesses) == 1)
        return maximum

    def positive_part(self, expr, lower, upper):
        if lower >= 0:
            return expr
        if upper <= 0:
            return 0
        v = self.model.NumVar(0, upper, "positive_part")
        active = self.model.BoolVar("positive_part_active")
        self.model.Add(v >= expr)
        self.model.Add(v <= upper * active)
        self.model.Add(v <= expr - lower * (1 - active))
        return v


def _encode(c, plugin, spec):
    custom = getattr(plugin, "encode_milp", None)
    if callable(custom):
        return custom(c, spec)
    p, m = spec.parameters, c.model
    if type(plugin) is Capacity:
        expr = c.usage(p["key"]) + m.Sum(a["amount"] * c.active(a["key"]) for a in p.get("activations", []))
        if spec.kind == "hard":
            m.Add(expr <= p["capacity"])
            return None
        upper = sum(x.usage.get(p["key"], 0) for x in c.paths) + sum(
            a["amount"] for a in p.get("activations", [])
        )
        return c.positive_part(expr - p["capacity"], -p["capacity"], upper - p["capacity"])
    if type(plugin) is Coverage:
        expr = m.Sum(v for x, v in zip(c.paths, c.choices) if p["task"] in x.tasks)
        lo, hi = p.get("minimum", 1), p.get("maximum", 1)
        if spec.kind == "hard":
            m.Add(expr >= lo)
            m.Add(expr <= hi)
            return None
        return c.positive_part(lo - expr, lo - len(c.paths), lo) + c.positive_part(
            expr - hi, -hi, len(c.paths) - hi
        )
    if type(plugin) is Incompatible:
        m.Add(m.Sum(len(set(p["tasks"]).intersection(x.tasks)) * v for x, v in zip(c.paths, c.choices)) <= 1)
    elif type(plugin) is Activation:
        expr, active = c.usage(p["key"]), c.active(p["key"])
        m.Add(expr >= p.get("minimum", 1) * active)
        m.Add(expr <= p.get("maximum", 1) * active)
        if p.get("required", False):
            m.Add(active == 1)
    elif type(plugin) is Precedence:
        for a, va in zip(c.paths, c.choices):
            if p["before"] not in a.tasks:
                continue
            for b, vb in zip(c.paths, c.choices):
                if p["after"] in b.tasks and a.payload["end"] > b.payload["start"]:
                    m.Add(va + vb <= 1)
    elif type(plugin) is ActiveLimit:
        m.Add(m.Sum(c.active(k) for k in p["keys"]) <= p["maximum"])
    else:
        raise UnsupportedFeature(f"constraint {spec.id} needs encode_milp()")


class MILPSelector:
    cooperative = True

    def __init__(self, backend="SCIP", phase_tolerance=1e-7):
        if not math.isfinite(phase_tolerance) or phase_tolerance < 0:
            raise ConfigurationError("phase_tolerance must be finite and nonnegative")
        self.backend, self.phase_tolerance = backend, phase_tolerance

    def validate_capabilities(self, problem, registry):
        validate_capabilities(problem, registry)
        priced = {k for stage in problem.objective.stages for k, w in stage.weights.items() if w}
        soft = {s.metric for s in problem.constraints if s.kind == "soft"}
        builtin = (Capacity, Coverage, Incompatible, Activation, Precedence, ActiveLimit)
        for s in problem.constraints:
            if s.kind == "soft" and s.metric not in priced:
                continue
            plugin = registry.get("constraint", s.plugin)
            if (
                s.scope == "global"
                and type(plugin) not in builtin
                and not callable(getattr(plugin, "encode_milp", None))
            ):
                raise UnsupportedFeature(f"constraint {s.id} needs encode_milp()")
        for k in problem.objective.kpis:
            if k.id in priced and k.scope == "global" and k.id not in soft:
                if not callable(getattr(registry.get("metric", k.plugin), "encode_milp", None)):
                    raise UnsupportedFeature(f"KPI {k.id} needs encode_milp()")

    def solve(self, ctx, bank, budget, warm_start=()):
        budget.check()
        p, registry = ctx.problem, ctx.registry
        self.validate_capabilities(p, registry)
        c = MILPCompilation(p, bank, self.backend)
        m = c.model
        if not m.SetNumThreads(budget.workers):
            raise UnsupportedFeature("MILP backend cannot honor the worker allowance")
        for partition in p.partitions:
            vs = [v for x, v in zip(bank, c.choices) if x.partition == partition]
            if not vs:
                return SelectionResult(status="INFEASIBLE_RESTRICTED_BANK")
            m.Add(m.Sum(vs) == 1)
        priced = {k for stage in p.objective.stages for k, w in stage.weights.items() if w}
        metrics = {}
        for s in p.constraints:
            budget.check()
            if s.kind == "soft" and s.metric not in priced:
                continue
            plugin = registry.get("constraint", s.plugin)
            if s.scope == "path":
                values = [plugin.violation(p, (x,), s) for x in bank]
                if s.kind == "hard":
                    for value, variable in zip(values, c.choices):
                        if value:
                            m.Add(variable == 0)
                else:
                    metrics[s.metric] = m.Sum(value * v for value, v in zip(values, c.choices))
            else:
                value = _encode(c, plugin, s)
                if s.kind == "soft":
                    metrics[s.metric] = value
        for k in p.objective.kpis:
            if k.scope == "global" and k.id in priced and k.id not in metrics:
                metrics[k.id] = registry.get("metric", k.plugin).encode_milp(c, k.parameters)
        if warm_start:
            ids = {x.id for x in warm_start}
            m.SetHint(c.choices, [int(x.id in ids) for x in bank])
        selected, optimal, bound, last_status = (), [], None, "UNKNOWN"
        stages = p.objective.stages
        for index, stage in enumerate(stages):
            if budget.expired:
                break
            terms = []
            for k in p.objective.kpis:
                weight = stage.weights.get(k.id, 0) / k.scale * (-1 if k.role == "penalty" else 1)
                if not weight or k.role == "report":
                    continue
                expr = (
                    m.Sum(x.metrics[k.id] * v for x, v in zip(bank, c.choices))
                    if k.scope == "path"
                    else metrics[k.id]
                )
                terms.append(weight * expr)
            expr = m.Sum(terms)
            m.Maximize(expr)
            phase = budget.child(budget.remaining / (len(stages) - index))
            status = solve_milp(m, phase)
            last_status = {
                m.OPTIMAL: "OPTIMAL",
                m.FEASIBLE: "FEASIBLE",
                m.INFEASIBLE: "INFEASIBLE_RESTRICTED_BANK",
            }.get(status, "UNKNOWN")
            if status not in (m.OPTIMAL, m.FEASIBLE):
                if not selected:
                    return SelectionResult(status=last_status)
                break
            if any(abs(v.solution_value() - round(v.solution_value())) > 1e-6 for v in c.choices):
                raise ValidationError("MILP backend returned fractional bank decisions")
            selected = tuple(x for x, v in zip(bank, c.choices) if v.solution_value() > 0.5)
            value = m.Objective().Value()
            actual = evaluate(p, selected, registry).phase_values[index]
            if not math.isclose(value, actual, abs_tol=1e-6, rel_tol=1e-8):
                raise ValidationError("MILP objective encoding disagrees with independent KPI evaluation")
            optimal.append(status == m.OPTIMAL)
            bound = m.Objective().BestBound() + p.objective.constant
            m.Add(expr >= value - self.phase_tolerance)
        complete = len(optimal) == len(stages) and all(optimal)
        return SelectionResult(
            selected=selected,
            status=last_status,
            phase_optimal=tuple(optimal),
            proof_scope="bank" if complete else "none",
            bound=bound if len(optimal) == len(stages) else None,
        )
