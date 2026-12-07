"""Regression tests for state ownership, transactional admission and checkpoint replanning."""

import math

import pytest

from pathopt import (
    KPISpec,
    ObjectiveSpec,
    Optimizer,
    PathBank,
    PathCandidate,
    PluginSpec,
    ProblemSpec,
    SelectionResult,
    SolveConfig,
    Status,
)
from pathopt.budget import Budget
from pathopt.errors import ConfigurationError, ValidationError
from pathopt.evaluation import evaluate, validate_selection
from pathopt.selectors import EnumeratingSelector


def test_snapshot_callback_cannot_corrupt_validated_incumbent(knapsack, registry, context):
    def snapshot(event, bank, incumbent):
        if incumbent:
            incumbent[0].metrics["value"] = 999
            incumbent[0].payload["injected"] = True
        if bank:
            bank[0].metrics["value"] = 888

    result = Optimizer(registry).solve(knapsack, SolveConfig(time_limit_s=0.5, alpha=6), on_snapshot=snapshot)
    ctx = context(knapsack)
    assert result.selected and not result.errors
    assert not validate_selection(knapsack, result.selected, ctx.adapter, registry, Budget.seconds(1))
    assert evaluate(knapsack, result.selected, registry) == result.objective
    assert all("injected" not in value for value in result.solution.values())


class ContextMutator:
    cooperative = True
    stateless = True

    def generate(self, ctx, budget):
        if ctx.incumbent:
            ctx.incumbent[0].metrics["value"] = 999
            ctx.incumbent[0].payload["injected"] = True
        yield from ctx.adapter.catalog(ctx.problem)


class CatalogForOwnership:
    cooperative = True

    def __init__(self):
        self.calls = 0

    def generate(self, ctx, budget):
        paths = list(ctx.adapter.catalog(ctx.problem))
        self.calls += 1
        # This fixture has empty/item alternatives per partition. A later bank
        # revision forces the aliasing selector to run again on a real incumbent.
        yield from paths[::2] if self.calls == 1 else paths

    def checkpoint_state(self):
        return {"calls": self.calls}

    def restore_state(self, state):
        self.calls = state["calls"]


class AliasingSelector(EnumeratingSelector):
    def __init__(self):
        super().__init__()
        self.previous = ()
        self.calls = 0

    @property
    def diagnostics(self):
        return {"ownership_test_calls": self.calls}

    def solve(self, ctx, bank, budget, warm_start=()):
        self.calls += 1
        for paths in (ctx.incumbent, warm_start, self.previous):
            if paths:
                paths[0].metrics["value"] = 999
        result = super().solve(ctx, bank, budget, warm_start)
        self.previous = result.selected
        return result


@pytest.mark.parametrize("mutator", ["generator", "selector"])
def test_plugin_aliases_cannot_corrupt_incumbent(mutator, knapsack, registry):
    options = {}
    if mutator == "generator":
        registry.register("generator", "mutator", ContextMutator)
        options["generators"] = (PluginSpec(name="mutator"),)
    else:
        registry.register("selector", "mutator", AliasingSelector)
        # Exercise selector aliasing deterministically, independent of a tiny
        # CP-SAT generation slice's startup time on a shared CI runner.
        registry.register("generator", "catalog_for_ownership", CatalogForOwnership)
        options["generators"] = (PluginSpec(name="catalog_for_ownership"),)
        options["selector"] = PluginSpec(name="mutator")
    result = Optimizer(registry).solve(
        knapsack,
        SolveConfig(time_limit_s=0.25, alpha=6, checkpoint_interval_s=0.04, **options),
        full_budget=True,
    )
    assert result.selected and not result.errors, result.errors
    assert evaluate(knapsack, result.selected, registry) == result.objective
    if mutator == "selector":
        assert result.diagnostics["selector"]["backend"]["ownership_test_calls"] >= 2


@pytest.mark.parametrize("score", [math.nan, math.inf, -math.inf, (), (1, math.nan)])
def test_invalid_rank_does_not_change_bank(score):
    bank = PathBank(["p"], 2)
    first = PathCandidate(partition="p", payload={"v": 1})
    second = PathCandidate(partition="p", payload={"v": 2})
    bank.admit(first, lambda p: True, lambda p: 1)
    before = bank.candidates
    with pytest.raises(ValidationError, match="rank"):
        bank.admit(second, lambda p: True, lambda p: score)
    assert bank.candidates == before
    assert bank.report()["rejected"] == 1


@pytest.mark.parametrize("hook", ["validate", "score"])
def test_candidate_callbacks_cannot_mutate_admitted_decisions(hook):
    bank = PathBank(["p"], 2)
    path = PathCandidate(partition="p", metrics={"value": 1}, payload={"nested": {"v": 1}})

    def corrupt(p):
        p.payload["nested"]["v"] = 2
        return True if hook == "validate" else 1

    with pytest.raises(ValidationError, match="mutated"):
        bank.admit(
            path,
            corrupt if hook == "validate" else lambda p: True,
            corrupt if hook == "score" else lambda p: 1,
        )
    assert bank.active == 0
    assert path.payload == {"nested": {"v": 1}}


def test_protection_reserves_missing_partition_coverage():
    bank = PathBank(["a", "b"], 2)
    with pytest.raises(ConfigurationError, match="protected.*coverage"):
        bank.protect([PathCandidate(partition="a", payload={"v": i}) for i in range(2)])
    assert bank.report()["protected"] == 0


