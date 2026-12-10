from pathopt import PluginSpec, SolveConfig, solve
from pathopt.templates import build

problem = build(
    "scheduling",
    {
        "horizon": 5,
        "resources": [{"id": "room1"}, {"id": "room2"}],
        "tasks": [
            {"id": "A", "duration": 2, "value": 5},
            {"id": "B", "duration": 3, "value": 8},
            {"id": "C", "duration": 2, "value": 4, "eligible": ["room1"]},
        ],
    },
)
result = solve(
    problem,
    SolveConfig(
        time_limit_s=2,
        alpha=100,
        generators=(PluginSpec(name="cpsat_lns"), PluginSpec(name="ga"), PluginSpec(name="sa")),
    ),
)
assert result.selected and not result.errors
print(result.status, result.objective.model_dump())
print(result.solution)
