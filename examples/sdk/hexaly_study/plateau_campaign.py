"""Separate licensed stop/repair/restart experiment; never a PATH dependency.

Run with a JSON manifest (cases/template/path, seeds, seconds, workers,
initial_seconds, repair_seconds, minimum_seconds, stall_seconds).
The restart is a new optimizer, not a claim to preserve opaque search state.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import time
from pathlib import Path

from pathopt import PluginSpec
from pathopt.budget import Budget
from pathopt.errors import BudgetExpired
from pathopt.mode_schedule import ModeAdapter, mode_cp_model
from pathopt.schedule_templates import READERS

from .hexaly_backend import _solve_hexaly, license_token
from .mode_campaign import CampaignTrace, Data
from .models import solve_model


class Plateau:
    def __init__(self, started, minimum, stall):
        if minimum <= 0 or stall <= 0:
            raise ValueError("positive plateau durations required")
        self.started, self.minimum, self.stall = started, minimum, stall
        self.triggered = None

    def __call__(self, trace, now):
        last = trace.events[-1]["seconds"] if trace.events else None
        elapsed = now - self.started
        if last is not None and elapsed >= self.minimum and elapsed - last >= self.stall:
            self.triggered = elapsed
            return True
        return False


def independent_repair(data, initial, budget, trace, seed, method):
    adapter = ModeAdapter(data.model)
    if method == "cp":
        model, starts, modes, _ = mode_cp_model(data.model, budget, initial)

        def decode(solver):
            return [(solver.value(m), solver.value(s)) for m, s in zip(modes, starts)]

        return solve_model(model, decode, budget, seed, trace)
    result = data.model.solve(
        budget.remaining,
        workers=budget.workers,
        seed=seed,
        continuous=True,
        initial=initial,
        generators=(
            PluginSpec(name="mode_schedule_construct"),
            PluginSpec(name="mode_schedule_cp", parameters={"adaptive": True, "neighborhood": "critical"}),
        ),
        on_incumbent=lambda _, paths, report: trace.record(adapter.reconstruct(None, paths), "path_repair"),
    )
    if result.errors:
        raise RuntimeError(str(result.errors))
    if result.selected:
        trace.record(adapter.reconstruct(None, result.selected), "path_repair_final")
    return result


def trial(case, config, seed, arm):
    # License queue wait is reported separately, before this trial's timed interval.
    wait_started = time.monotonic()
    with license_token(Budget.seconds(120, config["workers"])):
        waited = time.monotonic() - wait_started
        started = time.monotonic()
        budget = Budget.seconds(config["seconds"], config["workers"])
        path = Path(case["path"])
        data = Data(
            READERS[case["template"]](path),
            case["template"],
            structured_disjunctive=config.get("structured", False),
        )
        trace = CampaignTrace(data, started)
        stages, errors = [], []
        status, proof = "UNKNOWN", "none"
        policy = Plateau(started, config["minimum_seconds"], config["stall_seconds"])
        try:
            initial = data.model.construct(budget)
            if initial is not None:
                trace.record(initial, "common_seed")
            if arm == "uninterrupted":
                status, proof = _solve_hexaly(data, budget, initial, trace, seed)
            else:
                status, proof = _solve_hexaly(
                    data, budget.child(config["initial_seconds"]), initial, trace, seed, policy
                )
                stages.append(
                    {
                        "stage": "prefix",
                        "end_s": time.monotonic() - started,
                        "objective": trace.best,
                        "trigger_s": policy.triggered,
                        "proof_scope": proof,
                        "solver_statistics": dict(trace.solver_statistics),
                    }
                )
                # A timed-out prefix with no stagnation evidence is not an intervention.
                if policy.triggered is not None and proof != "global" and trace.solution is not None:
                    if arm in ("path", "cp"):
                        independent_repair(
                            data, trace.solution, budget.child(config["repair_seconds"]), trace, seed, arm
                        )
                        stages.append(
                            {
                                "stage": arm + "_repair",
                                "end_s": time.monotonic() - started,
                                "objective": trace.best,
                            }
                        )
                    handoff = trace.best
                    budget.check()
                    status, proof = _solve_hexaly(data, budget, trace.solution, trace, seed)
                    scored = [e["objective"] for e in trace.events if e["seconds"] <= config["seconds"]]
                    stages.append(
                        {
                            "stage": "restart",
                            "end_s": time.monotonic() - started,
                            "handoff_objective": handoff,
                            "objective": trace.best,
                            "post_restart_improvement": bool(scored and scored[-1] < handoff),
                            "solver_statistics": dict(trace.solver_statistics),
                        }
                    )
        except BudgetExpired:
            status = "TIME_LIMIT"
        except Exception as exc:  # noqa: BLE001 - failed trials are evidence
            errors.append(type(exc).__name__ + ": " + str(exc))
            status = "ERROR"
        within = [e for e in trace.events if e["seconds"] <= config["seconds"]]
        return dict(  # noqa: C408
            instance=path.name,
            template=case["template"],
            seed=seed,
            arm=arm,
            budget_s=config["seconds"],
            workers=config["workers"],
            elapsed_s=time.monotonic() - started,
            license_wait_s=waited,
            load=os.getloadavg() if hasattr(os, "getloadavg") else None,
            objective_at_budget=within[-1]["objective"] if within else None,
            status=status,
            proof_scope=proof,
            trigger_s=policy.triggered,
            intervention_applied=any(s["stage"] in ("path_repair", "cp_repair", "restart") for s in stages),
            no_trigger=arm != "uninterrupted" and policy.triggered is None,
            stages=stages,
            trace=trace.events,
            errors=errors,
            solution=trace.solution,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    config = json.loads(args.manifest.read_text())
    required = ("seconds", "workers", "initial_seconds", "repair_seconds", "minimum_seconds", "stall_seconds")
    if any(
        type(config[k]) not in (int, float) or not math.isfinite(config[k]) or config[k] <= 0
        for k in required
    ):
        raise ValueError("positive budgets required")
    if (
        type(config["workers"]) is not int
        or config["initial_seconds"] + config["repair_seconds"] >= config["seconds"]
    ):
        raise ValueError("integer workers and time for restart required")
    if not config["seeds"] or any(type(s) is not int or s < 0 for s in config["seeds"]):
        raise ValueError("nonnegative integer seeds required")
    if len(set(config["seeds"])) != len(config["seeds"]):
        raise ValueError("duplicate seeds")
    if not config["cases"] or any(c["template"] not in READERS for c in config["cases"]):
        raise ValueError("supported nonempty case list required")
    if config["minimum_seconds"] >= config["initial_seconds"]:
        raise ValueError("minimum observation window must fit inside prefix")
    result = {"configuration": config, "trials": []}
    arms = ("uninterrupted", "restart", "path", "cp")
    for case in config["cases"]:
        for seed in config["seeds"]:
            for arm in arms[seed % len(arms) :] + arms[: seed % len(arms)]:
                row = trial(case, config, seed, arm)
                result["trials"].append(row)
                tmp = args.output.with_suffix(".tmp")
                tmp.write_text(json.dumps(result, indent=2))
                tmp.replace(args.output)
                print(
                    case["template"],
                    Path(case["path"]).name,
                    seed,
                    arm,
                    row["objective_at_budget"],
                    row["status"],
                    row["errors"],
                    flush=True,
                )
                if row["errors"]:
                    raise RuntimeError("Failed pilot; inspect before consuming more licensed trials")


if __name__ == "__main__":
    main()
