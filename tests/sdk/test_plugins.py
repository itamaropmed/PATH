import time
from pathopt import Optimizer, PluginSpec, SolveConfig, Status


class FailsAfterIncumbent:
    cooperative = True
    stateless = True

    def generate(self, ctx, budget):
        if ctx.incumbent:
            raise RuntimeError("synthetic worker failure")
        yield from ctx.adapter.catalog(ctx.problem)


class InfiniteGenerator:
    def generate(self, ctx, budget):
        while True:
            time.sleep(0.1)
        yield


def test_custom_plugin_failure_preserves_incumbent(knapsack, registry):
    registry.register("generator", "failure", FailsAfterIncumbent)
    result = Optimizer(registry).solve(
        knapsack, SolveConfig(time_limit_s=0.6, alpha=6, generators=(PluginSpec(name="failure"),))
    )
    assert result.status == Status.ERROR and result.selected and result.objective.raw["value"] == 9
    assert "synthetic worker failure" in result.errors[0]


def test_noncooperative_plugin_is_terminated(knapsack, registry):
    registry.register("generator", "infinite", InfiniteGenerator)
    start = time.monotonic()
    result = Optimizer(registry).solve(
        knapsack,
        SolveConfig(
            time_limit_s=0.7, alpha=6, generators=(PluginSpec(name="infinite"),), checkpoint_interval_s=0.5
        ),
    )
    assert time.monotonic() - start < 2
    assert result.status == Status.ERROR and "deadline" in result.errors[0]


def test_custom_selector_registration(knapsack, registry):
    from pathopt.selectors import EnumeratingSelector

    class MySelector(EnumeratingSelector):
        pass

    registry.register("selector", "my_selector", MySelector)
    result = Optimizer(registry).solve(
        knapsack, SolveConfig(time_limit_s=0.4, alpha=6, selector=PluginSpec(name="my_selector"))
    )
    assert result.objective.raw["value"] == 9


def test_explicit_plugin_versions(knapsack, registry):
    import pytest
    from pathopt.errors import ConfigurationError

    with pytest.raises(ConfigurationError, match="version mismatch"):
        Optimizer(registry).solve(knapsack, SolveConfig(generators=(PluginSpec(name="sa", version="2"),)))


class IsolatedFinite:
    stateless = True

    def __init__(self):
        self.exhausted = False

    def generate(self, ctx, budget):
        for p in ctx.adapter.catalog(ctx.problem):
            budget.check()
            yield p
        self.exhausted = True


def test_custom_generator_succeeds_in_actual_spawned_process(knapsack, registry):
    registry.register("generator", "isolated_finite", IsolatedFinite)
    result = Optimizer(registry).solve(
        knapsack,
        SolveConfig(
            time_limit_s=4, alpha=6, checkpoint_interval_s=2, generators=(PluginSpec(name="isolated_finite"),)
        ),
    )
    assert result.status == Status.FEASIBLE, result.errors
    assert result.objective.raw["value"] == 9
