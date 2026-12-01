import argparse
import json
from pathlib import Path


def options():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, help="Public instance file or documented JSON")
    parser.add_argument("--seconds", type=float, default=2)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--alpha", type=int, default=None)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    if args.seconds <= 0 or not 1 <= args.workers <= 128 or (args.alpha is not None and args.alpha < 1):
        parser.error("positive seconds/alpha and 1..128 workers required")
    return args


def report(result, objective):
    if result.errors or objective is None:
        raise RuntimeError(result.errors or "No validated solution found")
    print(
        json.dumps(
            {
                "status": str(result.status),
                "objective": objective,
                "proof_scope": result.proof_scope,
                "solution": result.solution,
            },
            default=str,
        )
    )


# Requires the PATH source checkout: this adapter is not in the installed wheel.
from pathopt import Optimizer, PluginSpec, SolveConfig, default_registry
from examples.sdk.hexaly_study.data import Batch, load
from examples.sdk.hexaly_study.models import greedy
from examples.sdk.hexaly_study.path_models import problem_for
from examples.sdk.hexaly_study.scheduling import BatchGenerator


def main():
    args = options()
    data = (
        load(args.input, family="batch")
        if args.input
        else Batch(
            n=3,
            m=1,
            capacities=[2],
            types=[0, 0, 1],
            resource=[0, 0, 0],
            duration=[2, 2, 3],
            successors=[[2], [2], []],
        )
    )
    initial = greedy(data)
    registry = default_registry()
    problem, adapter = problem_for(data, initial, registry, "tutorial-batch")
    registry.register("generator", "example_columns", BatchGenerator)
    result = Optimizer(registry).solve(
        problem,
        SolveConfig(
            time_limit_s=args.seconds,
            workers=args.workers,
            alpha=args.alpha or 128,
            seed=args.seed,
            generators=(PluginSpec(name="example_columns"),),
            selector=PluginSpec(name="study_master"),
        ),
    )
    if not result.selected or result.errors:
        raise RuntimeError(result.errors or "No feasible solution")
    solution = adapter.reconstruct(problem, result.selected)
    print(
        json.dumps(
            {"solution": solution, "objective": data.evaluate(solution), "proof_scope": result.proof_scope}
        )
    )


if __name__ == "__main__":
    main()
