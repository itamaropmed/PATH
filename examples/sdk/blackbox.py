from pathopt import PluginSpec, SolveConfig, solve
from pathopt.templates import build

problem = build("branin", {})
result = solve(
    problem,
    SolveConfig(
        time_limit_s=1,
        alpha=200,
        generators=(PluginSpec(name="ga"), PluginSpec(name="sa")),
        selector=PluginSpec(name="enumerate"),
    ),
)
assert result.selected and not result.errors
print(result.solution, result.objective.raw)
