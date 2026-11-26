from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from ortools.sat.python import cp_model

from pathopt.budget import Budget
from pathopt.errors import BudgetExpired
from pathopt.milp import solve_milp

from .ad_log_models import build, error_bound
from .data import discover, load
from .models import Trace, greedy


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for path in discover(args.data_dir):
        if not path.name.startswith("ad_campaign") or (args.only and args.only not in path.name):
            continue
        data = load(path)
        for seed in range(args.seeds):
            methods = (
                ["CP-SAT log-PWL", "SCIP log-PWL"] if seed % 2 == 0 else ["SCIP log-PWL", "CP-SAT log-PWL"]
            )
            for method in methods:
                file = args.output / f"{path.stem}__{method}__seed{seed}.json"
                if file.exists():
                    continue
                started = time.monotonic()
                budget = Budget.seconds(args.seconds, 1)
                trace = Trace(data, started)
                common = greedy(data)
                trace.record(common, "common_greedy_seed")
                status = "UNKNOWN"
                errors = []
                proof = "none"
                try:
                    model, decode, scale = build(data, budget, common, method)
                    if method.startswith("CP-SAT"):
                        if model.validate():
                            raise ValueError(model.validate())
                        solver = cp_model.CpSolver()
                        solver.parameters.num_search_workers = 1
                        solver.parameters.max_time_in_seconds = budget.remaining
                        solver.parameters.random_seed = seed
                        solver.parameters.linearization_level = 2

                        class Callback(cp_model.CpSolverSolutionCallback):
                            def on_solution_callback(self):
                                trace.record(decode(self), "log_pwl_incumbent")
                                if budget.expired:
                                    self.stop_search()

                        budget.check()
                        code = solver.solve(model, Callback())
                        status = solver.status_name(code)
                        if code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                            trace.record(decode(solver), "log_pwl_final")
                    else:
                        code = solve_milp(model, budget)
                        status = {model.OPTIMAL: "OPTIMAL", model.FEASIBLE: "FEASIBLE"}.get(code, "UNKNOWN")
                        if code in (model.OPTIMAL, model.FEASIBLE):
                            trace.record(decode(model), "scip_return_observation")
                    if status == "OPTIMAL":
                        proof = "approximate_global"
                except BudgetExpired:
                    status = "TIME_LIMIT"
                except Exception as exc:
                    status = "ERROR"
                    errors.append(f"{type(exc).__name__}: {exc}")
                result = {
                    "family": data.family,
                    "instance": path.name,
                    "method": method,
                    "seed": seed,
                    "budget_s": args.seconds,
                    "elapsed_s": time.monotonic() - started,
                    "status": status,
                    "proof_scope": proof,
                    "objective": trace.best,
                    "best_time_s": trace.events[-1]["seconds"],
                    "trace": trace.events,
                    "solution": trace.solution,
                    "errors": errors,
                    "advertising_profit_error_bound": error_bound(data),
                    "formulation": "log exposure + concave tangent upper envelope; exploratory alternative; fixed parameters",
                }
                file.write_text(json.dumps(result, indent=2))
                print(
                    path.name,
                    seed,
                    method,
                    status,
                    trace.best,
                    round(result["elapsed_s"], 3),
                    errors,
                    flush=True,
                )


if __name__ == "__main__":
    main()
