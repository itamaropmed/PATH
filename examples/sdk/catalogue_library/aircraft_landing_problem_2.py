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
    if args.input:
        # Public OR-Library reader lives in the authorized source checkout.
        from examples.sdk.hexaly_study.data import load

        data = load(args.input, family="aircraft")
        earliest, target, latest = data.earliest, data.target, data.latest
        early_cost, late_cost, separation = data.early, data.late, data.separation
        scale = data.scale
    else:
        earliest, target, latest = [0, 2, 4], [3, 5, 8], [8, 10, 13]
        early_cost, late_cost = [1, 2, 1], [3, 2, 4]
        separation, scale = [[0, 2, 3], [2, 0, 2], [3, 2, 0]], 1
    n = len(target)
    model = Model("single_runway")
    times = [model.int_var(earliest[i], latest[i], name=f"landing_{i}") for i in range(n)]
    big_m = max(latest) - min(earliest) + max(map(max, separation))
    for i in range(n):
        for j in range(i + 1, n):
            before = model.bool_var(name=f"before_{i}_{j}")
            model.constraint(times[j] >= times[i] + separation[i][j] - big_m * (1 - before))
            model.constraint(times[i] >= times[j] + separation[j][i] - big_m * before)
    cost = sum(
        early_cost[i] * model.max([target[i] - times[i], 0])
        + late_cost[i] * model.max([times[i] - target[i], 0])
        for i in range(n)
    )
    model.minimize(cost)
    for i in range(n):
        model.path_block(f"aircraft_{i}", [times[i]])
    result = model.solve(
        seconds=args.seconds,
        workers=args.workers,
        seed=args.seed,
        alpha=args.alpha or 128,
        selection="cpsat",
        generators=[PluginSpec(name="cpsat_lns")],
    )
    if result.errors or not result.values:
        raise RuntimeError(result.errors or "No feasible landing schedule")
    solution = [result.value(t) for t in times]
    assert all(a <= t <= b for a, t, b in zip(earliest, solution, latest))
    order = sorted(range(n), key=lambda i: (solution[i], i))
    assert all(
        solution[j] >= solution[i] + separation[i][j] for k, i in enumerate(order) for j in order[k + 1 :]
    )
    independent = sum(
        early_cost[i] * max(target[i] - solution[i], 0) + late_cost[i] * max(solution[i] - target[i], 0)
        for i in range(n)
    )
    assert abs(independent - result.objective) < 1e-8
    print(
        json.dumps(
            {"landing_times": solution, "penalty": independent / scale, "proof_scope": result.raw.proof_scope}
        )
    )


if __name__ == "__main__":
    main()
