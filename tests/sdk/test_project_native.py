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


def test_random_native_schedules_match_independent_event_validator(project_binary):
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
            data, initial, Budget.seconds(0.2, 2), rng.getrandbits(64), executable=project_binary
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
