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


from pathopt import PackingModel, Optimizer, PluginSpec, SolveConfig, default_registry
from pathopt.budget import Budget


def main():
    args = options()
    if args.alpha is not None:
        raise ValueError("This PackingModel interface does not expose an alpha parameter")
    if args.input:
        from examples.sdk.hexaly_study.packing import load_packing

        model = load_packing(args.input, "bpp")
    else:
        model = PackingModel(sizes=((2,), (2,), (1,), (3,)), capacities=(4,))
    # Inline domain generators avoid process-startup overhead on this tiny example.
    budget = Budget.seconds(args.seconds, args.workers)
    initial = model.first_fit(budget=budget)
    registry = default_registry()
    problem, adapter = model.problem(registry, initial)
    result = Optimizer(registry).solve(
        problem,
        SolveConfig(
            time_limit_s=budget.remaining,
            workers=args.workers,
            seed=args.seed,
            alpha=max(8 * len(initial), len(initial)),
            generators=(PluginSpec(name="packing_patterns"), PluginSpec(name="packing_lns")),
            selector=PluginSpec(name="hypergraph"),
        ),
    )
    value = model.evaluate(result.solution) if result.solution is not None else None
    report(result, value)


if __name__ == "__main__":
    main()
