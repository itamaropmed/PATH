"""Run: python -m examples.sdk.hexaly_study.run --data-dir PATH --output PATH --seconds 5 --seeds 3"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import time
from pathlib import Path

from pathopt import Optimizer, PluginSpec, SolveConfig, default_registry
from pathopt.budget import Budget
from pathopt.errors import BudgetExpired

from .data import load
from .competitors import local_search, scip_model
from pathopt.milp import solve_milp
from .models import (
    SURVIVAL_SCALE,
    Trace,
    advertising_model,
    aircraft_model,
    batch_full_model,
    greedy,
    solve_model,
)
from .path_models import problem_for


def run_one(data, path, method, seconds, seed):
    started = time.monotonic()
    budget = Budget.seconds(seconds, workers=1)
    trace = Trace(data, started)
    status = "UNKNOWN"
    errors = []
    counts = {}
    proof = "none"
    common = greedy(data)
    if common is not None:
        trace.record(common, "common_greedy_seed")
    seed_done = time.monotonic() - started
    try:
        if method == "CP-SAT":
            builder = {
                "advertising": advertising_model,
                "aircraft": aircraft_model,
                "batch": batch_full_model,
            }[data.family]
            model, decode, scale = builder(data, budget, common)
            model_built = time.monotonic() - started
            budget.check()
            error = model.validate()
            if error:
                raise ValueError(error)
            solver, status_code, solution = solve_model(model, decode, budget, seed, trace)
            status = solver.status_name(status_code)
            proof = "quantized_global" if data.family == "advertising" else "global"
            if status != "OPTIMAL":
                proof = "none"
            if solution is not None and status == "OPTIMAL" and data.family != "advertising":
                if abs(data.evaluate(solution) - solver.objective_value / scale) > 1e-6:
                    raise ValueError("independent objective disagrees with CP-SAT")
        elif method == "SCIP":
            model, decode, scale = scip_model(data, budget, common)
            model_built = time.monotonic() - started
            budget.check()
            status_code = solve_milp(model, budget)
            status = {
                model.OPTIMAL: "OPTIMAL",
                model.FEASIBLE: "FEASIBLE",
                model.INFEASIBLE: "INFEASIBLE",
            }.get(status_code, "UNKNOWN")
            if status_code in (model.OPTIMAL, model.FEASIBLE):
                solution = decode(model)
                trace.record(solution, "scip_return_observation")
                if status_code == model.OPTIMAL:
                    if abs(data.evaluate(solution) - model.Objective().Value() / scale) > 1e-5:
                        raise ValueError("independent objective disagrees with SCIP")
                    proof = "global"
        elif method == "Local search":
            model_built = time.monotonic() - started
            iterations = local_search(data, budget, common, trace, seed)
            counts = {"iterations": iterations}
            status = "FEASIBLE" if trace.solution is not None else "NO_SOLUTION"
        else:
            registry = default_registry()
            p, adapter = problem_for(data, common, registry, hashlib.sha256(path.read_bytes()).hexdigest())
            model_built = time.monotonic() - started
            if budget.expired:
                raise BudgetExpired("deadline during setup")

            def capture(event, bank, incumbent):
                if incumbent:
                    trace.record(adapter.reconstruct(p, incumbent), "path_validated_incumbent")

            config = SolveConfig(
                time_limit_s=budget.remaining,
                alpha=max(100, 8 * len(p.partitions)),
                checkpoint_interval_s=max(0.4, min(2, seconds / 2)),
                selection_fraction=0.75,
                seed=seed,
                workers=1,
                generators=(PluginSpec(name="study_columns"),),
                selector=PluginSpec(name="study_master"),
            )
            result = Optimizer(registry).solve(p, config, full_budget=True, on_snapshot=capture)
            status = str(result.status)
            errors = list(result.errors)
            counts = result.bank_counts
            proof = result.proof_scope
            if result.selected:
                trace.record(adapter.reconstruct(p, result.selected), "path_final")
    except BudgetExpired:
        status = "TIME_LIMIT"
        model_built = time.monotonic() - started
    except Exception as exc:
        status = "ERROR"
        errors.append(f"{type(exc).__name__}: {exc}")
        model_built = time.monotonic() - started
    elapsed = time.monotonic() - started
    # The independently checked incumbent remains usable if a later solve expires.
    if trace.solution is not None:
        data.evaluate(trace.solution)
    return {
        "family": data.family,
        "instance": path.name,
        "method": method,
        "seed": seed,
        "budget_s": seconds,
        "elapsed_s": elapsed,
        "seed_elapsed_s": seed_done,
        "model_ready_s": model_built,
        "status": status,
        "proof_scope": proof,
        "objective": trace.best,
        "best_time_s": trace.events[-1]["seconds"] if trace.events else None,
        "trace": trace.events,
        "solution": trace.solution,
        "errors": errors,
        "bank_counts": counts,
        "advertising_profit_error_bound": (
            1.5 * data.n * max(data.values) / SURVIVAL_SCALE
            if method == "CP-SAT"
            else (data.m / (2 * SURVIVAL_SCALE) if method == "PATH" else 0)
        )
        if data.family == "advertising"
        else 0,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    paths = sorted(
        [
            *args.data_dir.glob("advertising_campaign/*.txt"),
            *args.data_dir.glob("aircraft_landing/*.txt"),
            *args.data_dir.glob("batch_scheduling/*.nfb"),
        ]
    )
    if args.only:
        paths = [p for p in paths if args.only in p.name]
    metadata = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "ortools": importlib.metadata.version("ortools"),
        "pathopt_sdk": importlib.metadata.version("pathopt-sdk"),
        "logical_cpus": os.cpu_count(),
        "workers_per_run": 1,
        "budget_s": args.seconds,
        "seeds": args.seeds,
        "timing": "sequential wall-clock from method setup, including common greedy seed, model construction, PATH admission/selection and validation; excludes file parse and process import",
        "scope": "public linked instance pilot; no Hexaly solver comparison; no test-directed tuning; alpha cap max(100,8*partitions) uncalibrated",
        "instances": [{"file": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths],
    }
    (args.output / "environment.json").write_text(json.dumps(metadata, indent=2))
    for path in paths:
        data = load(path)
        for seed in range(args.seeds):
            methods = ["CP-SAT", "SCIP", "Local search", "PATH"]
            methods = methods[seed % 4 :] + methods[: seed % 4]
            for method in methods:
                target = args.output / f"{path.stem}__{method}__seed{seed}.json"
                if target.exists():
                    continue
                result = run_one(data, path, method, args.seconds, seed)
                target.write_text(json.dumps(result, indent=2))
                print(
                    path.name,
                    seed,
                    method,
                    result["status"],
                    result["objective"],
                    round(result["elapsed_s"], 3),
                    result["errors"],
                    flush=True,
                )


if __name__ == "__main__":
    main()
