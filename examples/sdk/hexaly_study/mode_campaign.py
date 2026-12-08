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

from pathopt import PluginSpec
from pathopt.budget import Budget
from pathopt.errors import BudgetExpired
from pathopt.flow_search import flow_structure
from pathopt.mode_schedule import ModeAdapter, mode_cp_model
from pathopt.schedule_templates import READERS, parallel_cp_model, parallel_structure

from .hexaly_backend import _solve_hexaly, license_token
from .models import Trace, solve_model


@dataclass
class Data:
    model: object
    template_id: str
    family: str = "mode_schedule"
    structured_disjunctive: bool = False

    def evaluate(self, point):
        return self.model.evaluate(point)


class CampaignTrace(Trace):
    def __init__(self, data, started):
        super().__init__(data, started)
        self.bounds = []
        self.solver_statistics = {}
        self.observed_incumbents = []
        self._previous = None
        self._structure = flow_structure(data.model)

    def record(self, solution, source):
        count = len(self.events)
        super().record(solution, source)
        if len(self.events) == count:
            return
        previous = self._previous
        points = tuple(tuple(point) for point in solution)
        sample = dict(self.events[-1])
        sample["mode_changes"] = sum(a[0] != b[0] for a, b in zip(previous, points)) if previous else None
        sample["start_changes"] = sum(a[1] != b[1] for a, b in zip(previous, points)) if previous else None
        if self._structure is not None and all(row[0] > 0 for row in self._structure[1]):
            indices = self._structure[0]
            order = sorted(range(len(indices)), key=lambda j: points[indices[j][0]][1])
            sample["order"] = order
            if self.observed_incumbents:
                from .trajectory import kendall_distance

                distance = kendall_distance(self.observed_incumbents[-1]["order"], order)
                sample["order_distance"] = distance
                sample["normalized_order_distance"] = distance / max(1, len(order) * (len(order) - 1) / 2)
        self.observed_incumbents.append(sample)
        if len(self.observed_incumbents) > 64:
            self.observed_incumbents.pop(1)
        self._previous = points


def trial(template, path, method, seconds, workers, seed):
    queued = time.monotonic()
    with license_token(Budget.seconds(120, workers)):
        waited = time.monotonic() - queued
        result = _trial(template, path, method, seconds, workers, seed)
    result["license_wait_s"] = waited
    return result


