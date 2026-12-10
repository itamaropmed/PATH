"""Original weighted Max-Cut comparisons; all observations use the independent SDK evaluator."""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

from ortools.sat.python import cp_model
from pathopt import read_maxcut
from pathopt.budget import Budget
from .hexaly_backend import solve_hexaly


@dataclass
class Data:
    graph: object
    family: str = "maxcut"

    def evaluate(self, sides):
        return self.graph.evaluate(sides)


class Trace:
    def __init__(self, data, started):
        self.data, self.started = data, started
        self.events = []
        self.best = None
        self.solution = None
        self.solver_statistics = {}

    def record(self, point, source):
        point = [int(v) for v in point]
        value = self.data.evaluate(point)
        if self.best is None or value > self.best:
            self.best, self.solution = value, point
            self.events.append(
                {"seconds": time.monotonic() - self.started, "objective": value, "source": source}
            )


def trial(path, method, seconds, workers, seed):
    graph = read_maxcut(path)
    started = time.monotonic()
    budget = Budget.seconds(seconds, workers)
    data = Data(graph)
    trace = Trace(data, started)
    common = [0] * graph.vertices
    trace.record(common, "common_seed")
    status, proof, errors, diagnostics = "UNKNOWN", "none", [], {}
    try:
        if method in ("PATH", "PATH burst"):

            def observe(elapsed, paths, report):
                sides = [p.payload["side"] for p in sorted(paths, key=lambda p: int(p.partition))]
                trace.record(sides, "path_validated_incumbent")

            result = graph.solve(
                budget.remaining,
                workers=workers,
                seed=seed,
                initial=common,
                on_incumbent=observe,
                warmup_seconds=0.15 if method == "PATH burst" else None,
            )
            status, proof, errors, diagnostics = (
                str(result.status),
                result.proof_scope,
                list(result.errors),
                result.diagnostics,
            )
        elif method == "CP-SAT":
            m = cp_model.CpModel()
            sides = [m.new_bool_var(f"s{i}") for i in range(graph.vertices)]
            terms = []
            for a, b, w in graph.edges:
                budget.check()
                edge = m.new_bool_var("cross")
                m.add(sides[a] != sides[b]).only_enforce_if(edge)
                m.add(sides[a] == sides[b]).only_enforce_if(edge.Not())
                terms.append(w * edge)
            m.add(sides[0] == 0)
            m.maximize(sum(terms))
            for s in sides:
                m.add_hint(s, 0)

            class Observer(cp_model.CpSolverSolutionCallback):
                def on_solution_callback(self):
                    trace.record([self.value(s) for s in sides], "cp_sat_incumbent")

            solver = cp_model.CpSolver()
            solver.parameters.max_time_in_seconds = budget.remaining
            solver.parameters.num_search_workers = workers
            solver.parameters.random_seed = seed
            code = solver.solve(m, Observer())
            status = solver.status_name(code)
            if code in (cp_model.FEASIBLE, cp_model.OPTIMAL):
                trace.record([solver.value(s) for s in sides], "cp_sat_final")
            if code == cp_model.OPTIMAL:
                proof = "global"
        elif method == "Hexaly":
            status, proof = solve_hexaly(data, budget, common, trace, seed)
        else:
            raise ValueError("unknown method")
    except Exception as exc:
        status = "ERROR"
        errors.append(type(exc).__name__ + ": " + str(exc))
    within = [e for e in trace.events if e["seconds"] <= seconds]
    return {
        "template": "max-cut-problem",
        "instance": Path(path).name,
        "method": method,
        "seed": seed,
        "workers": workers,
        "budget_s": seconds,
        "direction": "maximize",
        "status": status,
        "proof_scope": proof,
        "errors": errors,
        "objective_at_budget": within[-1]["objective"] if within else None,
        "trace": trace.events,
        "elapsed_s": time.monotonic() - started,
        "diagnostics": diagnostics,
        "solver_statistics": trace.solver_statistics,
        "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("manifest", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    config = json.loads(args.manifest.read_text())
    result = {"configuration": config, "trials": []}
    for path in config["paths"]:
        for seed in config["seeds"]:
            methods = ["PATH", "CP-SAT", "Hexaly"]
            k = seed % 3
            for method in methods[k:] + methods[:k]:
                row = trial(path, method, config["seconds"], config["workers"], seed)
                result["trials"].append(row)
                temp = args.output.with_suffix(".tmp")
                temp.write_text(json.dumps(result, indent=2))
                temp.replace(args.output)
                print(
                    row["instance"],
                    method,
                    seed,
                    row["objective_at_budget"],
                    row["status"],
                    row["errors"],
                    flush=True,
                )


if __name__ == "__main__":
    main()
