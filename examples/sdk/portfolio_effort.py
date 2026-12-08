"""Opt-in validated improvement per charged worker-second; business weights stay fixed."""

from pathopt import Optimizer, PluginSpec, SolveConfig
from pathopt.templates import build


def main():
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
    result = Optimizer().solve(
        problem,
        SolveConfig(
            time_limit_s=0.5,
            workers=1,
            alpha=6,
            checkpoint_interval_s=0.05,
            generators=(
                PluginSpec(
                    name="portfolio",
                    parameters={
                        "reward_mode": "improvement_rate",
                        "phase_scales": [1.0],
                        "strategies": [{"name": "cpsat_lns"}, {"name": "tabu"}, {"name": "random_restart"}],
                    },
                ),
            ),
        ),
    )
    assert result.selected and not result.errors
    print("objective:", result.objective.value)
    print("charged worker seconds:", result.diagnostics["0"]["charged_worker_seconds"])


if __name__ == "__main__":
    main()
