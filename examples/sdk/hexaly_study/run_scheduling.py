"""Three-family anytime scheduling study. Independent validation precedes each observation."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import time
from pathlib import Path

from ortools.sat.python import cp_model

from pathopt import Optimizer, PluginSpec, SolveConfig, default_registry
from pathopt.budget import Budget
from pathopt.errors import BudgetExpired

from .data import load
from .hexaly_backend import solve_hexaly
from .models import Trace, aircraft_model, batch_full_model, greedy
from .path_models import problem_for
from .scheduling import (
    AdaptiveAircraftLNSGenerator,
    AdaptiveJobLNSGenerator,
    AircraftLNSGenerator,
    BatchGenerator,
    BatchLNSGenerator,
    CoordinatedGenerator,
    JobCPGenerator,
    greedy_jobshop,
    job_problem,
    jobshop_model,
    load_jobshop,
    strengthened_aircraft,
)


class Recorder(Trace):
    def __init__(self, data, started):
        super().__init__(data, started)
        self.bounds = []


def trial(path, method, seconds, workers, seed, *, data_family=None):
    d = load_jobshop(path) if path.suffix == ".json" else load(path, family=data_family)
    started = time.monotonic()
    budget = Budget.seconds(seconds, workers)
    trace = Recorder(d, started)
    proof = "none"
    bound = None
    proof_time = None
    errors = []
    counts = {}
    status = "UNKNOWN"
    common = greedy_jobshop(d) if d.family == "jobshop" else greedy(d)
    if common is not None:
        trace.record(common, "common_seed")
    try:
        if method.startswith("CP-SAT"):
            builder = (
                jobshop_model
                if d.family == "jobshop"
                else batch_full_model
                if d.family == "batch"
                else strengthened_aircraft
                if method == "CP-SAT strengthened"
                else aircraft_model
            )
            model, decode, scale = builder(d, budget, common)
            budget.check()
            if model.validate():
                raise ValueError(model.validate())
            solver = cp_model.CpSolver()
            solver.parameters.max_time_in_seconds = budget.remaining
            solver.parameters.num_search_workers = workers
            solver.parameters.random_seed = seed

            class Callback(cp_model.CpSolverSolutionCallback):
                def on_solution_callback(self):
                    trace.record(decode(self), "cpsat_validated_incumbent")
                    if budget.expired:
                        self.stop_search()

            solver.best_bound_callback = lambda value: trace.bounds.append(
                {"seconds": time.monotonic() - started, "bound": value / scale, "scope": "global"}
            )
            code = solver.solve(model, Callback())
            status = solver.status_name(code)
            if code in (cp_model.FEASIBLE, cp_model.OPTIMAL):
                trace.record(decode(solver), "cpsat_final")
            if code == cp_model.OPTIMAL:
                proof = "global"
                proof_time = time.monotonic() - started
            bound = solver.best_objective_bound / scale
        elif method == "Hexaly":
            status, proof = solve_hexaly(d, budget, common, trace, seed)
            if proof == "global":
                proof_time = time.monotonic() - started
            if trace.bounds:
                bound = trace.bounds[-1]["bound"]
        else:
            registry = default_registry()
            identity = hashlib.sha256(path.read_bytes()).hexdigest()
            if d.family == "jobshop":
                problem, adapter = job_problem(d, common, registry, identity)
            else:
                problem, adapter = problem_for(d, common, registry, identity)
            generator = "study_columns"
            if method in ("PATH", "PATH adaptive"):
                if d.family == "aircraft":
                    registry.register("generator", "coordinated_columns", CoordinatedGenerator)
                    generator = "coordinated_columns"
                elif d.family == "batch":
                    registry.register("generator", "coordinated_columns", BatchGenerator)
                    generator = "coordinated_columns"

            generators = (PluginSpec(name=generator),)
            if d.family == "aircraft" and method in ("PATH", "PATH adaptive"):
                registry.register(
                    "generator",
                    "aircraft_cp_lns",
                    AdaptiveAircraftLNSGenerator if method == "PATH adaptive" else AircraftLNSGenerator,
                )
                generators = (PluginSpec(name=generator), PluginSpec(name="aircraft_cp_lns"))
            if d.family == "jobshop" and method in ("PATH", "PATH adaptive"):
                registry.register(
                    "generator",
                    "job_cp_lns",
                    AdaptiveJobLNSGenerator if method == "PATH adaptive" else JobCPGenerator,
                )
                generators = (PluginSpec(name="job_cp_lns"), PluginSpec(name=generator))

            if d.family == "batch" and method == "PATH adaptive":
                registry.register("generator", "batch_cp_lns", BatchLNSGenerator)
                generators = (PluginSpec(name="batch_cp_lns"), PluginSpec(name=generator))

            def capture(elapsed, selected, report):
                trace.record(adapter.reconstruct(problem, selected), "path_independently_validated_incumbent")

            config = SolveConfig(
                time_limit_s=budget.remaining,
                alpha=max(100, 8 * len(problem.partitions)),
                workers=workers,
                seed=seed,
                checkpoint_interval_s=(
                    min(8, max(0.25, seconds / 3))
                    if method == "PATH adaptive"
                    else min(2, max(0.25, seconds / 10))
                ),
                selection_fraction=(
                    0.15 if method == "PATH adaptive" else 0.35 if method == "PATH" else 0.75
                ),
                generators=generators,
                selector=PluginSpec(name="study_master"),
            )
            result = Optimizer(registry).solve(problem, config, full_budget=True, on_incumbent=capture)
            status = str(result.status)
            errors = list(result.errors)
            counts = result.bank_counts
            proof = result.proof_scope
            if result.selected:
                trace.record(adapter.reconstruct(problem, result.selected), "path_final")
    except BudgetExpired:
        status = "TIME_LIMIT"
    except Exception as e:  # noqa: BLE001 - record a failed trial without losing the campaign
        status = "ERROR"
        errors.append(type(e).__name__ + ": " + str(e))
    if trace.solution is not None:
        d.evaluate(trace.solution)
    return {
        "instance": path.name,
        "family": d.family,
        "method": method,
        "seed": seed,
        "budget_s": seconds,
        "workers": workers,
        "elapsed_s": time.monotonic() - started,
        "status": status,
        "objective": trace.best,
        "trace": trace.events,
        "bound_trace": trace.bounds,
        "bound": bound,
        "proof_scope": proof,
        "proof_time_s": proof_time,
        "solution": trace.solution,
        "errors": errors,
        "bank_counts": counts,
        "instance_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "common_seed_objective": d.evaluate(common) if common is not None else None,
        "load_average": os.getloadavg() if hasattr(os, "getloadavg") else None,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--instances", type=Path, nargs="+", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--methods", nargs="+", default=["PATH", "CP-SAT strengthened", "Hexaly"])
    a = p.parse_args()
    supported = {"PATH", "PATH adaptive", "CP-SAT strengthened", "CP-SAT", "Hexaly"}
    if any(method not in supported for method in a.methods):
        p.error("unsupported benchmark method")
    if a.seconds <= 0 or a.seeds <= 0 or a.workers <= 0:
        p.error("seconds, seeds and workers must be positive")
    a.output.mkdir(parents=True, exist_ok=True)
    metadata = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "ortools": importlib.metadata.version("ortools"),
        "hexaly": importlib.metadata.version("hexaly") if "Hexaly" in a.methods else None,
        "methods": a.methods,
        "budget_s": a.seconds,
        "seeds": a.seeds,
        "workers": a.workers,
        "instance_hashes": {x.name: hashlib.sha256(x.read_bytes()).hexdigest() for x in a.instances},
        "comparison": "same host, common seed, equal worker ceiling, construction+validation included; imports and input parsing excluded",
        "limits": "cooperative wall clock, report observed timings and overruns; PATH restricted-bank proofs are not global proofs; no universal-best CP formulation claim",
    }
    (a.output / "environment.json").write_text(json.dumps(metadata, indent=2))
    for path in a.instances:
        for seed in range(a.seeds):
            methods = a.methods[seed % len(a.methods) :] + a.methods[: seed % len(a.methods)]
            for method in methods:
                target = a.output / f"{path.stem}__{method}__seed{seed}.json"
                if target.exists():
                    continue
                r = trial(path, method, a.seconds, a.workers, seed)
                temporary = target.with_suffix(".tmp")
                temporary.write_text(json.dumps(r, indent=2))
                temporary.replace(target)
                print(
                    path.name,
                    method,
                    seed,
                    r["objective"],
                    r["status"],
                    r["proof_scope"],
                    r["errors"],
                    flush=True,
                )
    print("COMPLETE", flush=True)


if __name__ == "__main__":
    main()
