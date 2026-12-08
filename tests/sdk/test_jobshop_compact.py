"""Exact cross-checks of the mandatory-interval job-shop encoding."""

import itertools
import random

import pytest
from ortools.sat.python import cp_model

from pathopt.budget import Budget
from pathopt.errors import UnsupportedFeature, ValidationError
from pathopt.jobshop_native import decode_orders, structure
from pathopt.mode_schedule import fixed_jobshop_cp_model, mode_cp_model
from pathopt.schedule_templates import flexible_jobs
from pathopt.selectors import solve_cp


def oracle(data):
    resources, owners = structure(data)
    rows = [[i for i, owner in enumerate(owners) if owner == m] for m in range(len(resources))]
    values = []
    for orders in itertools.product(*(itertools.permutations(row) for row in rows)):
        try:
            values.append(data.evaluate(decode_orders(data, orders)))
        except ValidationError:
            pass
    return min(values)


@pytest.mark.parametrize("seed", range(12))
def test_compact_and_general_models_match_exhaustive_machine_orders(seed):
    rng = random.Random(seed)
    jobs = []
    for _ in range(3):
        order = rng.sample(range(2), 2)
        jobs.append([[(m, rng.randint(1, 5))] for m in order])
    data = flexible_jobs(jobs, 2)
    optimum = oracle(data)
    warm = data.construct(Budget.seconds(1))
    for compact, initial in itertools.product((False, True), (None, warm)):
        model, starts, modes, cost = mode_cp_model(data, Budget.seconds(2), initial, compact_jobshop=compact)
        assert not model.validate()
        solver, code = solve_cp(model, Budget.seconds(2), seed)
        assert code == cp_model.OPTIMAL
        points = [(solver.value(k), solver.value(t)) for k, t in zip(modes, starts)]
        assert data.evaluate(points) == solver.value(cost) == optimum


def test_compact_keeps_original_infeasibility_and_refuses_unencoded_variants():
    data = flexible_jobs([[[(0, 2)], [(1, 2)]], [[(0, 2)], [(1, 2)]]], 2)
    assert oracle(data) == 6
    data = data.model_copy(update={"horizon_limit": 5})
    model, *_ = fixed_jobshop_cp_model(data, Budget.seconds(2))
    _, code = solve_cp(model, Budget.seconds(2), 0)
    assert code == cp_model.INFEASIBLE
    flexible = flexible_jobs([[[(0, 2), (1, 3)]]], 2)
    with pytest.raises(UnsupportedFeature):
        fixed_jobshop_cp_model(flexible, Budget.seconds(1))
    model, *_ = mode_cp_model(flexible, Budget.seconds(1))
    _, code = solve_cp(model, Budget.seconds(1), 0)
    assert code == cp_model.OPTIMAL


def test_compact_avoids_optional_mode_literals_and_keeps_all_machine_orders_free():
    data = flexible_jobs([[[(0, 2)], [(1, 2)]], [[(1, 3)], [(0, 2)]]], 2)
    general, *_ = mode_cp_model(data, Budget.seconds(1), compact_jobshop=False)
    compact, *_ = mode_cp_model(data, Budget.seconds(1), compact_jobshop=True)
    assert len(compact.proto.variables) < len(general.proto.variables)
    assert len(compact.proto.constraints) < len(general.proto.constraints)
    assert oracle(data) == 5
