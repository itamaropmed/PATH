import itertools
from fractions import Fraction

import pytest
from ortools.sat.python import cp_model

from pathopt.discrete_templates import (
    FacilityLocation,
    CapacitatedFacilityLocation,
    QuadraticAssignment,
    CarSequencing,
    AssemblyLineBalancing,
    SteelSlab,
    SocialGolfer,
    DISCRETE_TEMPLATES,
    parse_discrete,
)
from pathopt.errors import ConfigurationError, ValidationError
from pathopt.modeling import Model, check_schedule, compile_model, evaluate_node
from pathopt.hypergraph import expression_dependencies


def examples():
    return [
        FacilityLocation(distance=((0, 3, 2), (4, 0, 6), (2, 7, 0)), p=2),
        CapacitatedFacilityLocation(
            capacity=(2, 3), demand=(2, 1), opening=(3, 1), costs=((1, 4), (2, 3)), cost_scale=10
        ),
        QuadraticAssignment(
            distance=((1, 2, 0), (4, 0, 5), (2, 3, 1)), flow=((0, 2, 1), (3, 1, 0), (6, 2, 4))
        ),
        CarSequencing(counts=(2, 2), options=((0,), (1,)), limits=(1,), windows=(2,)),
        AssemblyLineBalancing(durations=(1, 2, 1), cycle=3, precedences=((0, 2),)),
        SteelSlab(capacities=(2, 4), weights=(1, 1, 2), colors=(1, 2, 3), color_count=3),
        SocialGolfer(groups=2, group_size=2, weeks=2),
    ]


def domain_points(instance):
    family = instance.family
    if family == "flp":
        return [
            list(c)
            for k in range(1, instance.p + 1)
            for c in itertools.combinations(range(len(instance.distance)), k)
        ]
    if family == "cflp":
        return itertools.product(range(len(instance.capacity)), repeat=len(instance.demand))
    if family == "qap":
        return itertools.permutations(range(len(instance.distance)))
    if family == "car":
        return set(itertools.permutations(instance.initial()))
    if family in ("steel", "salbp"):
        n = len(instance.weights) if family == "steel" else len(instance.durations)
        return itertools.product(range(n), repeat=n)
    rows = [
        r
        for r in itertools.product(range(instance.groups), repeat=instance.groups * instance.group_size)
        if all(r.count(g) == instance.group_size for g in range(instance.groups))
    ]
    return itertools.product(rows, repeat=instance.weeks)


@pytest.mark.parametrize("instance", examples(), ids=lambda i: i.family)
def test_original_objective_oracle_and_complete_cp_model(instance):
    feasible = []
    for point in domain_points(instance):
        try:
            feasible.append((instance.evaluate(point), point))
        except ValidationError:
            pass
    target = min(v for v, _ in feasible)
    assert instance.lower_bound() <= target
    built = instance.build()
    data = built.model._data()
    compiler = compile_model(data)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    assert solver.solve(compiler.model) == cp_model.OPTIMAL
    values = {v["name"]: solver.value(x) for v, x in zip(data["variables"], compiler.variables)}
    assert instance.evaluate(built.decode(values)) == target
    assert float(
        evaluate_node(data["objective"], [values[v["name"]] for v in data["variables"]])
    ) == pytest.approx(target)
    # Every independent domain solution survives the encoding (up to safe station-label compression).
    for _, point in feasible:
        if instance.family == "salbp":
            labels = {v: i for i, v in enumerate(sorted(set(point)))}
            point = [labels[v] for v in point]
        encoded = built.encode(point)
        assignment = [encoded[v["name"]] for v in data["variables"]]
        assert check_schedule(data, assignment)
        assert float(evaluate_node(data["objective"], assignment)) == pytest.approx(instance.evaluate(point))


@pytest.mark.parametrize("instance", examples(), ids=lambda i: i.family)
def test_path_bank_end_to_end_validated_domain_solution(instance):
    result = instance.solve(0.6, workers=1, seed=3)
    assert not result.errors and result.solution is not None
    assert instance.evaluate(result.solution) == pytest.approx(result.objective)
    assert result.objective <= instance.evaluate(instance.initial())
    assert result.raw.selected
    if result.objective != instance.lower_bound():
        assert result.proof_scope != "global"


