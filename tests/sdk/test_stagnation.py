"""Search diversification preserves feasible incumbents and checkpoint semantics."""

import random
from types import SimpleNamespace

import pytest

from pathopt import ExecutionMode as M, ModeScheduleModel as S, ModeTask as T, PathCandidate
from pathopt.budget import Budget
from pathopt.errors import CheckpointError, ConfigurationError
from pathopt.mode_schedule import ModeAdapter, ModeCPGenerator
from pathopt.schedule_templates import parallel_machines
from pathopt.search import TabuGenerator


def test_mode_stalls_expand_release_all_then_shrink_on_improvement():
    data = parallel_machines([1] * 10, 2)
    adapter = ModeAdapter(data)
    warm = [(0, i) for i in range(10)]
    generator = ModeCPGenerator(adaptive=True, patience=1)
    sizes = []
    for turn in range(1, 5):
        generator.round = turn
        sizes.append(len(generator.relaxed_blocks(adapter, warm, random.Random(turn))))
    assert sizes == [2, 4, 7, 10]
    improved = [(i % 2, i // 2) for i in range(10)]
    generator.round = 5
    assert len(generator.relaxed_blocks(adapter, improved, random.Random(5))) == 2
    assert generator.stalls == 0 and generator.best == 5
    restored = ModeCPGenerator(adaptive=True, patience=1)
    restored.restore_state(generator.checkpoint_state())
    assert restored.diagnostics == generator.diagnostics
    with pytest.raises(CheckpointError):
        ModeCPGenerator().restore_state(generator.checkpoint_state())


def test_adaptive_mode_search_improves_feasible_schedule_without_claiming_proof():
    data = S(
        tasks=tuple(
            T(id=k, modes=(M(duration=2, demands={"r": 1}), M(duration=2, demands={"q": 1})))
            for k in ["a", "b", "c"]
        ),
        capacities={"r": 1, "q": 1},
        precedence=(("a", "c"),),
    )
    adapter = ModeAdapter(data)
    warm = [(0, 0), (0, 2), (0, 4)]
    generator = ModeCPGenerator(adaptive=True)
    generator.round = 3  # Periodic full release; no incumbent fixing should survive.
    ctx = SimpleNamespace(adapter=adapter, problem=None, incumbent=adapter.split(warm), rng=random.Random(0))
    proposals = list(generator.generate(ctx, Budget.seconds(2)))
    assert proposals
    for proposal in proposals:
        points = adapter.reconstruct(None, proposal.paths)
        assert data.evaluate(points) < data.evaluate(warm)
    assert data.evaluate(warm) == 6  # Input incumbent is owned by the caller.


def test_tabu_restarts_escape_a_disconnected_local_neighborhood_and_keep_best():
    low = PathCandidate(partition="x", metrics={"g": 1})
    high = PathCandidate(partition="x", metrics={"g": 9})
    draws = iter([low, high, low, low])
    adapter = SimpleNamespace(
        random_candidate=lambda *a: next(draws), mutate=lambda p, old, rng: old, repair=lambda p, x, rng: x
    )
    ctx = SimpleNamespace(
        adapter=adapter,
        problem=SimpleNamespace(partitions=("x",)),
        bank=(),
        rng=random.Random(0),
        valid=lambda p: True,
        rank=lambda p: (p.metrics["g"],),
    )
    generator = TabuGenerator(batch_size=1, neighbors=1, restart_after=1)
    list(generator.generate(ctx, Budget.seconds(1)))
    second = list(generator.generate(ctx, Budget.seconds(1)))
    assert any(p.id == high.id for p in second)
    list(generator.generate(ctx, Budget.seconds(1)))
    assert generator.best["x"].id == high.id
    assert generator.diagnostics["restart_attempts"] >= 1
    restored = TabuGenerator(batch_size=1, neighbors=1, restart_after=1)
    restored.restore_state(generator.checkpoint_state())
    assert restored.checkpoint_state() == generator.checkpoint_state()
    with pytest.raises(CheckpointError):
        TabuGenerator().restore_state(generator.checkpoint_state())


@pytest.mark.parametrize("kwargs", [{"adaptive": 1}, {"patience": 0}, {"patience": True}])
def test_invalid_mode_policy_is_rejected(kwargs):
    with pytest.raises(ConfigurationError):
        ModeCPGenerator(**kwargs)


@pytest.mark.parametrize("value", [-1, True, 1.5])
def test_invalid_tabu_restart_policy_is_rejected(value):
    with pytest.raises(ConfigurationError):
        TabuGenerator(restart_after=value)


def test_joint_time_repair_can_move_fixed_mode_blocks():
    from pathopt.schedule_templates import flexible_jobs

    data = flexible_jobs([[[(0, 2)], [(0, 1)]], [[(0, 2), (1, 2)]]], 2)
    adapter = ModeAdapter(data)
    warm = [(0, 2), (0, 4), (0, 0)]
    ctx = SimpleNamespace(adapter=adapter, problem=None, incumbent=adapter.split(warm), rng=random.Random(1))
    fixed = ModeCPGenerator(adaptive=True)
    movable = ModeCPGenerator(adaptive=True, fix_starts=False)
    for generator in [fixed, movable]:
        generator.relaxed_blocks = lambda *args: {"job1"}
    assert list(fixed.generate(ctx, Budget.seconds(2))) == []
    proposals = list(movable.generate(ctx, Budget.seconds(2)))
    assert proposals and min(data.evaluate(adapter.reconstruct(None, p.paths)) for p in proposals) == 3
    with pytest.raises(CheckpointError):
        fixed.restore_state(movable.checkpoint_state())
