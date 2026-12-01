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


from pathopt import SolveConfig, solve
from pathopt.templates import build

# Finite reference example. The page states its size and semantic limits.
DEFAULT_DATA = {
    "capacity": 101,
    "items": [
        {"id": "0", "weight": 10, "value": 1},
        {"id": "1", "weight": 60, "value": 10},
        {"id": "2", "weight": 30, "value": 15},
        {"id": "3", "weight": 40, "value": 40},
        {"id": "4", "weight": 30, "value": 60},
        {"id": "5", "weight": 20, "value": 90},
        {"id": "6", "weight": 20, "value": 100},
        {"id": "7", "weight": 2, "value": 15},
    ],
}


def main():
    args = options()
    data = json.loads(args.input.read_text()) if args.input else DEFAULT_DATA
    problem = build("knapsack", data)
    config = SolveConfig(
        time_limit_s=args.seconds, workers=args.workers, seed=args.seed, alpha=args.alpha or 128
    )
    result = solve(problem, config)
    report(result, result.objective.raw if result.objective else None)


if __name__ == "__main__":
    main()