def test_element_exact_composite_indices_dependencies_and_bounds():
    m = Model()
    a = m.int_var(0, 1, name="a")
    b = m.int_var(0, 1, name="b")
    expression = m.element([5, -2, 9, 7], 2 * a + b)
    m.minimize(expression)
    m.path_block("a", [a])
    m.path_block("b", [b])
    assert expression_dependencies(expression._node) == {0, 1}
    assert evaluate_node(expression._node, [1, 0]) == 9
    assert evaluate_node(expression._node, [0, 1]) == -2
    with pytest.raises(ValidationError):
        evaluate_node(expression._node, [2, 0])
    r = m.solve(seconds=0.5, capture_hypergraph=True)
    assert not r.errors and r.objective == -2
    assert not r.hypergraph["additive_objective"]
    m2 = Model()
    x = m2.int_var(0, 2, name="x")
    m2.minimize(m2.element([1, 2], x))
    with pytest.raises(ConfigurationError):
        compile_model(m2._data())
    m3 = Model()
    x = m3.int_var(0, 2, name="x")
    m3.minimize(m3.element([1, 2], x / 2))
    with pytest.raises(ConfigurationError):
        compile_model(m3._data())
    for table in ([], [True], [1.2]):
        with pytest.raises(ConfigurationError):
            m.element(table, a)


SYNTHETIC_INPUTS = {
    "flp": "2 1 1\n0 3\n3 0\n",
    "cflp": "2 2\n2.0 1.25\n3.0 2.50\n1.0 2.0\n1.25 2.00\n3.00 1.50\n",
    "qap": "2\n0 1\n2 0\n0 2\n3 0\n",
    "car": "4 1 2\n1\n2\n1 2 1\n0 2 0\n",
    "steel": "2 2 4\n3\n3\n1 1\n1 2\n2 3\n",
    "social": "2 2 2\n",
    "salbp": "<number of tasks>\n3\n<cycle time>\n3\n<order strength>\n0,5\n<task times>\n3 1\n1 1\n2 2\n<precedence relations>\n1,3\n<end>\n",
}


@pytest.mark.parametrize("family,text", SYNTHETIC_INPUTS.items())
def test_strict_public_reader_and_round_trip(family, text):
    instance = parse_discrete(text, family)
    assert instance.family == family
    assert instance.evaluate(instance.initial()) >= 0
    with pytest.raises(ValueError):
        parse_discrete(text + " EXTRA", family)
    with pytest.raises(ValueError):
        parse_discrete("", family)


def test_decimal_costs_are_exact_and_preserve_facility_by_client_orientation():
    model = parse_discrete(SYNTHETIC_INPUTS["cflp"], "cflp")
    assert model.cost_scale == 4
    assert model.evaluate([0, 1]) == 6.5
    built = model.build()
    encoded = built.encode([0, 1])
    assert evaluate_node(
        built.model._data()["objective"], [encoded[v["name"]] for v in built.model._variables]
    ) == Fraction(13, 2)
    with pytest.raises(ValueError):
        parse_discrete(SYNTHETIC_INPUTS["cflp"].replace("1.25", "NaN"), "cflp")
    with pytest.raises(ValueError):
        parse_discrete(SYNTHETIC_INPUTS["cflp"].replace("1.25", "0.0000001"), "cflp")


def test_car_windows_are_soft_excess_counts_not_boolean_or_hard_constraints():
    m = CarSequencing(counts=(3,), options=((1,),), limits=(0,), windows=(2,))
    assert m.evaluate([0, 0, 0]) == 4
    with pytest.raises(ValidationError):
        m.evaluate([0, 0])


def test_social_objective_is_total_redundant_meetings_not_max_pair_meetings():
    m = SocialGolfer(groups=2, group_size=2, weeks=3)
    assert m.evaluate([[0, 0, 1, 1]] * 3) == 4
    with pytest.raises(ValidationError):
        m.evaluate([[0, 0, 0, 1]] * 3)


def test_slab_size_rounding_and_distinct_color_limit():
    m = SteelSlab(capacities=(2, 5), weights=(1, 1, 1), colors=(1, 2, 3), color_count=3)
    assert m.evaluate([0, 0, 1]) == 1
    with pytest.raises(ValidationError):
        m.evaluate([0, 0, 0])
    assert m.evaluate([0, 1, 2]) == 3


def test_infeasible_facility_greedy_is_not_reported_as_a_proof():
    m = CapacitatedFacilityLocation(capacity=(1,), demand=(2,), opening=(1,), costs=((1,),))
    assert m.initial() is None
    r = m.solve(0.3)
    assert r.solution is None and r.proof_scope != "global"


