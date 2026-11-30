"""Two clients, two generator choices, one optimizer; synthetic data only.

Run from the repository root: .venv/bin/python examples/sdk/service_isolation.py
"""

from concurrent.futures import ThreadPoolExecutor

from pathopt import Optimizer, PluginSpec, SolveConfig, default_registry, register_generator_function
from pathopt.adapters.finite import FiniteAdapter
from pathopt.templates import build


def client_search(context, budget, *, batch_size=64):
    """Replace with a domain-specific tabu/ACO/MCTS/external-solver implementation."""
    for index, path in enumerate(context.adapter.catalog(context.problem)):
        if budget.expired or index >= batch_size:
            return
        yield path


def main():
    registry = default_registry().register_adapter_factory("client", FiniteAdapter)
    register_generator_function(registry, "client_search", client_search, cooperative=True, stateless=True)
    optimizer = Optimizer(registry)
    problem = build(
        "knapsack",
        {
            "capacity": 5,
            "items": [{"id": "a", "weight": 2, "value": 4}, {"id": "b", "weight": 3, "value": 5}],
        },
    ).model_copy(update={"adapter": "client"})
    # Configure registries before serving requests. Each solve creates its own adapter and search state.
    configs = [
        SolveConfig(
            time_limit_s=2,
            alpha=4,
            workers=1,
            generators=(PluginSpec(name=method),),
            selector=PluginSpec(name="enumerate"),
        )
        for method in ("cpsat_lns", "client_search")
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(optimizer.solve, problem, config) for config in configs]
        for config, future in zip(configs, futures):
            result = future.result()
            assert not result.errors and result.objective.raw["value"] == 9
            print(config.generators[0].name, result.status, result.objective.value)


if __name__ == "__main__":
    main()
