"""PATH solver-style modeling: explicit rules, objective, blocks and search methods."""

from __future__ import annotations

import argparse

from pathopt import Model, PluginSpec


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=2)
    parser.add_argument("--parallel", action="store_true")
    args = parser.parse_args()

    model = Model("team_schedule")
    prepare = model.interval(name="prepare", duration=2, horizon=9)
    inspect = model.interval(name="inspect", duration=3, horizon=9)
    assemble = model.interval(name="assemble", duration=4, horizon=9)

    # Hard constraints: precedence and shared resource capacity.
    model.constraint(prepare.end <= assemble.start)
    model.constraint(inspect.end <= assemble.start)
    model.cumulative([prepare, inspect, assemble], demands=[1, 1, 2], capacity=2)

    # Soft constraint: each unit after time 6 costs two objective units.
    overtime = model.soft_constraint(assemble.end <= 6, name="overtime")
    makespan = model.max([prepare.end, inspect.end, assemble.end])
    model.minimize(makespan + 2 * overtime)

    # One bank candidate retains the joint assignment inside each declared block.
    model.path_block("preparation", [prepare.start, inspect.start])
    model.path_block("assembly", [assemble.start])

    result = model.solve(
        seconds=args.seconds,
        workers=4,
        seed=42,
        alpha=100,
        generators=[
            PluginSpec(name="cpsat_lns", parameters={"relax_fraction": 0.5}),
            PluginSpec(name="ga", parameters={"population_size": 8, "batch_size": 16}),
            PluginSpec(name="sa", parameters={"temperature": 2, "cooling": 0.95, "batch_size": 16}),
        ],
        selection="cpsat",
        parallel=args.parallel,
        checkpoint_interval_s=3 if args.parallel else 0.5,
        selection_fraction=0.25,
    )
    if result.errors or not result.values:
        raise RuntimeError(result.errors or "no feasible solution found")
    print("objective:", result.objective)
    print("makespan:", result.value(makespan), "overtime:", result.value(overtime))
    print("starts:", result.values)


if __name__ == "__main__":
    main()
