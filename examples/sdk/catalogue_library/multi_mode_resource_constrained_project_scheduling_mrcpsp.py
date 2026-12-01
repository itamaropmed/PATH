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


from pathopt import ExecutionMode, ModeScheduleModel, ModeTask
from pathopt.schedule_templates import READERS


def main():
    args = options()
    if args.input:
        # Strict, family-specific reader; unsupported fields must not be dropped.
        model = READERS["multi-mode-resource-constrained-project-scheduling-mrcpsp"](args.input)
    else:
        model = ModeScheduleModel(
            tasks=(
                ModeTask(
                    id="a",
                    modes=(
                        ExecutionMode(duration=2, demands={"crew": 2}, consumption={"budget": 2}),
                        ExecutionMode(duration=4, demands={"crew": 1}, consumption={"budget": 1}),
                    ),
                ),
                ModeTask(id="b", modes=(ExecutionMode(duration=2, demands={"crew": 1}),)),
            ),
            capacities={"crew": 2},
            budgets={"budget": 2},
            precedence=(("a", "b"),),
        )
    result = model.solve(
        seconds=args.seconds,
        workers=args.workers,
        seed=args.seed,
        alpha=args.alpha or 128,
        capture_hypergraph=True,
    )
    value = model.evaluate(result.solution) if result.solution is not None else None
    report(result, value)


if __name__ == "__main__":
    main()
