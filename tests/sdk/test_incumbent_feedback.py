"""Global improvement credit must come from validated assembled solutions, not local scores."""

from dataclasses import FrozenInstanceError

import pytest

from pathopt import (
    IncumbentFeedback,
    KPISpec,
    ObjectiveSpec,
    Optimizer,
    PathCandidate,
    PluginSpec,
    ProblemSpec,
    SolveConfig,
    SolutionProposal,
    default_registry,
)
from pathopt.budget import Budget
from pathopt.errors import CheckpointError
from pathopt.search import PortfolioGenerator


def feedback(selected, previous=(), values=(10,), old=(0,)):
    return IncumbentFeedback(0.1, tuple(selected), tuple(previous), values, old)


def setup_portfolio(context, *, mode="incumbent", limit=8):
    paths = [PathCandidate(partition="p", payload={"v": v}, metrics={"gain": v}) for v in (0, 5, 10)]
    problem = ProblemSpec(
        id="credit",
        family="test",
        partitions=("p",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="gain"),)),
        data={"candidates": [p.model_dump() for p in paths]},
    )
    ctx = context(problem)

    class Low:
        cooperative = stateless = True

        def generate(self, ctx, budget):
            yield paths[0]
            yield paths[1]

    class High:
        cooperative = stateless = True

        def generate(self, ctx, budget):
            yield paths[2]

    ctx.registry.register("generator", "low", Low)
    ctx.registry.register("generator", "high", High)
    g = PortfolioGenerator(
        strategies=[{"name": "low"}, {"name": "high"}], reward_mode=mode, exploration=0, recent_limit=limit
    )
    return g, ctx, paths


def test_novelty_is_not_improvement_credit(context):
    g, ctx, paths = setup_portfolio(context)
    list(g.generate(ctx, Budget.seconds(1)))
    list(g.generate(ctx, Budget.seconds(1)))
    assert g.rewards == [0, 0]
    g.observe_incumbent(feedback([paths[2].id], [paths[0].id]))
    assert g.rewards == [0, 1]
    list(g.generate(ctx, Budget.seconds(1)))
    assert g.trials == [1, 2]  # More novel but unhelpful candidates do not get the next exploitation slot.


def test_unselected_tied_or_worse_solutions_do_not_get_credit(context):
    g, ctx, paths = setup_portfolio(context)
    list(g.generate(ctx, Budget.seconds(1)))
    g.observe_incumbent(feedback(["external"]))
    g.observe_incumbent(feedback([paths[1].id], values=(0,), old=(0,)))
    g.observe_incumbent(feedback([paths[1].id], values=(-1,), old=(0,)))
    g.observe_incumbent(feedback([paths[1].id], [paths[1].id]))
    assert g.rewards == [0, 0] and g.credited_events == 0


def test_lexicographic_priority_and_split_credit(context):
    g, ctx, paths = setup_portfolio(context)
    list(g.generate(ctx, Budget.seconds(1)))
    list(g.generate(ctx, Budget.seconds(1)))
    g.observe_incumbent(feedback([paths[1].id, paths[2].id], values=(2, -100), old=(1, 100)))
    assert g.rewards == [0.5, 0.5]
    g.observe_incumbent(feedback([paths[0].id], values=(1, 1e6), old=(2, -100)))
    assert g.rewards == [0.5, 0.5]


def test_attribution_is_bounded_and_checkpointed(context):
    g, ctx, paths = setup_portfolio(context, limit=1)
    list(g.generate(ctx, Budget.seconds(1)))
    list(g.generate(ctx, Budget.seconds(1)))
    assert list(g.owners) == [paths[2].id]
    g.observe_incumbent(feedback([paths[2].id]))
    state = g.checkpoint_state()
    restored = PortfolioGenerator(
        strategies=[{"name": "low"}, {"name": "high"}], reward_mode="incumbent", exploration=0, recent_limit=1
    )
    restored.restore_state(state)
    assert restored.rewards == g.rewards and restored.owners == g.owners
    assert restored.credited_events == 1
    list(restored.generate(ctx, Budget.seconds(1)))
    assert restored.trials == [1, 2]
    with pytest.raises(CheckpointError, match="policy changed"):
        PortfolioGenerator(strategies=[{"name": "low"}, {"name": "high"}]).restore_state(state)


def test_novelty_policy_stays_backward_compatible(context):
    g, ctx, _ = setup_portfolio(context, mode="novelty")
    list(g.generate(ctx, Budget.seconds(1)))
    assert g.rewards == [1, 0] and not g.owners


