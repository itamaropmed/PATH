"""Cost-aware allocation, cancellation cleanup and transactional portfolio checkpoints."""

from copy import deepcopy

import pytest

from pathopt import IncumbentFeedback, KPISpec, ObjectiveSpec, PathCandidate, ProblemSpec
from pathopt.budget import Budget
from pathopt.errors import CheckpointError, ConfigurationError, ValidationError
from pathopt.search import PortfolioGenerator


class Clock:
    def __init__(self):
        self.value = 100.0

    def now(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


def setup(context, monkeypatch, *, workers=1, **kwargs):
    import pathopt.search as module

    clock = Clock()
    monkeypatch.setattr(module.time, "monotonic", clock.now)
    paths = [PathCandidate(partition="p", metrics={"gain": i}, payload={"i": i}) for i in (1, 2, 3)]
    problem = ProblemSpec(
        id="effort",
        family="test",
        partitions=("p",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="gain"),)),
        data={"candidates": [p.model_dump() for p in paths]},
    )
    ctx = context(problem)
    closed = []

    class Producer:
        cooperative = stateless = True

        def generate(self, context, budget):
            try:
                clock.advance(0.2)
                yield paths[0]
                clock.advance(0.3)
                yield paths[1]
            finally:
                closed.append(True)

    ctx.registry.register("generator", "produce", Producer)
    generator = PortfolioGenerator(strategies=[{"name": "produce"}], **kwargs)
    return generator, ctx, paths, clock, closed, Budget.seconds(5, workers)


def event(selected, value=10, old=0):
    return IncumbentFeedback(0.1, tuple(selected), (), (value,), (old,))


def test_yield_consumer_time_is_not_charged_to_generator(context, monkeypatch):
    g, ctx, _, clock, closed, budget = setup(context, monkeypatch, workers=3)
    stream = g.generate(ctx, budget)
    next(stream)
    clock.advance(1.0)  # Engine/master/validator time while generator is suspended.
    next(stream)
    with pytest.raises(StopIteration):
        next(stream)
    assert g.elapsed == pytest.approx([0.5])
    assert g.worker_seconds == pytest.approx([1.5])
    assert g.trials == [1] and closed == [True]


def test_early_close_and_child_failure_both_finalize_accounting(context, monkeypatch):
    g, ctx, _, _, closed, budget = setup(context, monkeypatch)
    stream = g.generate(ctx, budget)
    next(stream)
    stream.close()
    assert closed == [True] and g.trials == [1]
    assert g.elapsed == pytest.approx([0.2])

    class Broken:
        cooperative = stateless = True

        def generate(self, ctx, budget):
            raise RuntimeError("failed child")
            yield

    ctx.registry.register("generator", "broken", Broken)
    g = PortfolioGenerator(strategies=[{"name": "broken"}])
    with pytest.raises(RuntimeError, match="failed child"):
        list(g.generate(ctx, budget))
    assert g.trials == [1] and g.rewards == [0]


def test_already_produced_candidate_survives_slice_expiry(context, monkeypatch):
    g, ctx, paths, _, closed, budget = setup(context, monkeypatch)
    budget.deadline = 100.1
    assert list(g.generate(ctx, budget)) == [paths[0]]
    assert closed == [True] and g.trials == [1]


def test_rate_credit_uses_first_improving_phase_and_fixed_scale(context, monkeypatch):
    g, ctx, paths, _, _, budget = setup(
        context, monkeypatch, reward_mode="improvement_rate", phase_scales=[10]
    )
    list(g.generate(ctx, budget))
    g.observe_incumbent(event([paths[0].id], 10, 0))
    assert g.rewards == [0.5]
    g.observe_incumbent(event([paths[1].id], 100, 0))
    assert g.rewards == pytest.approx([0.5 + 100 / 110])
    g.observe_incumbent(event([paths[0].id], -1, 0))
    assert g.credited_events == 2
    before = g.checkpoint_state()
    with pytest.raises(ValidationError):
        g.observe_incumbent(event([paths[0].id], float("nan")))
    assert g.checkpoint_state() == before
    g.phase_scales = (10, 1)
    g.observe_incumbent(IncumbentFeedback(0, (paths[0].id,), (), (2, -100), (1, 100)))
    assert g.rewards[0] == pytest.approx(0.5 + 100 / 110 + 1 / 11)


