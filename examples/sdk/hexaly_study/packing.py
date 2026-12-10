"""Matched, validated packing comparisons; original data files remain outside Git."""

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

from pathopt import PackingModel
from pathopt.budget import Budget
from pathopt.errors import BudgetExpired, UnsupportedFeature
from pathopt.packing import packing_cp_model, packing_assignment_model

from .hexaly_backend import solve_hexaly, license_token
from .models import Trace


def load_packing(path, family):
    if family in ("bppc", "cbpp"):
        from pathopt.packing_templates import read_packing_instance

        return read_packing_instance(path, family).to_model()
    values = [int(t) for t in Path(path).read_text().split()]
    if family == "bpp":
        n, capacity, *items = values
        if len(items) != n:
            raise ValueError("invalid BPP item count")
        return PackingModel(id=Path(path).stem, sizes=tuple((x,) for x in items), capacities=(capacity,))
    if family != "vbp":
        raise ValueError("unsupported packing dataset")
    d = values[0]
    if not 1 <= d <= 1000 or len(values) < d + 2:
        raise ValueError("invalid VBP dimensions")
    capacities = tuple(values[1 : 1 + d])
    n = values[d + 1]
    body = values[d + 2 :]
    if n < 1 or len(body) not in (n * d, n * d + 1):
        raise ValueError("invalid VBP item count")
    return PackingModel(
        id=Path(path).stem,
        capacities=capacities,
        sizes=tuple(tuple(body[i * d : (i + 1) * d]) for i in range(n)),
    )


@dataclass
class PackingData:
    packing: PackingModel
    upper: int
    family: str = "packing"
    original: object = None

    def evaluate(self, bins):
        value = self.packing.evaluate(bins)
        if self.original is not None and self.original.evaluate(bins) != value:
            raise ValueError("original packing rules disagree with backend encoding")
        return value


def trial(path, family, method, seconds, workers, seed):
    queued = time.monotonic()
    with license_token(Budget.seconds(120, workers)):
        waited = time.monotonic() - queued
        result = _trial(path, family, method, seconds, workers, seed)
    result["license_wait_s"] = waited
    return result


