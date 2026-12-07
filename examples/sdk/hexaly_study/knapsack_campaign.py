"""Single-capacity knapsack comparison; original models, shared seeds and timed validation."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path

from ortools.sat.python import cp_model

from pathopt.budget import Budget
from pathopt.errors import BudgetExpired
from pathopt.knapsack import read_knapsack

from .hexaly_backend import _solve_hexaly, license_token
from .maxcut_campaign import Trace


@dataclass
class Data:
    model: object
    family: str = "knapsack"

    def evaluate(self, selected):
        return self.model.evaluate(selected)


def trial(path, method, seconds, workers, seed):
    model = read_knapsack(path)
    # Serialize own licensed studies; queue wait is not silently charged to one competitor.
    queued = time.monotonic()
    with license_token(Budget.seconds(120, workers)):
        waited = time.monotonic() - queued
        started = time.monotonic()
        budget = Budget.seconds(seconds, workers)
        trace = Trace(Data(model), started)
        status, proof, proof_time = "UNKNOWN", "none", None
        errors = []
        diagnostics = {}
        try:
            common = model.greedy()
            trace.record(common, "common_seed")
            budget.check()
            if method == "PATH":
                result = model.solve(
                    budget.remaining,
                    workers=workers,
                    seed=seed,
                    initial=common,
                    on_incumbent=lambda _, paths, report: trace.record(
                        sorted(i for p in paths for i in p.payload["selected"]), "path_validated_incumbent"
                    ),
                )
                status, proof, errors, diagnostics = (
                    str(result.status),
                    result.proof_scope,
                    list(result.errors),
                    result.diagnostics,
                )
                if result.solution is not None:
                    trace.record(result.solution, "path_final")
                if proof == "global":
                    proof_time = time.monotonic() - started
            elif method in ("CP-SAT", "CP-SAT search"):
                cp = cp_model.CpModel()
                x = []
                hint = set(common)
                for i in range(len(model.weights)):
                    if i % 1024 == 0:
                        budget.check()
                    variable = cp.new_bool_var(f"x{i}")
                    x.append(variable)
                    cp.add_hint(variable, int(i in hint))
                cp.add(sum(w * v for w, v in zip(model.weights, x)) <= model.capacity)
                cp.maximize(sum(p * v for p, v in zip(model.values, x)))
                solver = cp_model.CpSolver()
                solver.parameters.cp_model_presolve = method != "CP-SAT search"
                solver.parameters.num_search_workers = workers
                solver.parameters.random_seed = seed
                budget.check()
                solver.parameters.max_time_in_seconds = budget.remaining

                class Callback(cp_model.CpSolverSolutionCallback):
                    def on_solution_callback(self):
                        if budget.expired:
                            self.stop_search()
                            return
                        trace.record([i for i, v in enumerate(x) if self.value(v)], "cpsat_incumbent")

                code = solver.solve(cp, Callback())
                status = solver.status_name(code)
                if code in (cp_model.FEASIBLE, cp_model.OPTIMAL):
                    trace.record([i for i, v in enumerate(x) if solver.value(v)], "cpsat_final")
                if code == cp_model.OPTIMAL:
                    proof = "global"
                    proof_time = time.monotonic() - started
            elif method == "Hexaly":
                status, proof = _solve_hexaly(trace.data, budget, common, trace, seed)
                if proof == "global":
                    proof_time = time.monotonic() - started
            else:
                raise ValueError("unknown method")
        except BudgetExpired:
            status = "TIME_LIMIT"
        except Exception as exc:
            status = "ERROR"
            errors.append(type(exc).__name__ + ": " + str(exc))
        within = [e for e in trace.events if e["seconds"] <= seconds]
        return dict(
            instance=path.name,
            method=method,
            seed=seed,
            budget_s=seconds,
            workers=workers,
            direction="maximize",
            objective_at_budget=within[-1]["objective"] if within else None,
            objective=trace.best,
            status=status,
            proof_scope=proof,
            proof_time_s=proof_time,
            elapsed_s=time.monotonic() - started,
            license_wait_s=waited,
            trace=trace.events,
            errors=errors,
            solution=trace.solution,
            diagnostics=diagnostics,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    config = json.loads(args.manifest.read_text())
    if (
        type(config["seconds"]) not in (int, float)
        or not math.isfinite(config["seconds"])
        or config["seconds"] <= 0
        or type(config["workers"]) is not int
        or config["workers"] < 1
    ):
        raise ValueError("invalid budgets")
    result = {"configuration": config, "trials": []}
    methods = config.get("methods", ["PATH", "CP-SAT", "Hexaly"])
    if (
        not isinstance(methods, list)
        or not methods
        or len(set(methods)) != len(methods)
        or any(m not in ("PATH", "CP-SAT", "CP-SAT search", "Hexaly") for m in methods)
        or not isinstance(config["seeds"], list)
        or not config["seeds"]
        or any(type(seed) is not int or not 0 <= seed < 2**31 for seed in config["seeds"])
        or len(set(config["seeds"])) != len(config["seeds"])
        or not isinstance(config["paths"], list)
        or not config["paths"]
    ):
        raise ValueError("invalid methods, paths or seeds")
    for name in config["paths"]:
        for seed in config["seeds"]:
            for method in methods[seed % len(methods) :] + methods[: seed % len(methods)]:
                row = trial(Path(name), method, config["seconds"], config["workers"], seed)
                result["trials"].append(row)
                tmp = args.output.with_suffix(".tmp")
                tmp.write_text(json.dumps(result, indent=2))
                tmp.replace(args.output)
                print(
                    row["instance"],
                    seed,
                    method,
                    row["objective_at_budget"],
                    row["status"],
                    row["errors"],
                    flush=True,
                )
                if row["errors"]:
                    raise RuntimeError("Inspect failed trial before continuing")
    print("COMPLETE", flush=True)


if __name__ == "__main__":
    main()
