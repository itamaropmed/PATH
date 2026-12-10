import itertools
import json

import pytest
from ortools.sat.python import cp_model

from pathopt import Model
from pathopt.errors import CheckpointError, ConfigurationError
from pathopt.hypergraph import CandidateHypergraph, model_hypergraph
from pathopt.modeling import check_schedule, compile_model
from pathopt.registry import default_registry


def test_cardinality_exact_oracle_including_zero_count_labels():
    m = Model(cp_presolve=False)
    x = [m.int_var(0, 2, name=f"x{i}") for i in range(4)]
    m.global_cardinality(x, [1, 0, 3])
    m.minimize(m.sum(x))
    data = json.loads(json.dumps(m._data()))
    for point in itertools.product(range(3), repeat=4):
        expected = [point.count(label) for label in range(3)] == [1, 0, 3]
        assert check_schedule(data, point) == expected
        compiled = compile_model(data)
        for variable, value in zip(compiled.variables, point):
            compiled.model.add(variable == value)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        assert (solver.solve(compiled.model) == cp_model.OPTIMAL) == expected


def test_cardinality_repeated_variables_are_counted_per_occurrence():
    m = Model(cp_presolve=False)
    x = m.bool_var(name="x")
    m.global_cardinality([x, x], [2, 0])
    m.minimize(x)
    result = m.solve(seconds=1)
    assert not result.errors and result.values == {"x": 0}


def test_cardinality_invalid_inputs_fail():
    m = Model()
    x = m.int_var(0, 2, name="x")
    foreign = Model().int_var(0, 2, name="foreign")
    for variables, counts in [
        ([], []),
        ([x], [1]),
        ([x], [True, 0, 0]),
        ([x], [0, 0, -1]),
        ([x], [0, 0, 0]),
        ([x + 1], [0, 0, 1]),
        ([foreign], [0, 0, 1]),
    ]:
        with pytest.raises(ConfigurationError):
            m.global_cardinality(variables, counts)
    m.global_cardinality([x], [0, 0, 1])
    m.minimize(x)
    for counts in [[0, 0, 0], [0, True, 0], [-1, 1, 1]]:
        data = m._data()
        data["rules"][0]["counts"] = counts
        with pytest.raises(ConfigurationError):
            compile_model(data)


def test_cardinality_global_hypergraph_and_checkpoint(tmp_path):
    m = Model(cp_presolve=False, candidate_ranking="neutral")
    x = [m.int_var(0, 2, name=f"x{i}") for i in range(4)]
    m.global_cardinality(x, [1, 1, 2])
    m.constraint(x[0] != x[1])
    m.minimize(m.window_excess(x, window=2, capacity=2) + 2 * x[0])
    checkpoint = str(tmp_path / "cardinality.json")
    first = m.solve(seconds=1, checkpoint_path=checkpoint)
    second = m.solve(seconds=1, resume_from=checkpoint)
    expected = min(
        sum(max(0, p[i] + p[i + 1] - 2) for i in range(3)) + 2 * p[0]
        for p in itertools.product(range(3), repeat=4)
        if [p.count(i) for i in range(3)] == [1, 1, 2] and p[0] != p[1]
    )
    assert not first.errors and not second.errors
    assert first.objective == second.objective == expected
    problem, adapter = m.problem(default_registry())
    paths = adapter.split([0, 1, 2, 2])
    graph = CandidateHypergraph()
    model_hypergraph(graph, problem, paths)
    assert any(
        relation.kind == "global_cardinality" and len(relation.nodes) == 4 for relation in graph.relations
    )
    m.global_cardinality(x, [2, 1, 1])
    with pytest.raises(CheckpointError):
        m.solve(seconds=0.3, resume_from=checkpoint)


def test_cardinality_rejects_malformed_wire_variable_indices():
    m = Model()
    x = m.bool_var(name="x")
    m.global_cardinality([x], [1, 0])
    m.minimize(x)
    for index in [-1, True, 100]:
        data = m._data()
        data["rules"][0]["args"][0]["index"] = index
        with pytest.raises(ConfigurationError):
            compile_model(data)


def test_car_lookup_geometry_is_bounded_even_with_compact_counts():
    from pathopt import CarSequencing

    instance = CarSequencing(
        counts=(3,) * 100,
        options=tuple(tuple((c + o) % 2 for o in range(10)) for c in range(100)),
        limits=(1,) * 10,
        windows=(2,) * 10,
    )
    with pytest.raises(ConfigurationError):
        instance.build()