def _trial(path, family, method, seconds, workers, seed):
    original = None
    if family in ("bppc", "cbpp"):
        from pathopt.packing_templates import read_packing_instance

        original = read_packing_instance(path, family)
    packing = load_packing(path, family)
    started = time.monotonic()
    budget = Budget.seconds(seconds, workers)
    trace = Trace(PackingData(packing, 0, original=original), started)
    status, proof, bound = "UNKNOWN", "none", packing.lower_bound()
    errors, diagnostics, counts = [], {}, {}
    proof_time = None
    try:
        common = packing.first_fit(
            priorities=[-w for w in original.weights] if original is not None else None,
            budget=budget,
        )
        trace.data.upper = len(common)
        trace.record(common, "common_seed")
        if method == "Hexaly":
            status, proof = solve_hexaly(trace.data, budget, common, trace, seed)
        elif method in {"CP-SAT", "CP-SAT assignment"}:
            matrix = method == "CP-SAT assignment"
            builder = packing_assignment_model if matrix else packing_cp_model
            model, assignments, used = builder(packing, len(common), budget, common)
            solver = cp_model.CpSolver()
            solver.parameters.num_search_workers = workers
            solver.parameters.random_seed = seed
            solver.parameters.max_time_in_seconds = budget.remaining

            def decode(s):
                bins = [[] for _ in common]
                for i, variable in enumerate(assignments):
                    chosen = (
                        next(b for b, x in enumerate(variable) if s.value(x)) if matrix else s.value(variable)
                    )
                    bins[chosen].append(i)
                if packing.evaluate(bins) != s.value(used):
                    raise ValueError("CP objective disagrees with independent validation")
                return bins

            class Callback(cp_model.CpSolverSolutionCallback):
                def on_solution_callback(self):
                    trace.record(decode(self), "cpsat_incumbent")
                    if budget.expired:
                        self.stop_search()

            code = solver.solve(model, Callback())
            status = solver.status_name(code)
            if code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                trace.record(decode(solver), "cpsat_final")
            bound = solver.best_objective_bound
            if code == cp_model.OPTIMAL:
                proof = "global"
        elif method in {"PATH", "PATH async", "PATH native", "PATH native async"}:

            def capture(elapsed, selected, report):
                bins = [p.payload["items"] for p in selected]
                trace.record(bins, "path_validated_incumbent")

            result = (original if original is not None else packing).solve(
                budget.remaining,
                workers=workers,
                seed=seed,
                continuous=method in {"PATH async", "PATH native async"},
                native=method in {"PATH native", "PATH native async"},
                initial=common,
                on_incumbent=capture,
            )
            status, proof = str(result.status), result.proof_scope
            diagnostics, counts, errors = result.diagnostics, result.bank_counts, list(result.errors)
            if result.selected:
                trace.record([p.payload["items"] for p in result.selected], "path_final")
            if proof == "global" and not errors:
                bound = trace.best
        else:
            raise ValueError("unsupported solver")
        if not errors and trace.best == packing.lower_bound():
            proof = "global_analytic_bound"
        if proof in {"global", "global_analytic_bound"}:
            proof_time = time.monotonic() - started
    except UnsupportedFeature as exc:
        status = "UNSUPPORTED"
        errors.append(type(exc).__name__ + ": " + str(exc))
    except BudgetExpired:
        status = "TIME_LIMIT"
    except Exception as exc:
        status = "ERROR"
        errors.append(type(exc).__name__ + ": " + str(exc))
    if trace.solution is not None:
        trace.data.evaluate(trace.solution)
    within_budget = [event for event in trace.events if event["seconds"] <= seconds]
    return dict(
        objective_at_budget=min((event["objective"] for event in within_budget), default=None),
        overrun_s=max(0, time.monotonic() - started - seconds),
        instance=path.name,
        family=family,
        formulation=("boolean_assignment" if method == "CP-SAT assignment" else "interval_cumulative")
        if method.startswith("CP-SAT")
        else None,
        method=method,
        seed=seed,
        budget_s=seconds,
        workers=workers,
        elapsed_s=time.monotonic() - started,
        objective=trace.best,
        status=status,
        proof_scope=proof,
        bound=bound,
        proof_time_s=proof_time,
        trace=trace.events,
        solution=trace.solution,
        errors=errors,
        diagnostics=diagnostics,
        bank_counts=counts,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        load_average=os.getloadavg(),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--methods", nargs="+", default=["PATH", "CP-SAT", "Hexaly"])
    args = parser.parse_args()
    if (
        args.seconds <= 0
        or args.workers < 1
        or args.seeds < 1
        or not set(args.methods)
        <= {"PATH", "PATH async", "PATH native", "PATH native async", "CP-SAT", "CP-SAT assignment", "Hexaly"}
    ):
        parser.error("invalid solver or budget")
    manifest = json.loads(args.manifest.read_text())
    args.output.mkdir(parents=True, exist_ok=False)
    expected = len(manifest["instances"]) * args.seeds * len(args.methods)
    metadata = dict(
        python=platform.python_version(),
        host=platform.node(),
        ortools=importlib.metadata.version("ortools"),
        hexaly=importlib.metadata.version("hexaly") if "Hexaly" in args.methods else None,
        seconds=args.seconds,
        workers=args.workers,
        seeds=args.seeds,
        methods=args.methods,
        manifest=manifest,
        protocol="rotated solver order; same deterministic FFD seed; construction, initialization and validation charged; loading/imports excluded; shared host, equal worker ceilings; missed targets retained",
    )
    (args.output / "environment.json").write_text(json.dumps(metadata, indent=2))
    rows = []

    def progress(state):
        temp = args.output / "progress.tmp"
        temp.write_text(
            json.dumps(
                dict(
                    state=state,
                    expected=expected,
                    completed=len(rows),
                    errors=[r["instance"] + ":" + str(r["errors"]) for r in rows if r["errors"]],
                ),
                indent=2,
            )
        )
        temp.replace(args.output / "progress.json")

    progress("running")
    for entry in manifest["instances"]:
        path = args.manifest.parent / entry["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError("dataset differs from frozen manifest")
        for seed in range(args.seeds):
            methods = args.methods[seed % len(args.methods) :] + args.methods[: seed % len(args.methods)]
            for method in methods:
                result = trial(path, entry["family"], method, args.seconds, args.workers, seed)
                name = entry["id"] + "__" + method.replace(" ", "_") + "__seed" + str(seed) + ".json"
                (args.output / name).write_text(json.dumps(result, indent=2))
                rows.append(result)
                progress("running")
    progress("complete")


if __name__ == "__main__":
    main()
