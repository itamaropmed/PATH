import json
import time
from pathlib import Path

import pytest

from pathopt import (
    KPISpec,
    ObjectiveSpec,
    Optimizer,
    PathCandidate,
    PluginSpec,
    ProblemSpec,
    SolutionProposal,
    SolveConfig,
    default_registry,
)
from pathopt.selectors import EnumeratingSelector


class OverlappingGenerator:
    cooperative = True

    def __init__(self, marker):
        self.marker = marker
        self.done = False

    def checkpoint_state(self):
        return {"done": self.done}

    def restore_state(self, state):
        self.done = state["done"]

    def generate(self, ctx, budget):
        if self.done:
            return
        paths = list(ctx.adapter.catalog(ctx.problem))
        yield SolutionProposal(paths=(paths[0],))
        # This succeeds only if a master really runs while generation is active.
        while not Path(self.marker).exists() and not budget.expired:
            time.sleep(0.01)
        if not Path(self.marker).exists():
            raise RuntimeError("master did not overlap generation")
        yield SolutionProposal(paths=(paths[1],))
        self.done = True


class MarkedSelector(EnumeratingSelector):
    def __init__(self, marker):
        super().__init__()
        self.marker = marker

    def solve(self, ctx, bank, budget, warm_start=()):
        Path(self.marker).write_text("started")
        return super().solve(ctx, bank, budget, warm_start)


def problem():
    paths = [PathCandidate(partition="a", metrics={"gain": v}, payload={"v": v}) for v in [0, 5, 6]]
    return ProblemSpec(
        id="async",
        family="test",
        partitions=("a",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="gain"),)),
        data={"candidates": [p.model_dump() for p in paths]},
    ), paths


def test_master_runs_concurrently_with_generation_and_respects_total_workers(tmp_path):
    p, _ = problem()
    registry = default_registry()
    marker = str(tmp_path / "master")
    registry.register("generator", "overlap", OverlappingGenerator)
    registry.register("selector", "marked", MarkedSelector)
    result = Optimizer(registry).solve(
        p,
        SolveConfig(
            time_limit_s=5,
            workers=4,
            alpha=2,
            scheduler="asynchronous",
            checkpoint_interval_s=3,
            generators=(PluginSpec(name="overlap", parameters={"marker": marker}),),
            selector=PluginSpec(name="marked", parameters={"marker": marker}),
        ),
    )
    assert result.selected and result.objective.value == 5 and not result.errors, result.errors
    stats = result.diagnostics["scheduler"]
    assert stats["completed"] >= 1 and stats["submitted"] >= stats["completed"]
    assert stats["generation_workers"] + stats["master_workers"] + stats["orchestration_workers"] == 4


def test_async_scheduler_requires_budget_for_both_jobs_and_orchestration():
    with pytest.raises(ValueError):
        SolveConfig(scheduler="asynchronous", workers=2)
    with pytest.raises(ValueError):
        SolveConfig(scheduler="asynchronous", workers=4, master_workers=3)


class StaleGenerator:
    cooperative = True

    def __init__(self, marker):
        self.marker = marker
        self.stage = 0

    def checkpoint_state(self):
        return {"stage": self.stage}

    def restore_state(self, state):
        self.stage = state["stage"]

    def generate(self, ctx, budget):
        paths = list(ctx.adapter.catalog(ctx.problem))
        if self.stage == 0:
            self.stage = 1
            yield SolutionProposal(paths=(paths[0],))
            return
        if self.stage == 1:
            if not Path(self.marker).exists():
                return
            self.stage = 2
            yield paths[1]
        if self.stage == 2:
            while not budget.expired:
                try:
                    ready = json.loads(Path(self.marker).read_text()) >= 2
                except OSError, ValueError:
                    ready = False
                if ready:
                    break
                yield paths[1]
                time.sleep(0.01)
            if budget.expired:
                return
            yield paths[2]
            Path(self.marker + ".evicted").write_text("done")
            self.stage = 3


class StaleSelector(EnumeratingSelector):
    def __init__(self, marker):
        super().__init__()
        self.marker = marker
        self.calls = 0

    def solve(self, ctx, bank, budget, warm_start=()):
        self.calls += 1
        Path(self.marker).write_text(str(self.calls))
        if self.calls == 2:
            while not Path(self.marker + ".evicted").exists() and not budget.expired:
                time.sleep(0.01)
        return super().solve(ctx, bank, budget, warm_start)


