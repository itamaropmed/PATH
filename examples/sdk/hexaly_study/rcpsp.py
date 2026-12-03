"""Strict Patterson reader and a finite, independently checked RCPSP comparison."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import time
from dataclasses import dataclass
from pathlib import Path

from ortools.sat.python import cp_model

from pathopt import Activity, PluginSpec, ProjectModel
from pathopt.budget import Budget
from pathopt.errors import BudgetExpired
from pathopt.project import project_cp_model, serial_schedule

from .hexaly_backend import solve_hexaly
from .models import Trace


@dataclass
class ProjectData:
    project: ProjectModel
    family: str = "rcpsp"

    def evaluate(self, starts):
        return self.project.evaluate(starts)


def load_patterson(path):
    tokens = Path(path).read_text().split()
    try:
        values = [int(t) for t in tokens]
        cursor = 0

        def read():
            nonlocal cursor
            value = values[cursor]
            cursor += 1
            return value

        n, m = read(), read()
        if not 1 <= n <= 10000 or not 0 <= m <= 1000:
            raise ValueError("invalid dimensions")
        capacities = {str(r): read() for r in range(m)}
        activities = []
        edges = []
        for i in range(n):
            duration = read()
            demands = {str(r): read() for r in range(m)}
            count = read()
            if not 0 <= count <= n:
                raise ValueError("invalid successor count")
            for _ in range(count):
                j = read() - 1
                if not 0 <= j < n:
                    raise ValueError("invalid successor id")
                edges.append((str(i), str(j)))
            activities.append(Activity(id=str(i), duration=duration, demands=demands))
        if cursor != len(values):
            raise ValueError("unexpected trailing tokens")
        return ProjectModel(
            id=Path(path).stem, activities=tuple(activities), capacities=capacities, precedence=tuple(edges)
        )
    except (IndexError, ValueError) as exc:
        raise ValueError("invalid Patterson instance: " + str(exc)) from exc


class ProjectTrace(Trace):
    def __init__(self, data, started):
        super().__init__(data, started)
        self.bounds = []


def trial(path, method, seconds, workers, seed):
    project = load_patterson(path)
    data = ProjectData(project)
    started = time.monotonic()
    budget = Budget.seconds(seconds, workers)
    trace = ProjectTrace(data, started)
    proof = "none"
    proof_time = None
    bound = None
    errors = []
    status = "UNKNOWN"
    counts = {}
    diagnostics = {}
    try:
        common = serial_schedule(project, budget=budget)
        trace.record(common, "common_seed")
        if method == "CP-SAT":
            model, starts, _ = project_cp_model(project, budget, common)
            solver = cp_model.CpSolver()
            solver.parameters.num_search_workers = workers
            solver.parameters.random_seed = seed
            solver.parameters.max_time_in_seconds = budget.remaining

            class Callback(cp_model.CpSolverSolutionCallback):
                def on_solution_callback(self):
                    trace.record([self.value(t) for t in starts], "cpsat_validated_incumbent")
                    if budget.expired:
                        self.stop_search()

            solver.best_bound_callback = lambda value: trace.bounds.append(
                {"seconds": time.monotonic() - started, "bound": value, "scope": "global"}
            )
            code = solver.solve(model, Callback())
            status = solver.status_name(code)
            bound = solver.best_objective_bound
            if code in (cp_model.FEASIBLE, cp_model.OPTIMAL):
                trace.record([solver.value(t) for t in starts], "cpsat_final")
            if code == cp_model.OPTIMAL:
                proof = "global"
                proof_time = time.monotonic() - started
        elif method == "Hexaly":
            status, proof = solve_hexaly(data, budget, common, trace, seed)
            if proof == "global":
                proof_time = time.monotonic() - started
            if trace.bounds:
                bound = trace.bounds[-1]["bound"]
        elif method in {
            "PATH",
            "PATH async",
            "PATH native",
            "PATH native async",
            "PATH native adaptive",
            "PATH native portfolio",
            "PATH sequential",
        }:
            # The same independently checked seed is available to every method.
            # The internal model reconstructs this deterministic seed within its budget.
            generators = (
                None
                if method != "PATH sequential"
                else (PluginSpec(name="project_sgs"), PluginSpec(name="project_lns"))
            )

            def capture(elapsed, paths, report):
                selected = {p.partition: p.payload["start"] for p in paths}
                trace.record([selected[a.id] for a in project.activities], "path_validated_incumbent")

            result = project.solve(
                budget.remaining,
                workers=workers,
                seed=seed,
                generators=generators,
                on_incumbent=capture,
                continuous=method in {"PATH async", "PATH native async"},
                native="native" in method,
                native_adaptive=method == "PATH native adaptive",
                native_portfolio=method == "PATH native portfolio",
                initial=common if "native" in method else None,
            )
            errors = list(result.errors)
            counts = result.bank_counts
            diagnostics = result.diagnostics
            status = str(result.status)
            proof = result.proof_scope
            if result.selected:
                selected = {p.partition: p.payload["start"] for p in result.selected}
                trace.record([selected[a.id] for a in project.activities], "path_final")
        else:
            raise ValueError("unknown method")
    except BudgetExpired:
        status = "TIME_LIMIT"
    except Exception as exc:  # noqa: BLE001 - retain a failed trial and continue the campaign
        status = "ERROR"
        errors.append(type(exc).__name__ + ": " + str(exc))
    if trace.solution is not None:
        project.evaluate(trace.solution)
    return {
        "instance": path.name,
        "method": method,
        "seed": seed,
        "budget_s": seconds,
        "workers": workers,
        "elapsed_s": time.monotonic() - started,
        "objective": trace.best,
        "status": status,
        "trace": trace.events,
        "bound_trace": trace.bounds,
        "bound": bound,
        "proof_scope": proof,
        "proof_time_s": proof_time,
        "errors": errors,
        "solution": trace.solution,
        "bank_counts": counts,
        "diagnostics": diagnostics,
        "load_average": os.getloadavg(),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--instances", type=Path, nargs="+", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--methods", nargs="+", default=["PATH", "CP-SAT", "Hexaly"])
    a = p.parse_args()
    if (
        a.seconds <= 0
        or a.workers < 1
        or a.seeds < 1
        or not set(a.methods)
        <= {
            "PATH",
            "PATH async",
            "PATH native",
            "PATH native async",
            "PATH native adaptive",
            "PATH native portfolio",
            "PATH sequential",
            "CP-SAT",
            "Hexaly",
        }
    ):
        p.error("invalid budgets, seed count or methods")
    a.output.mkdir(parents=True, exist_ok=True)
    metadata = {
        "python": platform.python_version(),
        "host": platform.node(),
        "platform": platform.platform(),
        "ortools": importlib.metadata.version("ortools"),
        "hexaly": importlib.metadata.version("hexaly") if "Hexaly" in a.methods else None,
        "methods": a.methods,
        "seconds": a.seconds,
        "workers": a.workers,
        "seeds": a.seeds,
        "protocol": "same host, deterministic shared seed, equal worker ceilings, construction/validation/startup included; imports/input parsing excluded; rotated method order; cooperative deadline",
        "proof": "PATH current-bank optimality is not a global proof",
    }
    (a.output / "environment.json").write_text(json.dumps(metadata, indent=2))
    expected = len(a.instances) * a.seeds * len(a.methods)

    def progress(state):
        rows = [json.loads(f.read_text()) for f in a.output.glob("*__seed*.json")]
        tmp = a.output / "progress.tmp"
        tmp.write_text(
            json.dumps(
                {
                    "state": state,
                    "completed": len(rows),
                    "expected": expected,
                    "errors": [r["instance"] + ":" + str(r["errors"]) for r in rows if r["errors"]],
                },
                indent=2,
            )
        )
        tmp.replace(a.output / "progress.json")

    progress("running")
    for instance in a.instances:
        for seed in range(a.seeds):
            for method in a.methods[seed % len(a.methods) :] + a.methods[: seed % len(a.methods)]:
                target = a.output / f"{instance.stem}__{method}__seed{seed}.json"
                if target.exists():
                    continue
                row = trial(instance, method, a.seconds, a.workers, seed)
                tmp = target.with_suffix(".tmp")
                tmp.write_text(json.dumps(row, indent=2))
                tmp.replace(target)
                print(instance.name, method, seed, row["objective"], row["status"], row["errors"], flush=True)
                progress("running")
    from .report_rcpsp import write_report

    write_report(a.output)
    progress("complete")
    print("COMPLETE", flush=True)


if __name__ == "__main__":
    main()
