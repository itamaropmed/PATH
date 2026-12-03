import os
from pathlib import Path
import random

import pytest

from pathopt import Activity, ProjectModel
from pathopt.budget import Budget
from pathopt.errors import BudgetExpired, ConfigurationError
from pathopt.project import ProjectSelector, serial_schedule
from pathopt.project_native import native_project


@pytest.fixture
def project_binary():
    path = Path(
        os.environ.get(
            "PATHOPT_PROJECT_BIN",
            Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-project",
        )
    )
    if not path.is_file():
        pytest.skip("build native/pathopt-core for project tests")
    return str(path)


def tiny():
    return ProjectModel(
        activities=(
            Activity(id="a", duration=2, demands={"r": 1}),
            Activity(id="b", duration=2, demands={"r": 1}),
            Activity(id="c", duration=1, demands={"r": 2}),
        ),
        capacities={"r": 2},
        precedence=(("a", "c"), ("b", "c")),
    )


def test_native_schedule_reaches_tiny_exhaustive_optimum(project_binary):
    data = tiny()
    result = native_project(data, [0, 2, 4], Budget.seconds(1, 2), 42, executable=project_binary)
    assert result["improvements"][-1]["objective"] == 3
    assert result["proof_scope"] == "none" and result["lower_bound"] == 3
    for event in result["improvements"]:
        assert data.evaluate(event["starts"]) == event["objective"]


@pytest.mark.parametrize("adaptive", [False, True])
def test_random_native_schedules_match_independent_event_validator(project_binary, adaptive):
    rng = random.Random(83)
    for _ in range(12):
        tasks = tuple(
            Activity(
                id=str(i), duration=rng.randrange(6), demands={"r": rng.randrange(4), "s": rng.randrange(3)}
            )
            for i in range(16)
        )
        edges = tuple((str(i), str(j)) for i in range(16) for j in range(i + 1, 16) if rng.random() < 0.08)
        data = ProjectModel(activities=tasks, capacities={"r": 4, "s": 3}, precedence=edges)
        initial = serial_schedule(data)
        result = native_project(
            data,
            initial,
            Budget.seconds(0.2, 2),
            rng.getrandbits(64),
            executable=project_binary,
            adaptive=adaptive,
        )
        previous = data.evaluate(initial)
        for event in result["improvements"]:
            actual = data.evaluate(event["starts"])
            assert actual == event["objective"] and actual <= previous
            previous = actual


def test_native_project_integration_and_explicit_configuration(project_binary):
    data = tiny()
    result = data.solve(
        3,
        workers=4,
        native=True,
        native_executable=project_binary,
        initial=[0, 2, 4],
        capture_hypergraph=True,
    )
    assert result.selected and not result.errors
    assert result.objective.raw["makespan"] == 3
    assert result.hypergraph["nodes"]
    with pytest.raises(ConfigurationError):
        data.solve(1, initial=[0, 0, 2])
    with pytest.raises(ConfigurationError):
        ProjectSelector(max_pair_checks=-1)


def test_project_native_preserves_zero_duration_semantics(project_binary):
    data = ProjectModel(
        activities=(Activity(id="a", duration=0), Activity(id="b", duration=0)),
        capacities={},
        precedence=(("a", "b"),),
    )
    result = native_project(data, [0, 0], Budget.seconds(1), 0, executable=project_binary)
    assert result["improvements"][-1]["objective"] == 0
    with pytest.raises(BudgetExpired):
        native_project(data, [0, 0], Budget.seconds(0), 0, executable=project_binary)


def test_symbolic_precedence_fallback_keeps_exact_original_constraints():
    import random
    from pathopt import SearchContext, default_registry

    data = tiny()
    registry = default_registry()
    problem, adapter = data.problem(registry)
    bank = {p.id: p for times in ([0, 0, 2], [0, 2, 4]) for p in adapter.split(times)}
    selector = ProjectSelector(max_pair_checks=0)
    result = selector.solve(
        SearchContext(problem, adapter, registry, random.Random(42)), tuple(bank.values()), Budget.seconds(1)
    )
    assert data.evaluate(adapter.reconstruct(problem, result.selected)) == 3
    assert any(r.kind == "precedence" for r in selector.hypergraph.relations)


