import itertools
import os
from pathlib import Path

import pytest

from pathopt import PluginSpec
from pathopt.budget import Budget
from pathopt.errors import (
    BudgetExpired,
    CheckpointError,
    ConfigurationError,
    UnsupportedFeature,
    ValidationError,
)
from pathopt.jobshop_native import JobShopNativeGenerator, decode_orders, native_jobshop, structure
from pathopt.schedule_templates import flexible_jobs


@pytest.fixture
def binary():
    p = Path(
        os.environ.get(
            "PATHOPT_JOBSHOP_BIN",
            Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-jobshop",
        )
    )
    if not p.is_file():
        pytest.skip("build native job-shop executable")
    return str(p)


def tiny():
    return flexible_jobs([[[(0, 2)], [(1, 1)]], [[(1, 2)], [(0, 1)]]], 2)


def test_order_decoder_matches_independent_tiny_optimum():
    data = tiny()
    values = []
    for a in itertools.permutations([0, 3]):
        for b in itertools.permutations([1, 2]):
            try:
                points = decode_orders(data, [a, b])
            except ValidationError:
                continue
            values.append(data.evaluate(points))
    # Two operations on each machine require at least three units; the parallel jobs attain it.
    assert min(values) == 3
    with pytest.raises(ValidationError, match="cycle"):
        decode_orders(data, [[3, 0], [1, 2]])
    for orders in ([[0, 0], [1, 2]], [[0, 1], [2, 3]], [[False, 3], [2, 1]]):
        with pytest.raises(ValidationError):
            decode_orders(data, orders)


def test_native_generator_refuses_flexible_machine_variants():
    data = flexible_jobs([[[(0, 2), (1, 2)]]], 2)
    with pytest.raises(UnsupportedFeature):
        structure(data)
    fixed = tiny()
    changed = fixed.model_copy(update={"capacities": {"m0": 2, "m1": 1}})
    with pytest.raises(UnsupportedFeature):
        structure(changed)


def test_native_response_is_independently_validated(binary, monkeypatch):
    import pathopt.jobshop_native as module

    warm = [(0, 0), (0, 4), (0, 2), (0, 5)]
    monkeypatch.setattr(
        module,
        "json_request",
        lambda *a: {
            "schema_version": 1,
            "iterations": 1,
            "improvements": [{"orders": [[0, 3], [2, 1]], "objective": 2}],
        },
    )
    with pytest.raises(ValidationError, match="score"):
        native_jobshop(tiny(), warm, Budget.seconds(1), 0, executable=binary)


@pytest.mark.parametrize("policy", ["adjacent", "critical_blocks", "critical_boundary"])
def test_native_search_and_sdk_paths_reach_known_optimum(binary, policy):
    data = tiny()
    warm = [(0, 0), (0, 4), (0, 2), (0, 5)]
    points, iterations = native_jobshop(data, warm, Budget.seconds(2), 0, executable=binary, policy=policy)
    assert data.evaluate(points) == 3 and iterations >= 0
    result = data.solve(
        3,
        workers=2,
        initial=warm,
        generators=(
            PluginSpec(
                name="mode_schedule_jobshop_native", parameters={"executable": binary, "policy": policy}
            ),
        ),
        capture_hypergraph=True,
    )
    assert result.selected and not result.errors
    assert result.objective.raw["makespan"] == 3 and result.hypergraph["nodes"]
    assert data.evaluate(warm) == 6
    with pytest.raises(BudgetExpired):
        native_jobshop(data, warm, Budget.seconds(0), 0, executable=binary)
    with pytest.raises(ConfigurationError):
        data.solve(
            1,
            native_flow=True,
            generators=(
                PluginSpec(
                    name="mode_schedule_jobshop_native", parameters={"executable": binary, "policy": policy}
                ),
            ),
        )


def test_native_policy_checkpoint_validation(binary):
    generator = JobShopNativeGenerator(executable=binary)
    other = JobShopNativeGenerator(executable=binary)
    other.restore_state(generator.checkpoint_state())
    assert other.diagnostics == generator.diagnostics
    with pytest.raises(CheckpointError):
        JobShopNativeGenerator(executable=binary, warmup_seconds=1).restore_state(
            generator.checkpoint_state()
        )
    with pytest.raises(CheckpointError):
        JobShopNativeGenerator(executable=binary, policy="critical_blocks").restore_state(
            generator.checkpoint_state()
        )
    with pytest.raises(ConfigurationError):
        JobShopNativeGenerator(executable=binary, policy="unknown")
    for value in (0, True, float("nan")):
        with pytest.raises(ConfigurationError):
            JobShopNativeGenerator(executable=binary, warmup_seconds=value)


@pytest.mark.parametrize("change", ["release", "deadline", "consumption", "permutation"])
def test_search_rejects_unencoded_rules(change):
    data = tiny()
    if change in ("release", "deadline"):
        field = {"release": 1} if change == "release" else {"latest_end": 10}
        data = data.model_copy(update={"tasks": (data.tasks[0].model_copy(update=field), *data.tasks[1:])})
    elif change == "consumption":
        mode = data.tasks[0].modes[0].model_copy(update={"consumption": {"fuel": 1}})
        data = data.model_copy(
            update={
                "tasks": (data.tasks[0].model_copy(update={"modes": (mode,)}), *data.tasks[1:]),
                "budgets": {"fuel": 2},
            }
        )
    else:
        data = data.model_copy(update={"permutation_groups": (("j0:o0", "j1:o1"),)})
    with pytest.raises(UnsupportedFeature):
        structure(data)


def test_jobshop_parallel_seeds_each_receive_one_worker(binary, monkeypatch):
    import random
    import threading
    from types import SimpleNamespace
    from pathopt.mode_schedule import ModeAdapter
    import pathopt.jobshop_native as module

    data = tiny()
    adapter = ModeAdapter(data)
    warm = [(0, 0), (0, 4), (0, 2), (0, 5)]
    counts = []
    lock = threading.Lock()

    def fake_native(model, initial, budget, seed, *, executable):
        with lock:
            counts.append(budget.workers)
        return list(initial), 1

    monkeypatch.setattr(module, "native_jobshop", fake_native)
    ctx = SimpleNamespace(adapter=adapter, problem=None, incumbent=adapter.split(warm), rng=random.Random(0))
    generator = JobShopNativeGenerator(executable=binary)
    proposals = list(generator.generate(ctx, Budget.seconds(2, 3)))
    assert counts == [1, 1, 1] and generator.iterations == 3
    assert data.evaluate(adapter.reconstruct(None, proposals[0].paths)) == 6