def test_invalid_data_and_model_expansion_limits():
    with pytest.raises(ValueError):
        AssemblyLineBalancing(durations=(1, 1), cycle=2, precedences=((0, 1), (1, 0)))
    with pytest.raises(ValueError):
        parse_discrete("2 1 2 1 2 0 1 1 0 1 0", "car")
    with pytest.raises(ValueError):
        parse_discrete("2 4 2 2 1 1 1 1", "steel")
    with pytest.raises(ConfigurationError):
        SocialGolfer(groups=40, group_size=5, weeks=40).build()
    for kwargs in ({"seconds": float("nan")}, {"seed": True}, {"workers": 0}, {"continuous": 1}):
        with pytest.raises((ConfigurationError, ValueError)):
            examples()[0].solve(**kwargs)


def test_catalogue_registers_exactly_seven_new_runners():
    from examples.sdk.hexaly_study.catalogue_campaign import RUNNERS

    assert len(DISCRETE_TEMPLATES) == 7
    assert all(RUNNERS.get(name) == "discrete:" + family for name, family in DISCRETE_TEMPLATES.items())
    assert len(RUNNERS) == 25


def test_neutral_candidate_ranking_skips_partial_kpi_but_preserves_full_objective(monkeypatch):
    from pathopt.modeling import ModelAdapter
    import pathopt.modeling as modeling

    m = Model(candidate_ranking="neutral")
    x = m.int_var(0, 1, name="x")
    y = m.int_var(0, 1, name="y")
    m.minimize(m.element([5, 2, 9, -3], 2 * x + y))
    m.path_block("x", [x])
    m.path_block("y", [y])
    data = m._data()
    adapter = ModelAdapter(data)

    def forbidden(*args):
        raise AssertionError("partial retention ranking evaluated the global KPI")

    with monkeypatch.context() as patch:
        patch.setattr(modeling, "evaluate_node", forbidden)
        assert all(adapter.candidate_score(None, p) == 0 for p in adapter.split([0, 1]))
    r = m.solve(seconds=0.6)
    assert r.objective == -3 and not r.errors
    with pytest.raises(ConfigurationError):
        Model(candidate_ranking="unknown")
    data["candidate_ranking"] = "unknown"
    with pytest.raises(ConfigurationError):
        compile_model(data)


def test_adapters_disable_affected_backend_presolve_and_preserve_default():
    assert Model().cp_presolve is True
    for instance in examples():
        assert instance.build().model._data()["cp_presolve"] is False
    with pytest.raises(ConfigurationError):
        Model(cp_presolve=1)
    # Safe-policy checks retain exact objective/decision agreement on a linear maximum.
    m = Model(cp_presolve=False)
    x = m.int_var(0, 10, name="x")
    y = m.int_var(0, 10, name="y")
    m.constraint(x + y <= 10)
    m.minimize(m.max([x, 2 * y]) - x - 2 * y)
    compiler = compile_model(m._data())
    solver = cp_model.CpSolver()
    solver.parameters.cp_model_presolve = False
    solver.parameters.num_search_workers = 1
    assert solver.solve(compiler.model) == cp_model.OPTIMAL
    point = [solver.value(v) for v in compiler.variables]
    assert (
        solver.objective_value
        == solver.value(compiler.objective.expression)
        == evaluate_node(m._data()["objective"], point)
    )


def test_lookup_checkpoint_resume_and_backend_policy_compatibility(tmp_path):
    from pathopt.errors import CheckpointError

    m = Model(candidate_ranking="neutral", cp_presolve=False)
    x = m.int_var(0, 2, name="x")
    m.minimize(m.element([7, 2, 5], x))
    checkpoint = str(tmp_path / "lookup.json")
    first = m.solve(seconds=0.3, checkpoint_path=checkpoint)
    second = m.solve(seconds=0.3, resume_from=checkpoint)
    assert first.objective == second.objective == 2 and not second.errors
    m.cp_presolve = True
    with pytest.raises(CheckpointError):
        m.solve(seconds=0.3, resume_from=checkpoint)


def test_discrete_async_selection_retains_valid_original_solution():
    instance = SocialGolfer(groups=2, group_size=2, weeks=2)
    result = instance.solve(seconds=2, workers=4, continuous=True, stop_when_proven=False)
    assert result.solution is not None and not result.errors
    assert instance.evaluate(result.solution) == result.objective
    assert result.raw.diagnostics["scheduler"]["mode"] == "asynchronous"
    assert result.raw.diagnostics["scheduler"]["submitted"] >= 1