def test_inconsistent_rank_dimensions_are_rejected():
    bank = PathBank(["p"], 2)
    bank.admit(PathCandidate(partition="p", payload={"v": 1}), lambda p: True, lambda p: (1, 2))
    with pytest.raises(ValidationError, match="rank"):
        bank.admit(PathCandidate(partition="p", payload={"v": 2}), lambda p: True, lambda p: 3)
    assert bank.active == 1


class FirstOnly:
    cooperative = True
    stateless = True
    exhausted = True

    def generate(self, ctx, budget):
        yield next(ctx.adapter.catalog(ctx.problem))


class ForeignSelector:
    cooperative = True

    def validate_capabilities(self, problem, registry):
        pass

    def solve(self, ctx, bank, budget, warm_start=()):
        return SelectionResult(
            selected=(list(ctx.adapter.catalog(ctx.problem))[-1],),
            status="OPTIMAL",
            proof_scope="bank",
            phase_optimal=(True,),
        )


def test_selector_must_select_from_current_bank(registry):
    registry.register("generator", "first", FirstOnly)
    registry.register("selector", "foreign", ForeignSelector)
    problem = ProblemSpec(
        id="foreign",
        family="finite",
        partitions=("p",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="value"),)),
        data={
            "candidates": [
                PathCandidate(partition="p", payload={"v": i}, metrics={"value": i}).model_dump()
                for i in [1, 2]
            ]
        },
    )
    result = Optimizer(registry).solve(
        problem,
        SolveConfig(
            time_limit_s=0.5,
            alpha=2,
            generators=(PluginSpec(name="first"),),
            selector=PluginSpec(name="foreign"),
        ),
    )
    assert result.status == Status.ERROR and not result.selected
    assert "current bank" in result.errors[0]
    assert result.proof_scope == "none"


def test_explicit_replan_allows_changed_search_on_same_problem(knapsack, tmp_path):
    checkpoint = tmp_path / "state.json"
    config = SolveConfig(time_limit_s=0.3, alpha=6, checkpoint_path=str(checkpoint))
    Optimizer().solve(knapsack, config)
    assert checkpoint.exists()
    updated = config.model_copy(update={"generators": (PluginSpec(name="sa"),), "seed": 19})
    result = Optimizer().solve(knapsack, updated, resume_from=checkpoint, replan=True)
    assert result.selected and not result.errors
    assert result.objective.raw["value"] == 9


def test_context_supports_adapter_lexicographic_ranks(knapsack, context):
    ctx = context(knapsack)
    ctx.adapter.candidate_score = lambda p, x: (x.metrics["value"], -x.usage.get("weight", 0))
    path = next(ctx.adapter.catalog(knapsack))
    assert ctx.rank(path) == (path.metrics["value"], -path.usage.get("weight", 0))


def test_bank_does_not_retain_callback_aliases():
    bank = PathBank(["p"], 1)
    retained = []

    def score(path):
        retained.append(path)
        return 1

    bank.admit(PathCandidate(partition="p", payload={"v": 1}), lambda p: True, score)
    retained[0].payload["v"] = 999
    assert bank.candidates[0].payload == {"v": 1}


def test_failed_admission_keeps_scores_and_eviction_counts():
    bank = PathBank(["a", "b"], 2)
    a = PathCandidate(partition="a", payload={"v": 2})
    b = PathCandidate(partition="b", payload={"v": 3})
    bank.admit(a, lambda p: True, lambda p: p.payload["v"])
    bank.admit(b, lambda p: True, lambda p: p.payload["v"])
    before = bank.candidates
    assert not bank.admit(
        PathCandidate(partition="a", payload={"v": 1}), lambda p: True, lambda p: p.payload["v"]
    )
    assert bank.candidates == before and bank.counts["evicted"] == 0
    assert bank.admit(
        PathCandidate(partition="a", payload={"v": 4}), lambda p: True, lambda p: p.payload["v"]
    )
    assert bank.counts["evicted"] == 1
    assert {p.payload["v"] for p in bank.candidates} == {3, 4}


def test_reconstruction_cannot_rewrite_selected_paths(knapsack, registry):
    adapter = registry.get("adapter", "finite")
    reconstruct = adapter.reconstruct

    def destructive(problem, selected):
        result = reconstruct(problem, selected)
        selected[0].metrics["value"] = 999
        return result

    adapter.reconstruct = destructive
    result = Optimizer(registry).solve(knapsack, SolveConfig(time_limit_s=0.5, alpha=6))
    assert result.selected and not result.errors
    assert evaluate(knapsack, result.selected, registry) == result.objective


def test_solution_validator_mutation_is_rejected(knapsack, registry):
    adapter = registry.get("adapter", "finite")

    def corrupt(problem, selected, budget):
        selected[0].metrics["value"] = 999
        return []

    adapter.validate_solution = corrupt
    result = Optimizer(registry).solve(knapsack, SolveConfig(time_limit_s=0.5, alpha=6))
    assert result.status == Status.ERROR and not result.selected
    assert "mutated" in result.errors[0]
    assert result.proof_scope == "none"


def test_previous_sdk_profile_requires_recalibration(knapsack):
    from pathopt import CalibrationProfile
    from pathopt.calibration import search_fingerprint
    from pathopt.errors import ProfileMismatch

    config = SolveConfig()
    profile = CalibrationProfile(
        family=knapsack.family,
        semantics=knapsack.semantics,
        search_fingerprint=search_fingerprint(config),
        paths_per_partition=2,
        sdk_version="0.1.0",
    )
    with pytest.raises(ProfileMismatch, match="runtime version changed"):
        profile.check(knapsack, config)
