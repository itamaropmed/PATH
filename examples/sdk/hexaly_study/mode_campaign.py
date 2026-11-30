"""Finite five-family campaign. Errors, late incumbents and proof scopes are retained."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
import time
from dataclasses import dataclass
from pathlib import Path

from pathopt.budget import Budget
from pathopt.errors import BudgetExpired
from pathopt.mode_schedule import ModeAdapter, mode_cp_model
from pathopt.schedule_templates import READERS, parallel_cp_model, parallel_structure

from .hexaly_backend import solve_hexaly
from .models import Trace, solve_model


@dataclass
class Data:
    model: object
    template_id: str
    family: str = "mode_schedule"

    def evaluate(self, point):
        return self.model.evaluate(point)


class CampaignTrace(Trace):
    def __init__(self, data, started):
        super().__init__(data, started)
        self.bounds = []


def trial(template, path, method, seconds, workers, seed):
    data = Data(READERS[template](path), template)
    started = time.monotonic()
    budget = Budget.seconds(seconds, workers)
    trace = CampaignTrace(data, started)
    status, proof, errors, counts = "UNKNOWN", "none", [], {}
    try:
        common = data.model.construct(budget)
        if common is not None:
            trace.record(common, "common_seed")
        if method == "CP-SAT":
            if parallel_structure(data.model) is not None:
                model, _, decode = parallel_cp_model(data.model, budget, common)
            else:
                model, starts, modes, _ = mode_cp_model(data.model, budget, common)

                def decode(solver):
                    return [(solver.value(k), solver.value(t)) for k, t in zip(modes, starts)]

            solver, code, _ = solve_model(model, decode, budget, seed, trace)
            status = solver.status_name(code)
            if status == "OPTIMAL":
                proof = "global"
        elif method == "Hexaly":
            status, proof = solve_hexaly(data, budget, common, trace, seed)
        elif method == "PATH":
            adapter = ModeAdapter(data.model)

            def capture(elapsed, selected, report):
                trace.record(adapter.reconstruct(None, selected), "path_validated_incumbent")

            result = data.model.solve(
                budget.remaining,
                workers=workers,
                seed=seed,
                continuous=True,
                initial=common,
                on_incumbent=capture,
            )
            status, proof = str(result.status), result.proof_scope
            errors, counts = list(result.errors), result.bank_counts
            if result.selected:
                trace.record(adapter.reconstruct(None, result.selected), "path_final")
        else:
            raise ValueError("unknown method")
    except BudgetExpired:
        status = "TIME_LIMIT"
    except Exception as exc:  # noqa: BLE001 - retain failures as campaign evidence
        status = "ERROR"
        errors.append(type(exc).__name__ + ": " + str(exc))
    within = [e for e in trace.events if e["seconds"] <= seconds]
    return {
        "template": template,
        "instance": path.name,
        "method": method,
        "seed": seed,
        "workers": workers,
        "budget_s": seconds,
        "elapsed_s": time.monotonic() - started,
        "objective": trace.best,
        "objective_at_budget": within[-1]["objective"] if within else None,
        "status": status,
        "proof_scope": proof,
        "errors": errors,
        "trace": trace.events,
        "bank_counts": counts,
        "solution": trace.solution,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    config = json.loads(args.manifest.read_text())
    results = {
        "configuration": config,
        "python": platform.python_version(),
        "versions": {p: importlib.metadata.version(p) for p in ("ortools", "hexaly")},
        "trials": [],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    methods = ["PATH", "CP-SAT", "Hexaly"]
    for case in config["cases"]:
        for seed in config["seeds"]:
            for method in methods[seed % 3 :] + methods[: seed % 3]:
                row = trial(
                    case["template"], Path(case["path"]), method, config["seconds"], config["workers"], seed
                )
                results["trials"].append(row)
                temporary = args.output.with_suffix(".tmp")
                temporary.write_text(json.dumps(results, indent=2))
                temporary.replace(args.output)
                print(
                    row["template"],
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