class RecordingGenerator:
    cooperative = True
    stateless = True

    def __init__(self, proposals=False, fail_feedback=False):
        self.proposals, self.fail_feedback = proposals, fail_feedback
        self.events = []
        self.exhausted = False

    def generate(self, ctx, budget):
        for p in ctx.adapter.catalog(ctx.problem):
            yield SolutionProposal(paths=(p,)) if self.proposals else p
        self.exhausted = True

    def observe_incumbent(self, event):
        assert isinstance(event, IncumbentFeedback)
        assert all(isinstance(x, str) for x in event.selected_ids)
        with pytest.raises(FrozenInstanceError):
            event.phase_values = (1e99,)
        self.events.append(event)
        if self.fail_feedback:
            raise RuntimeError("observer failed")

    @property
    def diagnostics(self):
        return {
            "events": len(self.events),
            "last_phases": list(self.events[-1].phase_values) if self.events else [],
        }


def problem():
    paths = [PathCandidate(partition="p", payload={"v": v}, metrics={"gain": v}) for v in (0, 5, 10)]
    return ProblemSpec(
        id="events",
        family="test",
        partitions=("p",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="gain"),)),
        data={"candidates": [p.model_dump() for p in paths]},
    )


@pytest.mark.parametrize("proposals", [False, True])
def test_engine_feedback_from_master_and_complete_proposals(proposals):
    registry = default_registry().register("generator", "record", RecordingGenerator)
    result = Optimizer(registry).solve(
        problem(),
        SolveConfig(
            time_limit_s=1,
            alpha=3,
            generators=(PluginSpec(name="record", parameters={"proposals": proposals}),),
            selector=PluginSpec(name="enumerate"),
        ),
    )
    assert not result.errors and result.objective.value == 10
    assert result.diagnostics["0"]["events"] == (3 if proposals else 1)
    assert result.diagnostics["0"]["last_phases"] == [10]


def test_feedback_failure_preserves_independently_validated_incumbent():
    registry = default_registry().register("generator", "record", RecordingGenerator)
    result = Optimizer(registry).solve(
        problem(),
        SolveConfig(
            time_limit_s=1,
            alpha=3,
            generators=(PluginSpec(name="record", parameters={"proposals": True, "fail_feedback": True}),),
        ),
    )
    assert result.selected and result.objective.value == 0
    assert any("observer failed" in e for e in result.errors)
    assert result.proof_scope == "none"


def test_nonadditive_objective_credit_uses_complete_selection():
    # Local gain suggests high, but the assembled global evaluator prefers zero.
    class Global:
        def evaluate(self, problem, selected, parameters):
            return 100 if selected[0].metrics["gain"] == 0 else -100

    p = problem().model_copy(
        update={"objective": ObjectiveSpec(kpis=(KPISpec(id="global", scope="global", plugin="global"),))}
    )
    registry = (
        default_registry()
        .register("metric", "global", Global())
        .register("generator", "record", RecordingGenerator)
    )
    result = Optimizer(registry).solve(
        p,
        SolveConfig(
            time_limit_s=1,
            alpha=3,
            generators=(PluginSpec(name="record", parameters={"proposals": True}),),
            selector=PluginSpec(name="enumerate"),
        ),
    )
    assert not result.errors and result.objective.value == 100
    assert result.diagnostics["0"]["events"] == 1


def test_portfolio_receives_actual_engine_incumbent_credit(context):
    g, ctx, _ = setup_portfolio(context)
    ctx.registry.register("generator", "owned_portfolio", lambda: g)
    result = Optimizer(ctx.registry).solve(
        ctx.problem,
        SolveConfig(
            time_limit_s=0.6,
            alpha=3,
            generators=(PluginSpec(name="owned_portfolio"),),
            selector=PluginSpec(name="enumerate"),
        ),
    )
    assert not result.errors and result.objective.value == 10
    assert result.diagnostics["0"]["reward_mode"] == "incumbent"
    assert result.diagnostics["0"]["credited_events"] == 2
    assert g.rewards == [1, 1]


def test_asynchronous_master_delivers_validated_feedback():
    registry = default_registry().register("generator", "record", RecordingGenerator)
    result = Optimizer(registry).solve(
        problem(),
        SolveConfig(
            time_limit_s=4,
            alpha=3,
            workers=4,
            scheduler="asynchronous",
            checkpoint_interval_s=0.5,
            generators=(PluginSpec(name="record"),),
            selector=PluginSpec(name="enumerate"),
        ),
    )
    assert not result.errors and result.objective.value == 10
    assert 1 <= result.diagnostics["0"]["events"] <= 3
    assert result.diagnostics["0"]["last_phases"] == [10]
    assert result.diagnostics["scheduler"]["completed"] >= 1


def test_credit_matches_engine_numerical_phase_tolerance(context):
    g, ctx, paths = setup_portfolio(context)
    list(g.generate(ctx, Budget.seconds(1)))
    g.observe_incumbent(feedback([paths[1].id], values=(1 - 1e-10, 2), old=(1, 1)))
    assert g.rewards == [1, 0]
    g.observe_incumbent(feedback([paths[0].id], values=(1 - 1e-5, 1e6), old=(1, 1)))
    assert g.rewards == [1, 0]
