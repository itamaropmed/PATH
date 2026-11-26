"""Synthetic oracles for the independently implemented public-instance pilot models."""

import itertools

import pytest
from ortools.sat.python import cp_model

from examples.sdk.hexaly_study.competitors import scip_model
from examples.sdk.hexaly_study.data import Advertising, Aircraft, Batch, load
from examples.sdk.hexaly_study.models import (
    SURVIVAL_SCALE,
    advertising_model,
    aircraft_model,
    batch_full_model,
    greedy,
    solve_model,
)
from examples.sdk.hexaly_study.path_models import problem_for
from pathopt import Optimizer, PluginSpec, SolveConfig, default_registry
from pathopt.budget import Budget
from pathopt.milp import solve_milp


def advertising():
    return Advertising(3, 2, [5, 8], [[0.1, 0.5], [0.9, 0.2], [0.3, 0.4]])


def aircraft():
    return Aircraft(3, [0] * 3, [1, 3, 5], [8] * 3, [2] * 3, [3] * 3, [[0, 2, 4], [2, 0, 2], [3, 2, 0]], 1)


def batch():
    return Batch(3, 2, [2, 1], [0, 0, 1], [0, 0, 1], [1, 1, 2], [[2], [], []])


def oracle(data):
    if data.family == "advertising":
        return max(data.evaluate(x) for x in itertools.product(range(data.m), repeat=data.n))
    if data.family == "batch":
        return 3
    values = []
    for times in itertools.product(range(9), repeat=3):
        try:
            values.append(data.evaluate(times))
        except ValueError:
            pass
    return min(values)


@pytest.mark.parametrize("factory", [advertising, aircraft, batch])
def test_cpsat_and_scip_match_tiny_exhaustive_oracle(factory):
    data = factory()
    target = oracle(data)
    seed = greedy(data)
    budget = Budget.seconds(2)
    builder = {"advertising": advertising_model, "aircraft": aircraft_model, "batch": batch_full_model}[
        data.family
    ]
    model, decode, scale = builder(data, budget, seed)
    assert not model.validate()
    solver, status, solution = solve_model(model, decode, budget, 0)
    assert status == cp_model.OPTIMAL
    tolerance = 1.5 * data.n * max(data.values) / SURVIVAL_SCALE if data.family == "advertising" else 1e-8
    assert abs(data.evaluate(solution) - target) <= tolerance
    assert abs(solver.objective_value / scale - data.evaluate(solution)) <= tolerance
    budget = Budget.seconds(2)
    m, decode, scale = scip_model(data, budget, seed)
    assert solve_milp(m, budget) == m.OPTIMAL
    solution = decode(m)
    assert data.evaluate(solution) == pytest.approx(target)
    assert m.Objective().Value() / scale == pytest.approx(target)


@pytest.mark.parametrize("factory", [advertising, aircraft, batch])
def test_path_decomposition_retains_all_constraints_and_objectives(factory):
    data = factory()
    seed = greedy(data)
    registry = default_registry()
    problem, adapter = problem_for(data, seed, registry, "synthetic-only")
    result = Optimizer(registry).solve(
        problem,
        SolveConfig(
            time_limit_s=0.6,
            alpha=100,
            checkpoint_interval_s=0.15,
            selection_fraction=0.7,
            generators=(PluginSpec(name="study_columns"),),
            selector=PluginSpec(name="study_master"),
        ),
        full_budget=True,
    )
    assert result.selected and not result.errors, result.errors
    actual = data.evaluate(adapter.reconstruct(problem, result.selected))
    assert actual == pytest.approx(oracle(data))
    assert abs(result.objective.value) == pytest.approx(actual)
    assert result.proof_scope in ("none", "bank")


def test_nonadjacent_aircraft_separation_is_required():
    data = Aircraft(3, [0] * 3, [0, 2, 4], [10] * 3, [1] * 3, [1] * 3, [[0, 1, 7], [1, 0, 1], [1, 1, 0]], 1)
    with pytest.raises(ValueError, match="all-predecessor"):
        data.evaluate([0, 2, 4])


