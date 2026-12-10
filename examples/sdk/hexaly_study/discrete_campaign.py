"""Matched original-rule comparisons for seven discrete public-data families.

CP-SAT uses the same algebraic IR as PATH's CP-LNS generator without the bank;
Hexaly has an independently written IR interpreter. This compares orchestration,
not wholly independent CP formulations or vendor-tuned reference models.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from time import monotonic

from ortools.sat.python import cp_model

from pathopt.budget import Budget
from pathopt.discrete_templates import read_discrete
from pathopt.errors import BudgetExpired
from pathopt.modeling import compile_model
from .hexaly_backend import license_token


class Trace:
    def __init__(self, instance, started):
        self.instance, self.started = instance, started
        self.events = []
        self.best = None
        self.solution = None

    def record(self, solution, source):
        actual = self.instance.evaluate(solution)
        if self.best is None or actual < self.best:
            self.best = actual
            self.solution = solution
            self.events.append(dict(seconds=monotonic() - self.started, objective=actual, source=source))


def hexaly_model(opt, data, budget):
    m = opt.model
    variables = [m.int(v["lower"], v["upper"]) for v in data["variables"]]
    cache = {}

    def expr(node):
        budget.check()
        key = json.dumps(node, sort_keys=True, separators=(",", ":"))
        if key in cache:
            return cache[key]
        op = node["op"]
        if op == "constant":
            v = node["numerator"] if node["denominator"] == 1 else node["numerator"] / node["denominator"]
        elif op == "variable":
            v = variables[node["index"]]
        elif op == "add":
            v = m.sum([expr(n) for n in node["args"]])
        elif op == "multiply":
            v = (
                node["numerator"] if node["denominator"] == 1 else node["numerator"] / node["denominator"]
            ) * expr(node["arg"])
        elif op == "max":
            v = m.max([expr(n) for n in node["args"]])
        elif op == "abs":
            v = m.abs(expr(node["arg"]))
        elif op == "indicator":
            a, b = expr(node["left"]), expr(node["right"])
            operation = node["operation"]
            if operation == "eq":
                v = a == b
            elif operation == "ne":
                v = a != b
            elif operation == "le":
                v = a <= b
            elif operation == "ge":
                v = a >= b
            elif operation == "lt":
                v = a < b
            elif operation == "gt":
                v = a > b
            else:
                raise ValueError("unsupported indicator comparison")
        elif op == "window_excess":
            demands = [expr(n) for n in node["args"]]
            q, capacity = node["window"], node["capacity"]
            v = m.sum([m.max(0, m.sum(demands[i : i + q]) - capacity) for i in range(len(demands) - q + 1)])
        elif op == "selected_min":
            v = m.min(
                [
                    node["default"] + (cost - node["default"]) * variables[i]
                    for cost, i in zip(node["values"], node["indices"])
                ]
            )
        elif op == "element":
            v = m.array(node["values"])[expr(node["index"])]
        else:
            raise ValueError("unsupported comparison expression " + op)
        cache[key] = v
        return v

    for rule in data["rules"]:
        budget.check()
        if rule["kind"] == "relation":
            a, b = expr(rule["left"]), expr(rule["right"])
            operation = rule["operation"]
            if operation == "eq":
                relation = a == b
            elif operation == "ne":
                relation = a != b
            elif operation == "le":
                relation = a <= b
            elif operation == "ge":
                relation = a >= b
            elif operation == "lt":
                relation = a < b
            elif operation == "gt":
                relation = a > b
            else:
                raise ValueError("unsupported comparison relation")
            m.constraint(relation)
        elif rule["kind"] == "global_cardinality":
            args = [expr(n) for n in rule["args"]]
            for label, count in enumerate(rule["counts"]):
                m.constraint(m.sum([v == label for v in args]) == count)
        elif rule["kind"] == "all_different":
            args = [expr(n) for n in rule["args"]]
            for i in range(len(args)):
                for j in range(i):
                    m.constraint(args[i] != args[j])
        else:
            raise ValueError("unsupported comparison constraint " + rule["kind"])
    objective = expr(data["objective"])
    m.minimize(objective) if data["sense"] == -1 else m.maximize(objective)
    return variables, objective


def solve_hexaly(built, budget, common, trace, seed):
    import hexaly.optimizer as hx

    with hx.HexalyOptimizer() as opt:
        instance = trace.instance
        if instance.family == "flp":
            m = opt.model
            sites = m.set(len(instance.distance))
            m.constraint(m.count(sites) >= 1)
            m.constraint(m.count(sites) <= instance.p)

            def distance_function(array):
                return m.lambda_function(lambda site: array[site])

            costs = []
            for row in instance.distance:
                budget.check()
                costs.append(m.min(sites, distance_function(m.array(list(row)))))
            objective = m.sum(costs)
            m.minimize(objective)

            def decode():
                return sorted(int(v) for v in sites.value)

            opt.model.close()
            if common is not None:
                sites.value.clear()
                for value in common:
                    sites.value.add(value)
        else:
            data = built.model._data()
            variables, objective = hexaly_model(opt, data, budget)

            def decode():
                return built.decode(
                    {spec["name"]: int(v.value) for v, spec in zip(variables, data["variables"])}
                )

            opt.model.close()
            if common is not None:
                values = built.encode(common)
                for v, spec in zip(variables, data["variables"]):
                    v.value = values[spec["name"]]
        opt.param.nb_threads = budget.workers
        opt.param.seed = seed
        opt.param.verbosity = 0
        opt.param.time_limit = max(1, math.ceil(budget.remaining))
        opt.param.set_gap_limit(0.0)
        opt.param.time_between_ticks = 1
        opt.param.iteration_between_ticks = 100

        def record():
            solution = decode()
            actual = trace.instance.evaluate(solution)
            if not math.isclose(actual, float(objective.value), rel_tol=1e-12, abs_tol=1e-7):
                raise ValueError("Hexaly/domain objective mismatch")
            trace.record(solution, "hexaly_observation")

        def tick(optimizer, _):
            if budget.expired:
                optimizer.stop()
                return
            if optimizer.solution.status in (hx.HxSolutionStatus.FEASIBLE, hx.HxSolutionStatus.OPTIMAL):
                record()

        for callback in (
            hx.HxCallbackType.TIME_TICKED,
            hx.HxCallbackType.ITERATION_TICKED,
            hx.HxCallbackType.PHASE_ENDED,
        ):
            opt.add_callback(callback, tick)
        budget.check()
        opt.solve()
        status = opt.solution.status
        proof = "none"
        if status in (hx.HxSolutionStatus.FEASIBLE, hx.HxSolutionStatus.OPTIMAL):
            record()
            bound = float(opt.solution.get_objective_bound(0))
            if (
                status == hx.HxSolutionStatus.OPTIMAL
                and math.isfinite(bound)
                and math.isclose(bound, trace.best, abs_tol=1e-7, rel_tol=0)
            ):
                proof = "global"
        return status.name, proof


def solve_cpsat(instance, budget, common, trace, seed, *, assignment=True):
    scale = 1
    use_assignment = instance.family == "flp" and assignment
    use_car_onehot = instance.family == "car" and assignment
    if use_assignment:
        n = len(instance.distance)
        m = cp_model.CpModel()
        opened = [m.new_bool_var(f"open_{j}") for j in range(n)]
        m.add(sum(opened) >= 1)
        m.add(sum(opened) <= instance.p)
        terms = []
        for i, row in enumerate(instance.distance):
            budget.check()
            x = [m.new_bool_var(f"client_{i}_{j}") for j in range(n)]
            m.add_exactly_one(x)
            for j, v in enumerate(x):
                m.add(v <= opened[j])
                terms.append(row[j] * v)
            if common is not None:
                closest = min(common, key=lambda j: row[j])
                for j, v in enumerate(x):
                    m.add_hint(v, int(j == closest))
        if common is not None:
            for j, v in enumerate(opened):
                m.add_hint(v, int(j in common))
        m.minimize(sum(terms))

        def decode(value):
            return [j for j, variable in enumerate(opened) if value(variable)]

        exact_projection = False
    elif use_car_onehot:
        n, k = sum(instance.counts), len(instance.counts)
        m = cp_model.CpModel()
        rows = []
        for i in range(n):
            budget.check()
            row = [m.new_bool_var(f"car_{i}_{c}") for c in range(k)]
            m.add_exactly_one(row)
            rows.append(row)
            if common is not None:
                for c, v in enumerate(row):
                    m.add_hint(v, int(c == common[i]))
        for c, count in enumerate(instance.counts):
            budget.check()
            m.add(sum(row[c] for row in rows) == count)
        terms = []
        for o, (capacity, q) in enumerate(zip(instance.limits, instance.windows)):
            classes = [c for c in range(k) if instance.options[c][o]]
            for start in range(n - q + 1):
                budget.check()
                excess = m.new_int_var(0, q - capacity, "overload")
                m.add(excess >= sum(rows[i][c] for i in range(start, start + q) for c in classes) - capacity)
                terms.append(excess)
                if common is not None:
                    load = sum(instance.options[c][o] for c in common[start : start + q])
                    m.add_hint(excess, max(0, load - capacity))
        m.minimize(sum(terms))

        def decode(value):
            return [next(c for c, v in enumerate(row) if value(v)) for row in rows]

        # A feasible auxiliary overload may be slack; original evaluation projects
        # it down to the exact same sequence's true cost, never to a worse score.
        exact_projection = False
    else:
        built = instance.build(budget)
        data = built.model._data()
        warm = built.encode(common) if common is not None else None
        compiler = compile_model(
            data, warm=[warm[v["name"]] for v in data["variables"]] if warm else None, budget=budget
        )
        m = compiler.model
        scale = compiler.objective.scale

        def decode(value):
            return built.decode({v["name"]: value(x) for v, x in zip(data["variables"], compiler.variables)})

        exact_projection = True
    solver = cp_model.CpSolver()
    solver.parameters.cp_model_presolve = use_assignment or use_car_onehot
    solver.parameters.num_search_workers = budget.workers
    solver.parameters.random_seed = seed
    budget.check()
    solver.parameters.max_time_in_seconds = budget.remaining

    class Callback(cp_model.CpSolverSolutionCallback):
        def on_solution_callback(self):
            if budget.expired:
                self.stop_search()
                return
            solution = decode(self.value)
            actual = instance.evaluate(solution)
            reported = self.objective_value / scale
            # The assignment formulation can project a feasible incumbent to its
            # nearest-open-site allocation. This original-rule repair cannot worsen cost.
            if (
                exact_projection and not math.isclose(actual, reported, rel_tol=1e-12, abs_tol=1e-7)
            ) or actual > reported + 1e-7:
                raise ValueError("CP-SAT/domain objective mismatch")
            trace.record(solution, "cpsat_incumbent")

    code = solver.solve(m, Callback())
    proof = "none"
    if code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        final = decode(solver.value)
        actual = instance.evaluate(final)
        trace.record(final, "cpsat_final")
        if code == cp_model.OPTIMAL:
            if not math.isclose(actual, solver.best_objective_bound / scale, rel_tol=0, abs_tol=1e-7):
                raise ValueError("CP-SAT optimum does not agree with original objective")
            proof = "global"
    return solver.status_name(code), proof


def trial(path, family, method, seconds, workers, seed):
    path = Path(path)
    instance = read_discrete(path, family)
    queued = monotonic()
    with license_token(Budget.seconds(120, workers)):
        waited = monotonic() - queued
        started = monotonic()
        budget = Budget.seconds(seconds, workers)
        trace = Trace(instance, started)
        status = "UNKNOWN"
        proof = "none"
        errors = []
        diagnostics = {
            "cp_model_presolve": False,
            "policy": "explicit 9.15 presolve compatibility workaround",
        }
        try:
            common = instance.initial()
            if common is not None:
                trace.record(common, "common_seed")
            budget.check()
            if method in (
                "PATH",
                "PATH algebraic",
                "PATH native",
                "PATH hybrid",
                "PATH reset",
                "PATH continuation",
            ):
                result = instance.solve(
                    budget.remaining,
                    workers=workers,
                    seed=seed,
                    initial=common,
                    generation={
                        "PATH": "auto",
                        "PATH algebraic": "algebraic",
                        "PATH native": "native",
                        "PATH hybrid": "hybrid",
                        "PATH reset": "native",
                        "PATH continuation": "native",
                    }[method],
                    native_continuation=True
                    if method == "PATH continuation"
                    else False
                    if method == "PATH reset"
                    else None,
                    on_incumbent=lambda elapsed, sol, value: trace.record(sol, "path_validated_incumbent"),
                )
                status = str(result.status)
                proof = result.proof_scope
                errors = list(result.errors)
                diagnostics = result.raw.diagnostics
                if result.solution is not None:
                    trace.record(result.solution, "path_final")
            elif method in ("CP-SAT", "CP-SAT IR"):
                status, proof = solve_cpsat(
                    instance, budget, common, trace, seed, assignment=method != "CP-SAT IR"
                )
                diagnostics = {
                    "encoding": "pmedian_assignment"
                    if instance.family == "flp" and method == "CP-SAT"
                    else "car_onehot"
                    if instance.family == "car" and method == "CP-SAT"
                    else "algebraic_ir",
                    "cp_model_presolve": instance.family in ("flp", "car") and method == "CP-SAT",
                }
            elif method == "Hexaly":
                status, proof = solve_hexaly(
                    None if instance.family == "flp" else instance.build(budget), budget, common, trace, seed
                )
            else:
                raise ValueError("unknown comparison method")
        except BudgetExpired:
            status = "TIME_LIMIT"
        except Exception as exc:
            status = "ERROR"
            errors.append(type(exc).__name__ + ": " + str(exc))
        within = [r for r in trace.events if r["seconds"] <= seconds]
        return dict(
            instance=path.name,
            family=instance.family,
            method=method,
            seed=seed,
            workers=workers,
            budget_s=seconds,
            direction="minimize",
            objective=trace.best,
            objective_at_budget=within[-1]["objective"] if within else None,
            status=status,
            proof_scope=proof,
            proof_time_s=monotonic() - started if proof == "global" and not errors else None,
            elapsed_s=monotonic() - started,
            license_wait_s=waited,
            trace=trace.events,
            solution=trace.solution,
            errors=errors,
            original_validated=trace.solution is not None and not errors,
            diagnostics=diagnostics,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    config = json.loads(args.manifest.read_text())
    allowed = {
        "PATH",
        "PATH algebraic",
        "PATH native",
        "PATH hybrid",
        "PATH reset",
        "PATH continuation",
        "CP-SAT",
        "CP-SAT IR",
        "Hexaly",
    }
    methods = config.get("methods", ["PATH", "CP-SAT", "Hexaly"])
    if (
        type(config.get("seconds")) not in (int, float)
        or not math.isfinite(config["seconds"])
        or config["seconds"] <= 0
        or type(config.get("workers")) is not int
        or not 1 <= config["workers"] <= 128
        or not isinstance(methods, list)
        or not methods
        or len(set(methods)) != len(methods)
        or any(m not in allowed for m in methods)
        or not isinstance(config.get("seeds"), list)
        or not config["seeds"]
        or any(type(v) is not int or not 0 <= v < 2**31 for v in config["seeds"])
        or len(set(config["seeds"])) != len(config["seeds"])
        or not isinstance(config.get("cases"), list)
        or not config["cases"]
    ):
        raise ValueError("invalid discrete comparison configuration")
    result = {"configuration": config, "trials": []}
    for case_index, case in enumerate(config["cases"]):
        selected_methods = case.get("methods", methods)
        if (
            not isinstance(selected_methods, list)
            or not selected_methods
            or len(set(selected_methods)) != len(selected_methods)
            or any(m not in allowed for m in selected_methods)
        ):
            raise ValueError("invalid per-case comparison methods")
        for seed in config["seeds"]:
            k = (seed + case_index) % len(selected_methods)
            for method in selected_methods[k:] + selected_methods[:k]:
                row = trial(case["path"], case["family"], method, config["seconds"], config["workers"], seed)
                row["catalogue_id"] = case.get("id")
                row["case_role"] = case.get("role", "development")
                result["trials"].append(row)
                temporary = args.output.with_suffix(".tmp")
                temporary.write_text(json.dumps(result, indent=2))
                temporary.replace(args.output)
                print(
                    case["family"],
                    Path(case["path"]).name,
                    seed,
                    method,
                    row["objective_at_budget"],
                    row["errors"],
                    flush=True,
                )
    print("COMPLETE", flush=True)


if __name__ == "__main__":
    main()