def test_rate_selection_accounts_for_magnitude_and_worker_allowance():
    g = PortfolioGenerator(
        strategies=[{"name": "a"}, {"name": "b"}],
        reward_mode="improvement_rate",
        phase_scales=[10],
        exploration=0,
    )
    assert g._index([0, 1]) == 0
    g.trials = [1, 0]
    assert g._index([0, 1]) == 1
    g.trials, g.rewards, g.worker_seconds = [1, 1], [0.1, 0.5], [1, 20]
    assert g._index([0, 1]) == 0  # 0.1 per worker-second exceeds 0.025.
    g.worker_seconds = [1, 1]
    assert g._index([0, 1]) == 1


def test_checkpoint_before_first_turn_and_restore_twice_preserve_state(context, monkeypatch):
    g, ctx, _, _, _, budget = setup(context, monkeypatch)
    g.restore_state(g.checkpoint_state())
    list(g.generate(ctx, budget))
    state = g.checkpoint_state()
    g.restore_state(state)
    assert g.checkpoint_state() == state
    state["children"].append({"forged": True})
    assert len(g.checkpoint_state()["children"]) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"trials": [-1]},
        {"rewards": [float("nan")]},
        {"elapsed": []},
        {"worker_seconds": [float("inf")]},
        {"children": []},
        {"recent": ["a", "a"]},
        {"credited_events": 1},
        {"schema_version": 99},
    ],
)
def test_corrupt_checkpoint_is_rejected_transactionally(context, monkeypatch, change):
    g, ctx, _, _, _, budget = setup(context, monkeypatch)
    list(g.generate(ctx, budget))
    before = g.checkpoint_state()
    with pytest.raises(CheckpointError):
        g.restore_state({**deepcopy(before), **change})
    assert g.checkpoint_state() == before


def test_changed_strategy_and_scaling_contracts_cannot_resume():
    a = PortfolioGenerator(strategies=[{"name": "a"}])
    with pytest.raises(CheckpointError, match="configuration"):
        PortfolioGenerator(strategies=[{"name": "b"}]).restore_state(a.checkpoint_state())
    for kwargs in (
        {"reward_mode": "improvement_rate"},
        {"phase_scales": [1]},
        {"reward_mode": "improvement_rate", "phase_scales": [True]},
        {"effort_floor_s": 0},
        {"exploration": True},
    ):
        with pytest.raises(ConfigurationError):
            PortfolioGenerator(**kwargs)


def test_scale_count_is_checked_before_any_generation(context, monkeypatch):
    g, ctx, _, _, _, budget = setup(context, monkeypatch, reward_mode="improvement_rate", phase_scales=[1, 2])
    before = ctx.problem.fingerprint
    with pytest.raises(ConfigurationError, match="ordered phases"):
        list(g.generate(ctx, budget))
    assert g.trials == [0] and g.children is None and ctx.problem.fingerprint == before


@pytest.mark.parametrize("mode", ["novelty", "incumbent"])
def test_legacy_checkpoint_remains_supported_for_legacy_reward_modes(context, monkeypatch, mode):
    g, ctx, _, _, _, budget = setup(context, monkeypatch, reward_mode=mode)
    list(g.generate(ctx, budget))
    legacy = g.checkpoint_state()
    for key in ["schema_version", "configuration", "worker_seconds"]:
        legacy.pop(key)
    g.restore_state(legacy)
    assert g.trials == [1] and g.worker_seconds == g.elapsed


def test_huge_numeric_configuration_and_checkpoint_counts_fail_clearly(context, monkeypatch):
    huge = 10**1000
    for kwargs in (
        {"recent_limit": huge},
        {"exploration": huge},
        {"effort_floor_s": huge},
        {"reward_mode": "improvement_rate", "phase_scales": [huge]},
    ):
        with pytest.raises(ConfigurationError):
            PortfolioGenerator(**kwargs)
    g, ctx, _, _, _, budget = setup(context, monkeypatch)
    list(g.generate(ctx, budget))
    before = g.checkpoint_state()
    for patch in ({"trials": [huge]}, {"rewards": [huge]}, {"feedback_events": huge}):
        with pytest.raises(CheckpointError):
            g.restore_state({**deepcopy(before), **patch})
        assert g.checkpoint_state() == before