def _trial(template, path, method, seconds, workers, seed):
    data = Data(READERS[template](path), template)
    started = time.monotonic()
    budget = Budget.seconds(seconds, workers)
    trace = CampaignTrace(data, started)
    status, proof, errors, counts = "UNKNOWN", "none", [], {}
    returned_feasible, diagnostics = False, {}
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

            solver, code, solution = solve_model(model, decode, budget, seed, trace)
            returned_feasible = solution is not None
            status = solver.status_name(code)
            if status == "OPTIMAL":
                proof = "global"
        elif method in ("Hexaly", "Hexaly structured"):
            data.structured_disjunctive = method == "Hexaly structured"
            status, proof = _solve_hexaly(data, budget, common, trace, seed)
            returned_feasible = status in ("FEASIBLE", "OPTIMAL")
        elif method in (
            "PATH",
            "PATH native",
            "PATH novelty",
            "PATH feedback",
            "PATH efficiency",
            "PATH adaptive",
            "PATH movable times",
            "PATH critical",
            "PATH ordered",
            "PATH jobshop native",
            "PATH jobshop blocks",
            "PATH jobshop blocks full budget",
            "PATH jobshop blocks checkpointed",
            "PATH cooperative",
            "PATH cooperative strict",
            "PATH cooperative CP-only",
        ):
            adapter = ModeAdapter(data.model)

            def capture(elapsed, selected, report):
                trace.record(adapter.reconstruct(None, selected), "path_validated_incumbent")

            options = {}
            if method in (
                "PATH jobshop native",
                "PATH jobshop blocks",
                "PATH jobshop blocks full budget",
                "PATH jobshop blocks checkpointed",
            ):
                options["generators"] = (
                    PluginSpec(
                        name="mode_schedule_jobshop_native",
                        parameters={
                            "policy": "critical_blocks"
                            if method
                            in (
                                "PATH jobshop blocks",
                                "PATH jobshop blocks full budget",
                                "PATH jobshop blocks checkpointed",
                            )
                            else "adjacent"
                        },
                    ),
                )
            if method in ("PATH cooperative", "PATH cooperative strict", "PATH cooperative CP-only"):
                options["generators"] = (
                    PluginSpec(
                        name="mode_schedule_jobshop_cooperative",
                        parameters={
                            "native_fraction": 0 if method == "PATH cooperative CP-only" else 0.2,
                            "strict_improvement": method == "PATH cooperative strict",
                        },
                    ),
                )
            if method == "PATH jobshop blocks full budget":
                options["stop_when_proven"] = False
            if method in ("PATH adaptive", "PATH movable times", "PATH critical", "PATH ordered"):
                options["generators"] = (
                    PluginSpec(name="mode_schedule_construct"),
                    PluginSpec(
                        name="mode_schedule_cp",
                        parameters={
                            "adaptive": True,
                            "fix_starts": method not in ("PATH movable times", "PATH ordered"),
                            "fix_order": method == "PATH ordered",
                            "neighborhood": "critical"
                            if method in ("PATH critical", "PATH ordered")
                            else "random",
                        },
                    ),
                )
            if method in ("PATH novelty", "PATH feedback", "PATH efficiency"):
                strategies = (
                    [{"name": "mode_schedule_flow_native"}, {"name": "mode_schedule_cp"}]
                    if flow_structure(data.model) is not None
                    else [{"name": "mode_schedule_construct"}, {"name": "mode_schedule_cp"}]
                )
                options["generators"] = (
                    PluginSpec(
                        name="portfolio",
                        parameters={
                            "reward_mode": {
                                "PATH feedback": "incumbent",
                                "PATH efficiency": "improvement_rate",
                            }.get(method, "novelty"),
                            **({"phase_scales": [100.0]} if method == "PATH efficiency" else {}),
                            "strategies": strategies,
                        },
                    ),
                )
            result = data.model.solve(
                budget.remaining,
                workers=workers,
                seed=seed,
                continuous=method
                not in (
                    "PATH jobshop blocks checkpointed",
                    "PATH cooperative",
                    "PATH cooperative strict",
                    "PATH cooperative CP-only",
                ),
                initial=common,
                on_incumbent=capture,
                native_flow=method == "PATH native",
                **options,
            )
            status, proof = str(result.status), result.proof_scope
            errors, counts = list(result.errors), result.bank_counts
            returned_feasible, diagnostics = result.solution is not None, result.diagnostics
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
        "proof_time_s": time.monotonic() - started if proof == "global" else None,
        "errors": errors,
        "trace": trace.events,
        "observed_incumbents": trace.observed_incumbents,
        "solver_statistics": trace.solver_statistics,
        "bank_counts": counts,
        "solver_returned_feasible": returned_feasible,
        "diagnostics": diagnostics,
        "incumbent_source_at_budget": within[-1]["source"] if within else None,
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
    methods = config.get("methods", ["PATH", "CP-SAT", "Hexaly"])
    if (
        not methods
        or len(set(methods)) != len(methods)
        or not set(methods)
        <= {
            "PATH",
            "PATH native",
            "PATH novelty",
            "PATH feedback",
            "PATH efficiency",
            "PATH adaptive",
            "PATH movable times",
            "PATH critical",
            "PATH ordered",
            "PATH jobshop native",
            "PATH jobshop blocks",
            "PATH jobshop blocks full budget",
            "PATH jobshop blocks checkpointed",
            "PATH cooperative",
            "PATH cooperative strict",
            "PATH cooperative CP-only",
            "CP-SAT",
            "Hexaly",
            "Hexaly structured",
        }
    ):
        raise ValueError("invalid comparison methods")
    for case in config["cases"]:
        for seed in config["seeds"]:
            for method in methods[seed % len(methods) :] + methods[: seed % len(methods)]:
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
