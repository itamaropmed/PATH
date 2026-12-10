from __future__ import annotations

import itertools
import math
import threading
from fractions import Fraction

from ortools.sat.python import cp_model

from .errors import BudgetExpired, ConfigurationError, UnsupportedFeature
from .evaluation import better, evaluate, validate_capabilities, validate_selection
from .hypergraph import CandidateHypergraph, problem_hypergraph
from .models import SelectionResult


class Compilation:
    def __init__(self, problem, paths):
        self.problem, self.paths = problem, paths
        self.model = cp_model.CpModel()
        self.choices = [self.model.new_bool_var("p_" + str(i)) for i in range(len(paths))]
        self._active = {}

    def usage(self, key):
        return sum(p.usage.get(key, 0) * v for p, v in zip(self.paths, self.choices))

    def active(self, key):
        if key not in self._active:
            v = self.model.new_bool_var("active_" + key)
            n = self.usage(key)
            self.model.add(n >= 1).only_enforce_if(v)
            self.model.add(n == 0).only_enforce_if(v.Not())
            self._active[key] = v
        return self._active[key]

    def tasks_active(self, tasks):
        terms = [v for p, v in zip(self.paths, self.choices) if set(tasks).intersection(p.tasks)]
        active = self.model.new_bool_var("tasks_active")
        if terms:
            self.model.add_max_equality(active, terms)
        else:
            self.model.add(active == 0)
        return active


def solve_cp(model, budget, seed):
    budget.check()
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = budget.remaining
    solver.parameters.num_search_workers = budget.workers
    solver.parameters.random_seed = seed % (2**31 - 1)
    done = threading.Event()

    def watch():
        while not done.wait(0.005):
            if budget.expired:
                solver.stop_search()
                break

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        status = solver.solve(model)
    finally:
        done.set()
        watcher.join()
    return solver, status


