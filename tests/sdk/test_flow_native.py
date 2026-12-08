import random
import shutil
from pathlib import Path

import pytest

from pathopt.budget import Budget
from pathopt.errors import UnsupportedFeature, ValidationError
from pathopt.flow_native import native_flow
from pathopt.flow_search import completion
from pathopt.schedule_templates import flow_shop, parallel_machines


@pytest.fixture(scope="module")
def flow_binary():
    root = Path(__file__).resolve().parents[2]
    binary = root / "native/pathopt-core/target/release/pathopt-flow"
    if not binary.exists():
        if shutil.which("cargo"):
            pytest.fail("build the native executables before the integration suite")
        pytest.skip("native flow executable not built")
    return binary


def test_native_parallel_search_matches_independent_tiny_optimum(flow_binary):
    data = flow_shop([[2, 1], [1, 2]])
    result = native_flow(data, [0, 1], Budget.seconds(2, workers=2), 7, executable=flow_binary)
    assert result["improvements"][-1]["objective"] == 4
    assert result["proof_scope"] == "none"
    assert result["workers"] == 2


def test_native_search_validates_random_shapes_and_zero_durations(flow_binary):
    rng = random.Random(19)
    for jobs, machines in [(1, 1), (5, 2), (8, 4), (3, 5)]:
        times = [[rng.randrange(0, 8) for _ in range(machines)] for _ in range(jobs)]
        data = flow_shop(times)
        order = list(range(jobs))
        result = native_flow(data, order, Budget.seconds(1, workers=2), 1, executable=flow_binary)
        assert result["improvements"][-1]["objective"] <= completion(times, order)


def test_native_flow_runs_through_real_bank_and_master(flow_binary):
    data = flow_shop([[2, 1], [1, 2]])
    result = data.solve(
        seconds=2,
        workers=4,
        continuous=True,
        native_flow=True,
        native_executable=str(flow_binary),
        capture_hypergraph=True,
    )
    assert result.solution is not None and data.evaluate(result.solution) == 4
    assert not result.errors
    assert result.hypergraph
    assert result.proof_scope in ("none", "bank")


def test_native_flow_refuses_variant_rules(flow_binary):
    data = parallel_machines([1, 2], 2)
    with pytest.raises(UnsupportedFeature):
        data.solve(seconds=1, native_flow=True, native_executable=str(flow_binary))


def test_native_flow_rejects_fabricated_solver_scores(monkeypatch, flow_binary):
    import pathopt.flow_native as bridge

    monkeypatch.setattr(
        bridge,
        "json_request",
        lambda *_: {
            "schema_version": 1,
            "workers": 1,
            "proof_scope": "none",
            "iterations": 1,
            "improvements": [{"order": [1, 0], "objective": 0}],
        },
    )
    with pytest.raises(ValidationError):
        native_flow(flow_shop([[2, 1], [1, 2]]), [0, 1], Budget.seconds(1), 0, executable=flow_binary)


def test_timed_out_master_keeps_unsolved_hypergraph_and_valid_incumbent():
    import time

    from pathopt import PluginSpec
    from pathopt.mode_schedule import ModeSelector
    from pathopt.registry import default_registry

    class SlowMaster(ModeSelector):
        def solve(self, *args, **kwargs):
            time.sleep(5)
            return super().solve(*args, **kwargs)

    registry = default_registry()
    registry.register("selector", "slow_mode_master", SlowMaster)
    data = flow_shop([[2, 1], [1, 2]])
    result = data.solve(
        seconds=2.5,
        workers=4,
        continuous=True,
        initial=[(0, 0), (0, 2), (0, 2), (0, 3)],
        generators=(),
        registry=registry,
        selector=PluginSpec(name="slow_mode_master"),
        capture_hypergraph=True,
    )
    assert data.evaluate(result.solution) == 5
    assert result.hypergraph["nodes"]
    assert result.hypergraph["matches_final_bank"]
    assert not result.hypergraph["solve_completed_for_revision"]
    assert result.proof_scope == "none"


def test_native_lower_bounds_do_not_exceed_exhaustive_optima(flow_binary):
    import itertools

    rng = random.Random(153)
    for jobs, machines in [(3, 2), (4, 3)]:
        times = [[rng.randrange(0, 5) for _ in range(machines)] for _ in range(jobs)]
        orders = list(itertools.permutations(range(jobs)))
        warm = min(orders, key=lambda order: completion(times, order))
        optimum = completion(times, warm)
        result = native_flow(flow_shop(times), list(warm), Budget.seconds(1), 3, executable=flow_binary)
        assert result["lower_bound"] <= optimum
        assert result["improvements"][-1]["objective"] == optimum


def test_finished_seed_no_longer_consumes_active_generator_allowance():
    from pathopt import ExecutionMode, ModeScheduleModel, ModeTask, PluginSpec
    from pathopt.registry import default_registry

    allowances = []

    class Probe:
        cooperative = True
        stateless = True

        def generate(self, ctx, budget):
            allowances.append(budget.remaining)
            return iter(())

    registry = default_registry()
    registry.register("generator", "budget_probe", Probe)
    data = ModeScheduleModel(tasks=(ModeTask(id="one", modes=(ExecutionMode(duration=1),)),))
    result = data.solve(
        seconds=2,
        workers=1,
        initial=[(0, 0)],
        registry=registry,
        generators=(PluginSpec(name="budget_probe"),),
        stop_when_proven=False,  # This test exercises continued generator allocation.
    )
    assert data.evaluate(result.solution) == 1
    assert len(allowances) >= 2
    # Unused seed time is now returned within the first checkpoint as well.
    assert min(allowances[:2]) > 0.5
