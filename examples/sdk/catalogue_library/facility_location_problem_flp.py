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


from pathopt import Model, PluginSpec


def main():
    args = options()
    data = (
        json.loads(args.input.read_text())
        if args.input
        else {"p": 2, "distance": [[0, 2, 5], [2, 0, 3], [5, 3, 0]]}
    )
    distance, p = data["distance"], data["p"]
    n = len(distance)
    if not 1 <= p <= n or any(len(row) != n for row in distance):
        raise ValueError("square matrix and p between one and n required")
    model = Model("p_median")
    opened = [model.bool_var(name=f"open_{f}") for f in range(n)]
    assignment = [[model.bool_var(name=f"x_{i}_{f}") for f in range(n)] for i in range(n)]
    model.constraint(sum(opened) == p)
    for i in range(n):
        model.constraint(sum(assignment[i]) == 1)
        for f in range(n):
            model.constraint(assignment[i][f] <= opened[f])
        model.path_block(f"client_{i}", assignment[i])
    model.path_block("facilities", opened)
    model.minimize(sum(distance[i][f] * assignment[i][f] for i in range(n) for f in range(n)))
    result = model.solve(
        seconds=args.seconds,
        workers=args.workers,
        seed=args.seed,
        alpha=args.alpha or 128,
        generators=[PluginSpec(name="cpsat_lns")],
        selection="cpsat",
    )
    if result.errors or not result.values:
        raise RuntimeError(result.errors or "No feasible assignment")
    sites = [i for i, x in enumerate(opened) if result.value(x)]
    assert len(sites) == p
    for i in range(n):
        assert sum(result.value(x) for x in assignment[i]) == 1
        assert all(not result.value(assignment[i][f]) or f in sites for f in range(n))
    value = sum(distance[i][f] * result.value(assignment[i][f]) for i in range(n) for f in range(n))
    assert abs(value - result.objective) < 1e-8
    print(json.dumps({"facilities": sites, "cost": value, "proof_scope": result.raw.proof_scope}))


if __name__ == "__main__":
    main()