class CPSATSelector:
    cooperative = True

    def __init__(self, max_coefficient_scale=1_000_000):
        self.max_coefficient_scale = max_coefficient_scale
        self.hypergraph = CandidateHypergraph()

    @property
    def diagnostics(self):
        return {"hypergraph": self.hypergraph.stats()}

    def validate_capabilities(self, problem, registry):
        validate_capabilities(problem, registry)
        priced = {k for stage in problem.objective.stages for k, v in stage.weights.items() if v}
        for s in problem.constraints:
            if s.kind == "soft" and s.metric not in priced:
                continue
            plugin = registry.get("constraint", s.plugin)
            graph_encoded = s.kind == "hard" and (
                s.scope == "path" or callable(getattr(plugin, "hypergraph_edges", None))
            )
            if not graph_encoded and not callable(getattr(plugin, "encode", None)):
                raise UnsupportedFeature(f"constraint {s.id} has no CP-SAT encoding")
        soft = {s.metric for s in problem.constraints if s.kind == "soft"}
        for k in problem.objective.kpis:
            if k.scope == "global" and k.id not in soft and k.id in priced:
                if not callable(getattr(registry.get("metric", k.plugin), "encode", None)):
                    raise UnsupportedFeature(f"KPI {k.id} has no CP-SAT encoding")

    def solve(self, context, bank, budget, warm_start=()):
        problem, registry = context.problem, context.registry
        self.validate_capabilities(problem, registry)
        problem_hypergraph(self.hypergraph, problem, bank, registry, budget=budget)
        if self.hypergraph.additive and not self.hypergraph.relations:
            result = self.hypergraph.solve_mwis(
                budget,
                seed=context.rng.randrange(2**30),
                warm_start=[p.id for p in warm_start],
                max_coefficient_scale=self.max_coefficient_scale,
            )
            selected = tuple(self.hypergraph.nodes[key].model_copy(deep=True) for key in result["selected"])
            if selected and not math.isclose(
                evaluate(problem, selected, registry).value, result["objective"], rel_tol=1e-8, abs_tol=1e-7
            ):
                from .errors import ValidationError

                raise ValidationError("hypergraph weights disagree with original objective")
            return SelectionResult(
                selected=selected,
                status="INFEASIBLE_RESTRICTED_BANK" if result["status"] == "INFEASIBLE" else result["status"],
                phase_optimal=(result["proof_scope"] == "bank",),
                proof_scope=result["proof_scope"],
                bound=result["bound"],
            )
        c = Compilation(problem, bank)
        self.hypergraph.encode_edges(c.model, {p.id: v for p, v in zip(bank, c.choices)}, budget)
        for partition in problem.partitions:
            choices = [v for p, v in zip(c.paths, c.choices) if p.partition == partition]
            if not choices:
                return SelectionResult(status="INFEASIBLE_RESTRICTED_BANK")
            c.model.add_exactly_one(choices)
        metrics = {}
        priced = {k for stage in problem.objective.stages for k, v in stage.weights.items() if v}
        residual_ids = {r.id for r in self.hypergraph.relations if r.kind == "plugin_constraint"}
        for s in problem.constraints:
            budget.check()
            if s.kind == "hard" and s.id not in residual_ids:
                continue
            if s.kind == "soft" and s.metric not in priced:
                continue
            plugin = registry.get("constraint", s.plugin)
            if s.scope == "path":
                values = [plugin.violation(problem, (p,), s) for p in bank]
                if s.kind == "hard":
                    for v, bad in zip(c.choices, values):
                        if bad:
                            c.model.add(v == 0)
                else:
                    if any(float(n) != int(n) for n in values):
                        raise UnsupportedFeature(
                            "fractional local violation requires an explicit exact CP encoding"
                        )
                    metrics[s.metric] = sum(int(n) * v for n, v in zip(values, c.choices))
            else:
                v = plugin.encode(c, s)
                if s.kind == "soft":
                    metrics[s.metric] = v
        for k in problem.objective.kpis:
            if k.scope == "global" and k.id not in metrics and k.id in priced:
                metrics[k.id] = registry.get("metric", k.plugin).encode(c, k.parameters)
        warm_ids = {p.id for p in warm_start}
        for p, v in zip(bank, c.choices):
            c.model.add_hint(v, int(p.id in warm_ids))
        selected = ()
        optimal = []
        last_bound = None
        last_status = "UNKNOWN"
        stages = problem.objective.stages
        for index, stage in enumerate(stages):
            if budget.expired:
                break
            terms = []
            for k in problem.objective.kpis:
                coeff = Fraction(str(stage.weights.get(k.id, 0))) / Fraction(str(k.scale))
                if k.role == "penalty":
                    coeff = -coeff
                if not coeff or k.role == "report":
                    continue
                if k.scope == "path":
                    terms.extend((coeff * Fraction(str(p.metrics[k.id])), v) for p, v in zip(bank, c.choices))
                else:
                    terms.append((coeff, metrics[k.id]))
            scale = math.lcm(*(a.denominator for a, _ in terms)) if terms else 1
            if scale > self.max_coefficient_scale:
                raise ConfigurationError("objective precision exceeds the configured exact integer scale")
            expr = sum(int(a * scale) * v for a, v in terms)
            c.model.maximize(expr)
            error = c.model.validate()
            if error:
                raise ConfigurationError("invalid CP-SAT model: " + error)
            phase_budget = budget.child(budget.remaining / (len(stages) - index))
            try:
                solver, status = solve_cp(c.model, phase_budget, context.rng.randrange(2**30))
            except BudgetExpired:
                break
            last_status = solver.status_name(status)
            if status not in (cp_model.FEASIBLE, cp_model.OPTIMAL):
                if status == cp_model.INFEASIBLE and not selected:
                    return SelectionResult(status="INFEASIBLE_RESTRICTED_BANK")
                break
            selected = tuple(p for p, v in zip(bank, c.choices) if solver.value(v))
            actual = evaluate(problem, selected, registry).phase_values[index]
            if not math.isclose(actual, solver.value(expr) / scale, rel_tol=1e-8, abs_tol=1e-7):
                from .errors import ValidationError

                raise ValidationError("backend objective encoding disagrees with independent KPI evaluation")
            optimal.append(status == cp_model.OPTIMAL)
            last_bound = solver.best_objective_bound / scale + problem.objective.constant
            c.model.add(expr >= solver.value(expr))
            c.model.clear_hints()
            selected_ids = {p.id for p in selected}
            for p, v in zip(bank, c.choices):
                c.model.add_hint(v, int(p.id in selected_ids))
        self.hypergraph.solved_revision = self.hypergraph.revision
        complete = len(optimal) == len(stages) and all(optimal)
        return SelectionResult(
            selected=selected,
            status=last_status,
            phase_optimal=tuple(optimal),
            proof_scope="bank" if complete else "none",
            bound=last_bound if len(optimal) == len(stages) else None,
        )


class EnumeratingSelector:
    cooperative = True
    """Reference selector supporting arbitrary evaluable global terms on small finite banks."""

    def __init__(self, max_combinations=1_000_000):
        self.max_combinations = max_combinations

    def validate_capabilities(self, problem, registry):
        validate_capabilities(problem, registry)

    def solve(self, context, bank, budget, warm_start=()):
        p = context.problem
        groups = [[x for x in bank if x.partition == k] for k in p.partitions]
        if any(not g for g in groups):
            return SelectionResult(status="INFEASIBLE_RESTRICTED_BANK")
        if math.prod(map(len, groups)) > self.max_combinations:
            raise ConfigurationError("enumeration limit exceeded; use another selector")
        selected, report, exhausted = (), None, True
        for choice in itertools.product(*groups):
            if budget.expired:
                exhausted = False
                break
            try:
                if validate_selection(p, choice, context.adapter, context.registry, budget):
                    continue
            except BudgetExpired:
                exhausted = False
                break
            value = evaluate(p, choice, context.registry)
            if better(value, report):
                selected, report = choice, value
        return SelectionResult(
            selected=selected,
            status="OPTIMAL"
            if exhausted and selected
            else "INFEASIBLE_RESTRICTED_BANK"
            if exhausted
            else "UNKNOWN",
            phase_optimal=tuple(exhausted for _ in p.objective.stages) if selected else (),
            proof_scope="bank" if exhausted and selected else "none",
        )
