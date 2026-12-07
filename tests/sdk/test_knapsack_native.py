import itertools
import os
import random
from pathlib import Path

import pytest

from pathopt import KnapsackModel, read_knapsack
from pathopt.errors import ValidationError


@pytest.fixture
def binary():
    p = Path(
        os.environ.get(
            "PATHOPT_KNAPSACK_BIN",
            Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-knapsack",
        )
    )
    if not p.is_file():
        pytest.skip("build native knapsack executable")
    return str(p)


def test_native_and_bank_match_exhaustive_original_problem(binary):
    rng = random.Random(1703)
    for _ in range(12):
        model = KnapsackModel(
            weights=tuple(rng.randrange(10) for _ in range(8)),
            values=tuple(rng.randrange(16) for _ in range(8)),
            capacity=rng.randrange(25),
            block_size=3,
        )
        optimum = max(
            sum(model.values[i] for i in range(8) if bits[i])
            for bits in itertools.product((0, 1), repeat=8)
            if sum(model.weights[i] for i in range(8) if bits[i]) <= model.capacity
        )
        result = model.solve(2, workers=1, initial=[], executable=binary)
        assert not result.errors and model.evaluate(result.solution) == optimum
        assert result.proof_scope == "global" and result.bound == optimum


def test_block_validation_checks_original_metrics_capacity_and_coverage():
    from pathopt import default_registry

    model = KnapsackModel(weights=(2, 3, 4), values=(4, 5, 7), capacity=5, block_size=2)
    problem, adapter = model.problem(default_registry())
    paths = adapter.split([0, 1])
    assert adapter.validate_candidate(problem, paths[0]) == []
    wrong = paths[0].model_copy(update={"metrics": {"profit": 1000}})
    assert adapter.validate_candidate(problem, wrong)
    wrong = paths[0].model_copy(update={"payload": {"selected": [0, 0]}})
    assert adapter.validate_candidate(problem, wrong)
    with pytest.raises(ValidationError):
        model.evaluate([0, 2])
    from pathopt.budget import Budget

    assert adapter.validate_solution(problem, paths[:1], Budget.seconds(1))


def test_reader_rejects_truncation_extra_data_and_bad_values(tmp_path):
    p = tmp_path / "instance.in"
    p.write_text("3\n2 3 4\n4 5 7\n5\n")
    assert read_knapsack(p).evaluate([0, 1]) == 9
    for text in ("3 2 3", "1 -1 2 5", "1 1 2 5 99"):
        p.write_text(text)
        with pytest.raises(ValueError):
            read_knapsack(p)


def test_empty_and_zero_weight_instances(binary):
    for model, expected in (
        (KnapsackModel(weights=(), values=(), capacity=0), 0),
        (KnapsackModel(weights=(0, 0, 4), values=(3, 5, 10), capacity=0), 8),
    ):
        r = model.solve(2, executable=binary)
        assert not r.errors and model.evaluate(r.solution) == expected and r.proof_scope == "global"


def test_native_wrong_objective_is_rejected(binary, monkeypatch):
    import pathopt.knapsack as module

    monkeypatch.setattr(
        module,
        "json_request",
        lambda *a: {
            "schema_version": 1,
            "selected": [0],
            "objective": 99,
            "upper_bound": 99,
            "complete": True,
            "algorithm": "capacity_dp",
        },
    )
    r = KnapsackModel(weights=(1,), values=(2,), capacity=1).solve(1, executable=binary)
    assert r.errors and r.proof_scope != "global"


def test_completed_native_solution_is_retried_if_consumer_drops_expired_yield(binary, monkeypatch):
    import random
    from types import SimpleNamespace
    from pathopt import default_registry
    from pathopt.budget import Budget
    import pathopt.knapsack as module

    model = KnapsackModel(weights=(2, 3), values=(4, 7), capacity=3, block_size=1)
    problem, adapter = model.problem(default_registry())
    ctx = SimpleNamespace(adapter=adapter, problem=problem, incumbent=adapter.split([]), rng=random.Random(0))
    monkeypatch.setattr(
        module,
        "json_request",
        lambda *a: {
            "schema_version": 1,
            "selected": [1],
            "objective": 7,
            "upper_bound": 7,
            "complete": True,
            "algorithm": "capacity_dp",
        },
    )
    generator = module.NativeKnapsackGenerator(model, [], binary)
    first = generator.generate(ctx, Budget.seconds(1))
    next(first)
    proposal = next(first)
    assert model.evaluate(adapter.reconstruct(problem, proposal.paths)) == 7
    first.close()  # Scheduling slice expired before the SDK admitted this proposal.
    assert generator.complete and not generator.exhausted
    second = generator.generate(ctx, Budget.seconds(1))
    retry = next(second)
    assert model.evaluate(adapter.reconstruct(problem, retry.paths)) == 7
    with pytest.raises(StopIteration):
        next(second)
    assert generator.exhausted and generator.calls == 1


def test_knapsack_checkpoint_does_not_reuse_a_serialized_proof(binary):
    from pathopt.knapsack import NativeKnapsackGenerator
    from pathopt.errors import CheckpointError

    model = KnapsackModel(weights=(2,), values=(4,), capacity=2)
    gen = NativeKnapsackGenerator(model, [0], binary)
    state = gen.checkpoint_state()
    state.update(complete=True, upper_bound=4)
    gen.restore_state(state)
    assert not gen.complete and not gen.exhausted and gen.upper_bound is None
    state["selected"] = [1]
    with pytest.raises(CheckpointError):
        gen.restore_state(state)
