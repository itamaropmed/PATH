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
        data = built.model._data()
        variables, objective = hexaly_model(opt, data, budget)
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
            solution = built.decode(
                {spec["name"]: int(v.value) for v, spec in zip(variables, data["variables"])}
            )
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
            if method == "PATH":
                result = instance.solve(
                    budget.remaining,
                    workers=workers,
                    seed=seed,
                    initial=common,
                    on_incumbent=lambda elapsed, sol, value: trace.record(sol, "path_validated_incumbent"),
                )
                status = str(result.status)
                proof = result.proof_scope
                errors = list(result.errors)
                diagnostics = result.raw.diagnostics
                if result.solution is not None:
                    trace.record(result.solution, "path_final")
            elif method == "CP-SAT":
                built = instance.build(budget)
                data = built.model._data()
                warm = built.encode(common) if common is not None else None
                compiler = compile_model(
                    data, warm=[warm[v["name"]] for v in data["variables"]] if warm else None, budget=budget
                )
                solver = cp_model.CpSolver()
                solver.parameters.cp_model_presolve = data.get("cp_presolve", True)
                solver.parameters.num_search_workers = workers
                solver.parameters.random_seed = seed
                budget.check()
                solver.parameters.max_time_in_seconds = budget.remaining

                def record(source):
                    values = {
                        v["name"]: solver.value(x) for v, x in zip(data["variables"], compiler.variables)
                    }
                    trace.record(built.decode(values), source)

                class Callback(cp_model.CpSolverSolutionCallback):
                    def on_solution_callback(self):
                        if budget.expired:
                            self.stop_search()
                            return
                        values = {
                            v["name"]: self.value(x) for v, x in zip(data["variables"], compiler.variables)
                        }
                        solution = built.decode(values)
                        actual = instance.evaluate(solution)
                        if not math.isclose(
                            actual,
                            self.objective_value / compiler.objective.scale,
                            rel_tol=1e-12,
                            abs_tol=1e-7,
                        ):
                            raise ValueError("CP-SAT/domain objective mismatch")
                        trace.record(solution, "cpsat_incumbent")

                code = solver.solve(compiler.model, Callback())
                status = solver.status_name(code)
                if code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                    record("cpsat_final")
                if code == cp_model.OPTIMAL:
                    proof = "global"
            elif method == "Hexaly":
                status, proof = solve_hexaly(instance.build(budget), budget, common, trace, seed)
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
            elapsed_s=monotonic() - started,
            license_wait_s=waited,
            trace=trace.events,
            solution=trace.solution,
            errors=errors,
            diagnostics=diagnostics,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    config = json.loads(args.manifest.read_text())
    result = {"configuration": config, "trials": []}
    for case in config["cases"]:
        for seed in config["seeds"]:
            methods = ["PATH", "CP-SAT", "Hexaly"]
            k = seed % 3
            for method in methods[k:] + methods[:k]:
                row = trial(case["path"], case["family"], method, config["seconds"], config["workers"], seed)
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