def test_native_project_adaptive_policy_checkpoint_and_configuration(project_binary):
    from pathopt.project_native import ProjectNativeGenerator
    from pathopt.errors import CheckpointError

    generator = ProjectNativeGenerator(executable=project_binary, adaptive=True)
    restored = ProjectNativeGenerator(executable=project_binary, adaptive=True)
    restored.restore_state(generator.checkpoint_state())
    assert restored.diagnostics == generator.diagnostics
    with pytest.raises(CheckpointError):
        ProjectNativeGenerator(executable=project_binary).restore_state(generator.checkpoint_state())
    with pytest.raises(ConfigurationError):
        tiny().solve(1, native_adaptive=True)
    with pytest.raises(ConfigurationError):
        ProjectNativeGenerator(executable=project_binary, adaptive=1)
    result = tiny().solve(
        2,
        workers=2,
        native=True,
        native_adaptive=True,
        native_executable=project_binary,
        initial=[0, 2, 4],
        capture_hypergraph=True,
    )
    assert result.selected and not result.errors
    assert result.objective.raw["makespan"] == 3 and result.hypergraph["nodes"]


def test_native_project_restore_rejects_corruption_without_partial_mutation(project_binary):
    from pathopt.project_native import ProjectNativeGenerator
    from pathopt.errors import CheckpointError

    generator = ProjectNativeGenerator(executable=project_binary, adaptive=True, initial=[0, 2, 4])
    before = generator.checkpoint_state()
    for patch in (
        {"operator_calls": [0, -1, 0, 0]},
        {"operator_improvements": None},
        {"iterations": True},
        {"schedules": -1},
        {"best": [True]},
        {"exhausted": 1},
    ):
        corrupt = dict(before, **patch)
        with pytest.raises(CheckpointError):
            generator.restore_state(corrupt)
        assert generator.checkpoint_state() == before
    owned = generator.diagnostics
    owned["operator_calls"][0] = 99
    assert generator.diagnostics["operator_calls"][0] == 0


def test_native_portfolio_shares_total_worker_budget_and_validates_paths(project_binary, monkeypatch):
    import threading
    from types import SimpleNamespace
    from pathopt.project import ProjectAdapter
    import pathopt.project_native as module

    data = tiny()
    adapter = ProjectAdapter(data)
    calls = []
    lock = threading.Lock()

    def fake_native(project, initial, budget, seed, *, executable, adaptive):
        with lock:
            calls.append((adaptive, budget.workers))
        return {
            "iterations": 1,
            "schedules": 1,
            "lower_bound": 3,
            "improvements": [{"starts": [0, 0, 2], "objective": 3}],
        }

    monkeypatch.setattr(module, "native_project", fake_native)
    g = module.ProjectNativePortfolioGenerator(executable=project_binary, initial=[0, 2, 4])
    import random

    ctx = SimpleNamespace(adapter=adapter, problem=None, incumbent=None, rng=random.Random(0))
    proposals = list(g.generate(ctx, Budget.seconds(2, 7)))
    assert sorted(calls) == [(False, 3), (True, 4)]
    assert data.evaluate(adapter.reconstruct(None, proposals[-1].paths)) == 3
    assert g.exhausted and g.diagnostics["policy_calls"] == [1, 1]
    other = module.ProjectNativePortfolioGenerator(executable=project_binary)
    other.restore_state(g.checkpoint_state())
    assert other.diagnostics == g.diagnostics
    from pathopt.errors import CheckpointError

    with pytest.raises(CheckpointError):
        module.ProjectNativeGenerator(executable=project_binary).restore_state(g.checkpoint_state())


def test_native_portfolio_sdk_reaches_tiny_optimum(project_binary):
    data = tiny()
    r = data.solve(
        3,
        workers=4,
        native=True,
        native_portfolio=True,
        native_executable=project_binary,
        initial=[0, 2, 4],
        capture_hypergraph=True,
    )
    assert not r.errors and r.selected and r.hypergraph["nodes"]
    assert r.objective.raw["makespan"] == 3
    with pytest.raises(ConfigurationError):
        data.solve(1, native_portfolio=True)
    with pytest.raises(ConfigurationError):
        data.solve(1, native=True, native_portfolio=True, native_adaptive=True)


def test_native_analytic_bound_is_verified_before_generation_can_stop(project_binary, monkeypatch):
    import pathopt.project_native as module
    from pathopt.errors import ValidationError

    monkeypatch.setattr(
        module,
        "json_request",
        lambda *args: {
            "schema_version": 1,
            "workers": 1,
            "proof_scope": "none",
            "iterations": 0,
            "schedules": 0,
            "lower_bound": 4,
            "improvements": [{"starts": [0, 0, 2], "objective": 3}],
        },
    )
    with pytest.raises(ValidationError, match="lower bound"):
        native_project(tiny(), [0, 2, 4], Budget.seconds(1), 0, executable=project_binary)