def test_stale_master_solution_is_revalidated_and_reinserted_after_eviction(tmp_path, monkeypatch):
    import pathopt.engine as engine

    def solve_owned_snapshot(selector, context, budget, kind, bank=(), warm=()):
        assert kind == "selector"
        return selector, selector.solve(context, bank, budget, warm)

    # This test concerns stale snapshot admission, not spawn latency. The engine
    # still deep-copies each submitted selector/context and runs it concurrently.
    # Real process isolation/startup is exercised by the overlap/isolation tests.
    monkeypatch.setattr(engine, "isolated_call", solve_owned_snapshot)
    p, _ = problem()
    registry = default_registry()
    marker = str(tmp_path / "stale")
    registry.register("generator", "stale_gen", StaleGenerator)
    registry.register("selector", "stale_sel", StaleSelector)
    result = Optimizer(registry).solve(
        p,
        SolveConfig(
            time_limit_s=8,
            workers=4,
            alpha=2,
            scheduler="asynchronous",
            checkpoint_interval_s=4,
            generators=(PluginSpec(name="stale_gen", parameters={"marker": marker}),),
            selector=PluginSpec(name="stale_sel", parameters={"marker": marker}),
        ),
        full_budget=True,
        stop_when=lambda elapsed, paths, report: report.value >= 5,
    )
    assert not result.errors, result.errors
    assert result.selected and result.objective.value >= 5
    assert result.diagnostics["scheduler"]["reinserted_solutions"] >= 1


class ForgingSelector:
    def validate_capabilities(self, problem, registry):
        pass

    def solve(self, ctx, bank, budget, warm_start=()):
        from pathopt.models import SelectionResult

        # A valid catalog node that the submitted bank never contained.
        return SelectionResult(
            selected=(list(ctx.adapter.catalog(ctx.problem))[-1],), status="OPTIMAL", proof_scope="bank"
        )


class SeedThenWait:
    cooperative = True

    def generate(self, ctx, budget):
        yield SolutionProposal(paths=(list(ctx.adapter.catalog(ctx.problem))[0],))
        while not budget.expired:
            yield list(ctx.adapter.catalog(ctx.problem))[0]
            time.sleep(0.02)


def test_async_rejects_selector_nodes_outside_submitted_bank_and_retains_incumbent():
    p, _ = problem()
    registry = default_registry()
    registry.register("generator", "waiting", SeedThenWait)
    registry.register("selector", "forging", ForgingSelector)
    result = Optimizer(registry).solve(
        p,
        SolveConfig(
            time_limit_s=4,
            workers=4,
            scheduler="asynchronous",
            checkpoint_interval_s=2,
            generators=(PluginSpec(name="waiting"),),
            selector=PluginSpec(name="forging"),
        ),
    )
    assert result.status == "ERROR"
    assert result.objective.value == 0
    assert result.proof_scope == "none"
    assert any("outside its submitted bank" in e for e in result.errors)


class SeedAndCandidates:
    cooperative = True
    stateless = True
    exhausted = True

    def generate(self, ctx, budget):
        paths = list(ctx.adapter.catalog(ctx.problem))
        yield SolutionProposal(paths=(paths[0],))
        yield from paths[1:]


class OnceExpiredSelector(EnumeratingSelector):
    def __init__(self):
        super().__init__()
        self.calls = 0
        self.allowances = []

    def solve(self, ctx, bank, budget, warm_start=()):
        from pathopt.errors import BudgetExpired

        self.calls += 1
        self.allowances.append(budget.remaining)
        if self.calls == 1:
            raise BudgetExpired("selection slice ended, not the overall solve")
        return super().solve(ctx, bank, budget, warm_start)


def test_checkpointed_selection_slice_expiry_retries_with_more_budget_and_retains_incumbent():
    p, _ = problem()
    registry = default_registry()
    registry.register("generator", "seed_candidates", SeedAndCandidates)
    selector = OnceExpiredSelector()
    registry.register("selector", "once_expired", lambda: selector)
    result = Optimizer(registry).solve(
        p,
        SolveConfig(
            time_limit_s=1,
            checkpoint_interval_s=0.1,
            generators=(PluginSpec(name="seed_candidates"),),
            selector=PluginSpec(name="once_expired"),
        ),
    )
    assert result.objective.value == 6 and not result.errors, result.errors
    assert result.diagnostics["selection_slice_timeouts"] == 1
    assert selector.calls >= 2 and selector.allowances[1] > 1.5 * selector.allowances[0]
    assert result.proof_scope == "bank" and result.stop_reason == "generator_exhausted"
