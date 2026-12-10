import itertools

import pytest
from ortools.sat.python import cp_model

from pathopt import PackingModel, default_registry
from pathopt.budget import Budget
from pathopt.hypergraph import CandidateHypergraph, problem_hypergraph
from pathopt.packing import packing_cp_model


def oracle(data):
    n = len(data.sizes)
    for count in range(1, n + 1):
        for labels in itertools.product(range(count), repeat=n):
            bins = [[i for i, k in enumerate(labels) if k == j] for j in range(count)]
            try:
                if data.evaluate(bins) == count:
                    return count
            except ValueError:
                pass


@pytest.mark.parametrize(
    "data",
    [
        PackingModel(sizes=((6,), (4,), (5,), (5,)), capacities=(10,)),
        PackingModel(sizes=((6, 2), (4, 8), (5, 6), (5, 4)), capacities=(10, 10)),
        PackingModel(sizes=((3,), (3,), (3,), (1,)), capacities=(10,), conflicts=((0, 1), (1, 2), (0, 2))),
        PackingModel(sizes=((0, 0), (0, 0)), capacities=(1, 1)),
    ],
)
def test_native_and_complete_pattern_master_match_independent_oracle(data):
    expected = oracle(data)
    initial = data.first_fit()
    model, variables, used = packing_cp_model(data, len(initial), Budget.seconds(3), initial)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    assert solver.solve(model) == cp_model.OPTIMAL
    bins = [[] for _ in initial]
    for i, variable in enumerate(variables):
        bins[solver.value(variable)].append(i)
    assert data.evaluate(bins) == solver.value(used) == expected
    registry = default_registry()
    problem, adapter = data.problem(registry, initial)
    paths = []
    for slot in range(len(initial)):
        for bits in itertools.product([0, 1], repeat=len(data.sizes)):
            path = adapter.path(slot, [i for i, b in enumerate(bits) if b])
            if not adapter.validate_candidate(problem, path):
                paths.append(path)
    graph = problem_hypergraph(CandidateHypergraph(), problem, paths, registry)
    result = graph.solve_mwis(Budget.seconds(3))
    selected = [graph.nodes[key] for key in result["selected"]]
    assert data.evaluate(adapter.reconstruct(problem, selected)) == expected
    assert result["objective"] == -expected


def test_packing_rejects_bad_input_and_metric_tampering():
    with pytest.raises(ValueError):
        PackingModel(sizes=((11,),), capacities=(10,))
    data = PackingModel(sizes=((6,), (4,)), capacities=(10,))
    registry = default_registry()
    problem, adapter = data.problem(registry, data.first_fit())
    candidate = adapter.path(0, [0, 1]).model_copy(update={"metrics": {"bins": 0}})
    assert adapter.validate_candidate(problem, candidate)


@pytest.mark.skipif(
    not __import__("os").environ.get("PATHOPT_TEST_HEXALY"), reason="explicit licensed test opt-in"
)
@pytest.mark.parametrize(
    "data",
    [
        PackingModel(sizes=((6,), (4,), (5,), (5,)), capacities=(10,)),
        PackingModel(sizes=((6, 2), (4, 8), (5, 6), (5, 4)), capacities=(10, 10)),
        PackingModel(sizes=((3,), (3,), (3,), (1,)), capacities=(10,), conflicts=((0, 1), (1, 2), (0, 2))),
    ],
)
def test_licensed_packing_model_matches_oracle(data):
    import time
    from examples.sdk.hexaly_study.packing import PackingData
    from examples.sdk.hexaly_study.models import Trace
    from examples.sdk.hexaly_study.hexaly_backend import solve_hexaly

    initial = data.first_fit()
    trace = Trace(PackingData(data, len(initial)), time.monotonic())
    status, _ = solve_hexaly(trace.data, Budget.seconds(2), initial, trace, 0)
    assert status in ("OPTIMAL", "FEASIBLE")
    assert trace.best == oracle(data)


def test_destroy_repair_preserves_fixed_items_and_improves_known_packing():
    import random
    from pathopt.packing import repack_neighbourhood

    data = PackingModel(sizes=((6,), (4,), (5,), (5,)), capacities=(10,))
    warm = [[0], [1, 2], [3]]
    improved = repack_neighbourhood(data, warm, random.Random(42), Budget.seconds(2))
    assert data.evaluate(improved) == 2
    with pytest.raises(ValueError):
        data.evaluate([[0, 1], [1, 2, 3]])


def test_packing_initializer_deadline_and_iterable_validator():
    data = PackingModel(sizes=((6,), (4,)), capacities=(10,))
    assert data.evaluate(iter([iter([0, 1])])) == 1
    with pytest.raises(ValueError):
        data.solve(-1)
    with pytest.raises(ValueError):
        data.solve(1, workers=1, continuous=True)
    result = data.solve(1e-9)
    assert result.status == "NO_FEASIBLE_SOLUTION"
    assert result.stop_reason == "initialization_deadline" and not result.errors


@pytest.mark.parametrize(
    "data",
    [
        PackingModel(sizes=((6,), (4,), (5,), (5,)), capacities=(10,)),
        PackingModel(sizes=((6, 2), (4, 8), (5, 6), (5, 4)), capacities=(10, 10)),
        PackingModel(sizes=((3,), (3,), (3,), (1,)), capacities=(10,), conflicts=((0, 1), (1, 2), (0, 2))),
        PackingModel(sizes=((0, 0), (0, 0)), capacities=(1, 1)),
    ],
)
def test_boolean_assignment_baseline_matches_exhaustive_oracle(data):
    from pathopt.packing import packing_assignment_model
    from pathopt.errors import UnsupportedFeature

    initial = data.first_fit()
    model, rows, total = packing_assignment_model(data, len(initial), Budget.seconds(2), initial)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    assert solver.solve(model) == cp_model.OPTIMAL
    bins = [[] for _ in initial]
    for i, row in enumerate(rows):
        bins[next(b for b, x in enumerate(row) if solver.value(x))].append(i)
    assert data.evaluate(bins) == solver.value(total) == oracle(data)
    with pytest.raises(UnsupportedFeature):
        packing_assignment_model(data, len(initial), Budget.seconds(2), initial, max_variables=1)
