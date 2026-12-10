"""Explicit 76-template execution queue. Discovery, executability and wins are separate states."""

from __future__ import annotations

import argparse
import json
import math
import hashlib
from pathlib import Path

from pathopt.schedule_templates import READERS
from pathopt.packing_templates import PACKING_VARIANTS
from pathopt.discrete_templates import DISCRETE_TEMPLATES
from pathopt.templates import catalog

RUNNERS = {name: "mode" for name in READERS}
RUNNERS.update(
    {
        "traveling-salesman-problem-tsp": "routing",
        "capacitated-vehicle-routing-problem-cvrp": "routing",
        "vehicle-routing-problem-with-time-windows-cvrptw": "routing",
        "advertising-campaign-problem": "advertising",
        "aircraft-landing-problem-2": "scheduling",
        "batch-scheduling-problem": "scheduling",
        "bin-packing-problem-bpp": "packing:bpp",
        "resource-constrained-project-scheduling-problem-rcpsp": "project",
        "max-cut-problem": "maxcut",
        "knapsack-problem": "knapsack",
    }
)

RUNNERS.update({name: "packing:" + family for name, family in PACKING_VARIANTS.items()})
RUNNERS.update({name: "discrete:" + family for name, family in DISCRETE_TEMPLATES.items()})


def plan(root, *, instances=2):
    if type(instances) is not int or instances < 1:
        raise ValueError("positive instance count required")
    rows = []
    for template in catalog()["templates"]:
        name = template["id"]
        folder = Path(root) / name
        paths = sorted(str(p.resolve()) for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else []
        runner = RUNNERS.get(name)
        gaps = []
        if not paths:
            gaps.append("public_input_needed_or_analytic_specification")
        if runner is None:
            gaps.append("exact_reader_model_validator_and_baselines_needed")
        gaps.append("representative_comparison_and_competitive_gate_pending")
        rows.append(
            {
                "id": name,
                "title": template["title"],
                "reference_url": template["reference_url"],
                "runner": runner,
                "status": "ready_to_attempt"
                if runner and paths
                else "implementation_needed"
                if not runner
                else "input_needed",
                "candidate_files": len(paths),
                "selected_paths": paths[:instances] if runner else [],
                "gaps": gaps,
                "certified_win": False,
            }
        )
    return {
        "schema_version": "1",
        "scope": "All pinned catalogue entries, not all executable or certified wins",
        "templates": rows,
    }


def execute(row, method, seconds, workers, seed):
    runner = row["runner"]
    path = Path(row["path"])
    name = row["id"]
    if runner == "mode":
        from .mode_campaign import trial

        return trial(name, path, method, seconds, workers, seed)
    if runner == "routing":
        from .routing_campaign import trial

        return trial(path, method, seconds, workers, seed)
    if runner == "knapsack":
        from .knapsack_campaign import trial

        return trial(path, method, seconds, workers, seed)
    if runner == "maxcut":
        from .maxcut_campaign import trial

        return trial(path, method, seconds, workers, seed)
    if runner == "scheduling":
        from .run_scheduling import trial

        chosen = (
            "PATH adaptive" if method == "PATH" else "CP-SAT strengthened" if method == "CP-SAT" else method
        )
        return trial(
            path,
            chosen,
            seconds,
            workers,
            seed,
            data_family="aircraft" if name == "aircraft-landing-problem-2" else "batch",
        )
    if runner == "project":
        from .rcpsp import trial

        return trial(path, "PATH native" if method == "PATH" else method, seconds, workers, seed)
    if runner and runner.startswith("packing:"):
        from .packing import trial

        chosen = (
            "PATH native"
            if method == "PATH"
            else ("CP-SAT assignment" if runner == "packing:bpp" and method == "CP-SAT" else method)
        )
        return trial(path, runner.split(":")[1], chosen, seconds, workers, seed)
    if runner and runner.startswith("discrete:"):
        from .discrete_campaign import trial

        return trial(path, runner.split(":")[1], method, seconds, workers, seed)
    if runner == "advertising":
        from .run import run_one
        from .data import load

        if workers != 1:
            raise ValueError("advertising comparison runner currently requires one worker")
        return run_one(load(path, family="advertising"), path, method, seconds, seed)
    raise ValueError("no executable runner for " + name)


def compare(rows, seeds):
    """Comparable median objective outcomes, not statistical or production certification."""
    import statistics

    methods = ("PATH", "CP-SAT", "Hexaly")
    groups = {m: [r for r in rows if r.get("solver", r["method"]) == m] for m in methods}
    if any(sorted(r["seed"] for r in groups[m]) != sorted(seeds) for m in methods):
        return {"status": "incomplete", "certified_win": False}
    if any(r.get("errors") or r.get("objective_at_budget") is None for r in rows):
        return {"status": "failed_or_unsupported", "certified_win": False}
    settings = {(r["workers"], r["budget_s"], r["sha256"], r["direction"]) for r in rows}
    if len(settings) != 1:
        return {"status": "incomparable", "certified_win": False}
    medians = {m: statistics.median(r["objective_at_budget"] for r in groups[m]) for m in methods}
    sign = 1 if rows[0]["direction"] == "maximize" else -1
    outcomes = {
        m: "win"
        if sign * (medians["PATH"] - medians[m]) > 0
        else "loss"
        if sign * (medians["PATH"] - medians[m]) < 0
        else "tie"
        for m in methods[1:]
    }
    target = (max if sign == 1 else min)(medians.values())
    target_times = {}
    for method, trials in groups.items():
        hits = [
            min(
                (
                    e["seconds"]
                    for e in trial.get("trace", ())
                    if 0 <= e.get("seconds", float("inf")) <= trial["budget_s"]
                    and sign * (e["objective"] - target) >= 0
                ),
                default=None,
            )
            for trial in trials
        ]
        target_times[method] = statistics.median(hits) if all(t is not None for t in hits) else None
    return {
        "status": "screened",
        "target": target,
        "median_time_to_target_s": target_times,
        "medians": medians,
        "path_vs": outcomes,
        "certified_win": False,
        "remaining_gate": "separate representative instances, validation review and convergence evidence",
    }


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("data_root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--instances", type=int, default=2)
    r = sub.add_parser("run")
    r.add_argument("plan", type=Path)
    r.add_argument("output", type=Path)
    r.add_argument("--ids", nargs="+", required=True)
    r.add_argument("--seconds", type=float, default=10)
    r.add_argument("--workers", type=int, default=8)
    r.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    args = parser.parse_args()
    if args.command == "plan":
        result = plan(args.data_root, instances=args.instances)
        args.output.write_text(json.dumps(result, indent=2))
        return
    document = json.loads(args.plan.read_text())
    selected = [r for r in document["templates"] if r["id"] in args.ids]
    if len(selected) != len(set(args.ids)) or any(r["status"] != "ready_to_attempt" for r in selected):
        raise ValueError("requested catalogue entries are unknown or lack executable support/data")
    if (
        not math.isfinite(args.seconds)
        or args.seconds <= 0
        or not 1 <= args.workers <= 128
        or not args.seeds
        or len(set(args.seeds)) != len(args.seeds)
        or any(s < 0 for s in args.seeds)
    ):
        raise ValueError("invalid campaign budgets, workers or seeds")
    result = {"scope": "Selected executable catalogue screen; no certified wins implied", "trials": []}
    for row in selected:
        for path in row["selected_paths"]:
            for seed in args.seeds:
                methods = ["PATH", "CP-SAT", "Hexaly"]
                k = seed % 3
                for solver in methods[k:] + methods[:k]:
                    try:
                        trial = execute({**row, "path": path}, solver, args.seconds, args.workers, seed)
                    except Exception as exc:
                        trial = {
                            "method": solver,
                            "seed": seed,
                            "budget_s": args.seconds,
                            "status": "ERROR",
                            "errors": [type(exc).__name__ + ": " + str(exc)],
                            "trace": [],
                        }
                    trial["direction"] = (
                        "maximize"
                        if row["id"] in ("advertising-campaign-problem", "max-cut-problem")
                        else "minimize"
                    )
                    observations = [
                        e["objective"]
                        for e in trial.get("trace", ())
                        if e.get("seconds", float("inf")) <= args.seconds
                    ]
                    trial.setdefault(
                        "objective_at_budget",
                        (max if trial["direction"] == "maximize" else min)(observations)
                        if observations
                        else None,
                    )
                    trial.setdefault("workers", args.workers)
                    trial.setdefault("sha256", hashlib.sha256(Path(path).read_bytes()).hexdigest())
                    trial["catalogue_id"] = row["id"]
                    trial["solver"] = solver
                    result["trials"].append(trial)
                    tmp = args.output.with_suffix(".tmp")
                    tmp.write_text(json.dumps(result, indent=2))
                    tmp.replace(args.output)
                    print(
                        row["id"],
                        Path(path).name,
                        solver,
                        seed,
                        trial.get("objective_at_budget"),
                        trial.get("status"),
                        flush=True,
                    )


if __name__ == "__main__":
    main()
