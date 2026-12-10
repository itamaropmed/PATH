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


from pathopt import MaxCutModel, read_maxcut


def main():
    args = options()
    graph = (
        read_maxcut(args.input)
        if args.input
        else MaxCutModel(vertices=3, edges=((0, 1, 3), (1, 2, 4), (0, 2, -2)))
    )
    # Build pathopt-maxcut and configure PATHOPT_MAXCUT_BIN.
    result = graph.solve(seconds=args.seconds, workers=args.workers, seed=args.seed, warmup_seconds=0.05)
    if result.errors or not result.selected:
        raise RuntimeError(result.errors or "No validated cut")
    sides = [p.payload["side"] for p in sorted(result.selected, key=lambda p: int(p.partition))]
    print(json.dumps({"sides": sides, "cut": graph.evaluate(sides), "proof_scope": result.proof_scope}))


if __name__ == "__main__":
    main()
