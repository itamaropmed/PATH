import itertools
import json
from fractions import Fraction

import pytest
from ortools.sat.python import cp_model

from pathopt import Model, SolutionProposal
from pathopt.errors import ConfigurationError, ValidationError
from pathopt.hypergraph import expression_dependencies
from pathopt.modeling import compile_model, evaluate_node


def penalty(values, q, capacity):
    return sum(max(0, sum(values[i : i + q]) - capacity) for i in range(len(values) - q + 1))


@pytest.mark.parametrize("q", [1, 2, 3, 4])
@pytest.mark.parametrize("capacity", [0, 1, 4])
def test_window_excess_exact_weighted_oracle(q, capacity):
    m = Model(cp_presolve=False)
    x = [m.int_var(0, 2, name=f"x{i}") for i in range(4)]
    excess = m.window_excess(x, window=q, capacity=capacity)
    m.minimize(Fraction(3, 2) * excess)
    data = json.loads(json.dumps(m._data()))
    assert expression_dependencies(data["objective"]) == set(range(4))
    for point in itertools.product((0, 1, 2), repeat=4):
        expected = Fraction(3, 2) * penalty(point, q, capacity)
        assert evaluate_node(data["objective"], point) == expected
        compiled = compile_model(data)
        for v, value in zip(compiled.variables, point):
            compiled.model.add(v == value)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        assert solver.solve(compiled.model) == cp_model.OPTIMAL
        assert Fraction(solver.value(compiled.objective.expression), compiled.objective.scale) == expected


def test_window_excess_invalid_and_fractional_demands_fail_explicitly():
    m = Model()
    x = m.int_var(0, 2, name="x")
    for args in [((), 1, 1), ((x,), 0, 1), ((x,), 2, 1), ((x,), True, 1), ((x,), 1, -1), ((x,), 1, 1.5)]:
        with pytest.raises(ConfigurationError):
            m.window_excess(args[0], window=args[1], capacity=args[2])
    for demand in [x / 2, m.int_var(-1, 2, name="negative")]:
        m.minimize(m.window_excess([demand], window=1, capacity=1))
        with pytest.raises(ConfigurationError):
            compile_model(m._data())
    with pytest.raises(ValidationError):
        evaluate_node(m._data()["objective"], [0, -1])
    m.minimize(m.window_excess([x], window=1, capacity=1))
    for field, value in [("window", 0), ("capacity", True), ("args", [])]:
        data = m._data()
        data["objective"][field] = value
        with pytest.raises(ConfigurationError):
            compile_model(data)


def test_window_excess_hard_global_rules_and_checkpoint(tmp_path):
    m = Model(cp_presolve=False, candidate_ranking="neutral")
    x = [m.int_var(0, 2, name=f"x{i}") for i in range(4)]
    m.constraint(m.sum(x) == 3)
    m.constraint(m.window_excess(x, window=2, capacity=2) == 0)
    m.minimize(2 * m.window_excess(x, window=3, capacity=2) + m.element([4, 1, 0], x[0]))

    def generate(ctx, budget):
        for point in itertools.product(range(3), repeat=4):
            budget.check()
            yield SolutionProposal(paths=ctx.adapter.split(point))

    m.register_generator("all_points", generate, cooperative=True, stateless=True)
    checkpoint = str(tmp_path / "window.json")
    result = m.solve(seconds=1, generators=["all_points"], checkpoint_path=checkpoint)
    resumed = m.solve(seconds=1, generators=["all_points"], resume_from=checkpoint)
    expected = min(
        2 * penalty(p, 3, 2) + [4, 1, 0][p[0]]
        for p in itertools.product(range(3), repeat=4)
        if sum(p) == 3 and penalty(p, 2, 2) == 0
    )
    assert not result.errors and not resumed.errors
    assert result.objective == resumed.objective == expected


@pytest.mark.parametrize(
    "counts,options,limits,windows",
    [
        ((2, 2), ((0,), (1,)), (1,), (2,)),
        ((1, 3), ((0,), (1,)), (0,), (3,)),
        ((2, 1, 1), ((0, 1), (1, 0), (1, 1)), (1, 1), (2, 3)),
    ],
)
def test_car_onehot_baseline_matches_exhaustive_original_oracle(counts, options, limits, windows):
    import time
    from pathopt import CarSequencing
    from pathopt.budget import Budget
    from examples.sdk.hexaly_study.discrete_campaign import Trace, solve_cpsat

    instance = CarSequencing(counts=counts, options=options, limits=limits, windows=windows)
    optimum = min(instance.evaluate(p) for p in set(itertools.permutations(instance.initial())))
    trace = Trace(instance, time.monotonic())
    status, proof = solve_cpsat(instance, Budget.seconds(2), instance.initial(), trace, 7)
    assert trace.best == optimum and status == "OPTIMAL" and proof == "global"
