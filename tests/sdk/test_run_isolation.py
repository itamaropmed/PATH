"""Service-level regressions for concurrent solves and run-owned plugin state."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from pathopt import Optimizer, PluginSpec, SolveConfig, default_registry
from pathopt.adapters.finite import FiniteAdapter
from pathopt.errors import ConfigurationError


def config():
    return SolveConfig(time_limit_s=1.5, alpha=6, selector=PluginSpec(name="enumerate"))


def test_concurrent_solves_get_independent_adapters_and_budgets(knapsack):
    barrier = threading.Barrier(2)
    created = []

    class Adapter(FiniteAdapter):
        def __init__(self):
            self.budget = None
            self.seen = []

        def bind_budget(self, budget):
            self.budget = budget

        def validate_problem(self, problem):
            self.seen.append(problem.id)
            barrier.wait(timeout=5)
            return super().validate_problem(problem)

    def factory():
        adapter = Adapter()
        created.append(adapter)
        return adapter

    registry = default_registry().register_adapter_factory("client", factory)
    problem = knapsack.model_copy(update={"adapter": "client"})
    optimizer = Optimizer(registry)
    cancellations = [threading.Event(), threading.Event()]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(optimizer.solve, problem, config(), cancel=event) for event in cancellations]
        results = [future.result(timeout=10) for future in futures]
    assert len(created) == 2
    assert created[0] is not created[1]
    assert created[0].budget is not created[1].budget
    assert {id(a.budget.cancelled) for a in created} == {id(e) for e in cancellations}
    assert all(len(a.seen) == 1 for a in created)
    assert all(not r.errors and r.objective.raw["value"] == 9 for r in results)


def test_legacy_adapter_instance_is_copied_per_run(knapsack):
    class Stateful(FiniteAdapter):
        def __init__(self):
            self.validations = []

        def validate_problem(self, problem):
            self.validations.append(problem.id)
            return super().validate_problem(problem)

    prototype = Stateful()
    registry = default_registry().register("adapter", "client", prototype)
    problem = knapsack.model_copy(update={"adapter": "client"})
    result = Optimizer(registry).solve(problem, config())
    assert result.objective.raw["value"] == 9
    assert prototype.validations == []


def test_uncopyable_adapter_requires_factory():
    adapter = FiniteAdapter()
    adapter.lock = threading.Lock()
    registry = default_registry().register("adapter", "locked", adapter)
    with pytest.raises(ConfigurationError, match="register_adapter_factory"):
        registry.adapter_for_run("locked")


def test_clone_contract_cannot_return_same_instance():
    class Singleton(FiniteAdapter):
        def clone_for_run(self):
            return self

    registry = default_registry().register("adapter", "singleton", Singleton())
    with pytest.raises(ConfigurationError, match="distinct instance"):
        registry.adapter_for_run("singleton")


def test_clone_contract_handles_uncopyable_adapter():
    class Locked(FiniteAdapter):
        def __init__(self):
            self.lock = threading.Lock()

        def clone_for_run(self):
            return Locked()

    prototype = Locked()
    registry = default_registry().register("adapter", "locked", prototype)
    assert registry.adapter_for_run("locked").lock is not prototype.lock


def test_registration_snapshot_does_not_change_mid_solve(knapsack):
    registry = default_registry()

    class ChecksSnapshot:
        cooperative = True
        stateless = True

        def generate(self, ctx, budget):
            assert "late" not in ctx.registry.names("generator")
            yield from ctx.adapter.catalog(ctx.problem)

    def factory():
        registry.register("generator", "late", ChecksSnapshot)
        return FiniteAdapter()

    registry.register_adapter_factory("client", factory)
    registry.register("generator", "check", ChecksSnapshot)
    problem = knapsack.model_copy(update={"adapter": "client"})
    result = Optimizer(registry).solve(
        problem, config().model_copy(update={"generators": (PluginSpec(name="check"),)})
    )
    assert not result.errors
    assert result.objective.raw["value"] == 9
    assert "late" in registry.names("generator")


def test_factory_validation_and_fork():
    registry = default_registry()
    with pytest.raises(ConfigurationError, match="callable"):
        registry.register_adapter_factory("invalid", None)
    registry.register_adapter_factory("bad_result", lambda: object())
    with pytest.raises(ConfigurationError, match="invalid adapter"):
        registry.adapter_for_run("bad_result")
    registry.register_adapter_factory("fresh", FiniteAdapter)
    assert registry.fork().get("adapter", "fresh") is not registry.get("adapter", "fresh")
