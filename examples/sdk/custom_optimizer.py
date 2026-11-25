"""Register an optimizer without modifying pathopt. This toy tabu search obeys the budget."""

from pathopt import Optimizer, PluginSpec, SolveConfig, default_registry
from pathopt.templates import build


class ToyTabu:
    cooperative = True
    stateless = True

    def generate(self, context, budget):
        tabu = set()
        for _ in range(100):
            if budget.expired:
                return
            for key in context.problem.partitions:
                p = context.adapter.random_candidate(context.problem, key, context.rng)
                if p.id not in tabu and context.valid(p):
                    tabu.add(p.id)
                    yield p


registry = default_registry().register("generator", "my_tabu", ToyTabu)
problem = build(
    "knapsack",
    {"capacity": 3, "items": [{"id": "a", "weight": 2, "value": 4}, {"id": "b", "weight": 3, "value": 7}]},
)
result = Optimizer(registry).solve(
    problem, SolveConfig(time_limit_s=0.5, alpha=4, generators=(PluginSpec(name="my_tabu"),))
)
assert result.objective.raw["value"] == 7
print(result.status, result.objective.value)
