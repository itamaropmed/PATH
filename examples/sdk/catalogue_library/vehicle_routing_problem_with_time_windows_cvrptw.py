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


from pathopt.routing import RoutingModel, read_routing, solve
import numpy as np


def main():
    args = options()
    if args.input:
        model = read_routing(args.input)
        expected = "VRPTW"
        if expected == "TSP":
            if model.kind not in ("TSP", "ATSP") or model.has_time_windows:
                raise ValueError("Expected a single-tour TSP/ATSP instance")
        elif model.kind != expected and not (expected == "VRPTW" and model.has_time_windows):
            raise ValueError("Input does not match the documented routing family")
    else:
        # Integer travel costs; node zero is the depot.
        model = RoutingModel(
            name="example",
            kind="VRPTW",
            dist=np.array([[0, 2, 3, 4], [2, 0, 2, 3], [3, 2, 0, 2], [4, 3, 2, 0]]),
            demand=np.array([0, 1, 1, 1]),
            capacity=2,
            max_vehicles=2,
            ready=np.array([0, 0, 0, 0]),
            due=np.array([30, 20, 20, 20]),
            service=np.array([0, 1, 1, 1]),
        )
    initial = None if args.input else ([[1, 2, 3]] if model.kind == "TSP" else [[1, 2], [3]])
    if initial is not None:
        model.evaluate(initial)
    # Build pathopt-routing and configure PATHOPT_ROUTING_BIN before running.
    result = solve(
        model,
        seconds=args.seconds,
        workers=args.workers,
        seed=args.seed,
        bank_limit=args.alpha or 30000,
        initial=initial,
    )
    if result.routes:
        model.evaluate(result.routes)  # Independent complete-route validation.
    if not result.routes or result.distance is None:
        raise RuntimeError("No validated route found")
    print(
        json.dumps(
            {
                "objective": result.distance / model.scale,
                "routes": result.routes,
                "proof_scope": result.proof_scope,
            }
        )
    )


if __name__ == "__main__":
    main()