def test_same_batch_requires_equal_duration_and_type():
    data = Batch(2, 1, [2], [0, 0], [0, 0], [1, 2], [[], []])
    with pytest.raises(ValueError, match="duration"):
        data.evaluate([[[0, 1]]])


def test_advertising_reader_rejects_missing_and_duplicate_probability(tmp_path):
    path = tmp_path / "ad_campaign_test.txt"
    path.write_text("1 2\n5\n8\n0 0 .5\n")
    with pytest.raises(ValueError, match="incomplete"):
        load(path)
    path.write_text("1 2\n5\n8\n0 0 .5\n0 0 .3\n0 1 .2\n")
    with pytest.raises(ValueError, match="duplicate"):
        load(path)


@pytest.mark.parametrize("backend", ["CP-SAT log-PWL", "SCIP log-PWL"])
def test_log_exposure_alternatives_match_oracle_within_declared_bound(backend):
    from examples.sdk.hexaly_study.ad_log_models import build, error_bound

    data = advertising()
    budget = Budget.seconds(2)
    model, decode, scale = build(data, budget, greedy(data), backend)
    if backend.startswith("CP-SAT"):
        solver, status, solution = solve_model(model, decode, budget, 0)
        assert status == cp_model.OPTIMAL
        proxy = solver.objective_value / scale
    else:
        assert solve_milp(model, budget) == model.OPTIMAL
        solution = decode(model)
        proxy = model.Objective().Value() / scale
    actual = data.evaluate(solution)
    assert abs(proxy - actual) <= error_bound(data)
    assert oracle(data) - actual <= 2 * error_bound(data)


def test_log_exposure_envelope_bound_for_every_tiny_assignment():
    from examples.sdk.hexaly_study.ad_log_models import build, error_bound

    data = advertising()
    for choices in itertools.product(range(data.m), repeat=data.n):
        budget = Budget.seconds(1)
        model, decode, scale = build(data, budget, choices, "CP-SAT log-PWL")
        for s, ad in enumerate(choices):
            for a in range(data.m):
                model.add(model.get_bool_var_from_proto_index(s * data.m + a) == int(a == ad))
        solver, status, solution = solve_model(model, decode, budget, 0)
        assert status == cp_model.OPTIMAL
        assert solution == list(choices)
        assert abs(solver.objective_value / scale - data.evaluate(choices)) <= error_bound(data)


def test_instance_discovery_ignores_macos_metadata(tmp_path):
    from examples.sdk.hexaly_study.data import discover

    folder = tmp_path / "aircraft_landing"
    folder.mkdir()
    (folder / "airland1.txt").write_text("synthetic placeholder")
    (folder / "._airland1.txt").write_bytes(bytes([0, 255, 163]))
    (folder / ".hidden.txt").write_text("metadata")
    assert [p.name for p in discover(tmp_path)] == ["airland1.txt"]


@pytest.mark.parametrize("method", ["CP-SAT", "SCIP", "CP-SAT log-PWL", "SCIP log-PWL"])
def test_common_seed_hints_do_not_lock_advertising_decisions(method):
    from examples.sdk.hexaly_study.ad_log_models import build, error_bound

    data = advertising()
    bad_seed = [0] * data.n
    budget = Budget.seconds(2)
    assert data.evaluate(bad_seed) < oracle(data)
    if "log-PWL" in method:
        model, decode, scale = build(data, budget, bad_seed, method)
        tolerance = 2 * error_bound(data)
    elif method == "CP-SAT":
        model, decode, scale = advertising_model(data, budget, bad_seed)
        tolerance = 3 * data.n * max(data.values) / SURVIVAL_SCALE
    else:
        model, decode, scale = scip_model(data, budget, bad_seed)
        tolerance = 1e-6
    if method.startswith("CP-SAT"):
        solver, status, solution = solve_model(model, decode, budget, 0)
        assert status == cp_model.OPTIMAL
    else:
        assert solve_milp(model, budget) == model.OPTIMAL
        solution = decode(model)
    assert data.evaluate(solution) > data.evaluate(bad_seed)
    assert oracle(data) - data.evaluate(solution) <= tolerance
