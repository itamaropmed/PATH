"""Declare a renewable-resource project, then optionally plug in your own search."""

from __future__ import annotations

import argparse

from pathopt import (
    Activity,
    Optimizer,
    PluginSpec,
    ProjectModel,
    SolutionProposal,
    SolveConfig,
    default_registry,
    register_generator_function,
)
from pathopt.project import serial_schedule


def project():
    return ProjectModel(
        activities=(
            Activity(id="prepare", duration=2, demands={"team": 1}),
            Activity(id="inspect", duration=3, demands={"team": 1}),
            Activity(id="assemble", duration=4, demands={"team": 2}),
        ),
        capacities={"team": 2},
        precedence=(("prepare", "assemble"), ("inspect", "assemble")),
    )


def my_priority_search(context, budget):
    """Replace the priorities or this entire algorithm with your own search."""
    model = context.adapter.project
    starts = serial_schedule(model, [context.rng.random() for _ in model.activities], budget)
    yield SolutionProposal(paths=context.adapter.split(starts))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--custom", action="store_true")
    args = p.parse_args()
    model = project()
    if not args.custom:
        result = model.solve(seconds=2, workers=1, seed=42)
    else:
        registry = default_registry()
        problem, _ = model.problem(registry)
        register_generator_function(registry, "my_priority_search", my_priority_search, stateless=True)
        config = SolveConfig(
            time_limit_s=5,
            workers=4,
            alpha=24,
            checkpoint_interval_s=3,
            selector=PluginSpec(name="project_master"),
            generators=(
                PluginSpec(
                    name="parallel",
                    parameters={
                        "strategies": [{"name": "my_priority_search"}, {"name": "project_lns"}],
                        "worker_weights": [1, 3],
                    },
                ),
            ),
        )
        result = Optimizer(registry).solve(problem, config)
    if not result.selected or result.errors:
        raise RuntimeError(result.errors or "no feasible schedule")
    starts = {p.partition: p.payload["start"] for p in result.selected}
    makespan = model.evaluate([starts[a.id] for a in model.activities])
    print("independently validated makespan:", makespan)
    print("starts:", starts)


if __name__ == "__main__":
    main()
