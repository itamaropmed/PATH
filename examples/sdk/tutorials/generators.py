"""Five generator types on the same domain and objective; no performance claim."""

from pathopt import Optimizer, PluginSpec, SolveConfig, default_registry, register_generator_function
from pathopt.templates import build


def my_generator(context, budget):
    for partition in context.problem.partitions:
        if budget.expired:
            return
        candidate = context.adapter.random_candidate(context.problem, partition, context.rng)
        if context.valid(candidate):
            yield candidate


def run(seconds=0.2):
    specs = [
        PluginSpec(name="cpsat_lns"),
        PluginSpec(name="ga", parameters={"population_size": 8, "batch_size": 16}),
        PluginSpec(name="sa", parameters={"temperature": 2.0, "cooling": 0.95, "batch_size": 16}),
        PluginSpec(name="tabu", parameters={"tenure": 8, "neighbors": 4, "batch_size": 16}),
        PluginSpec(name="my_generator"),
    ]
    outcomes = []
    for spec in specs:
        registry = default_registry()
        register_generator_function(registry, "my_generator", my_generator, cooperative=True, stateless=True)
        problem = build(
            "knapsack",
            {
                "capacity": 5,
                "items": [
                    {"id": "a", "weight": 2, "value": 4},
                    {"id": "b", "weight": 3, "value": 5},
                    {"id": "c", "weight": 4, "value": 6},
                ],
            },
        )
        result = Optimizer(registry).solve(
            problem,
            SolveConfig(
                time_limit_s=seconds,
                workers=1,
                seed=0,
                alpha=12,
                checkpoint_interval_s=0.05,
                generators=(spec,),
                selector=PluginSpec(name="cpsat"),
            ),
        )
        if result.errors or result.objective is None:
            raise RuntimeError(spec.name + ": " + str(result.errors))
        print(spec.name, result.objective.raw, result.proof_scope)
        outcomes.append(result)
    return outcomes


if __name__ == "__main__":
    run()
