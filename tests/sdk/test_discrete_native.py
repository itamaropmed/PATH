import itertools
import json
from pathlib import Path
import subprocess
import time

import pytest
from ortools.sat.python import cp_model

from pathopt import Model, FacilityLocation, CarSequencing, SocialGolfer
from pathopt.budget import Budget
from pathopt.errors import ConfigurationError
from pathopt.modeling import compile_model, evaluate_node
from pathopt.hypergraph import expression_dependencies
from pathopt.discrete_native import NativeDiscreteGenerator


@pytest.fixture
def discrete_binary():
    p = Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-discrete"
    if not p.is_file():
        pytest.skip("build optional native discrete binary")
    return str(p)


def request(instance, solution, workers=2, seed=1, ms=30):
    return dict(
        schema_version=1,
        instance=dict(instance.model_dump(mode="json"), family=instance.family),
        solution=solution if instance.family == "social" else [solution],
        workers=workers,
        seed=seed,
        time_limit_ms=ms,
        move_limit=100000,
    )


@pytest.mark.parametrize("operation", ["eq", "ne", "lt", "le", "gt", "ge"])
def test_indicator_compilation_matches_fractional_truth_table(operation):
    m = Model(cp_presolve=False)
    x = m.int_var(-2, 2, name="x")
    y = m.int_var(-1, 1, name="y")
    relation = {
        "eq": lambda: x / 2 == y,
        "ne": lambda: x / 2 != y,
        "lt": lambda: x / 2 < y,
        "le": lambda: x / 2 <= y,
        "gt": lambda: x / 2 > y,
        "ge": lambda: x / 2 >= y,
    }[operation]()
    value = m.indicator(relation)
    m.maximize(value)
    assert expression_dependencies(value._node) == {0, 1}
    for a, b in itertools.product(range(-2, 3), range(-1, 2)):
        actual = {
            "eq": a / 2 == b,
            "ne": a / 2 != b,
            "lt": a / 2 < b,
            "le": a / 2 <= b,
            "gt": a / 2 > b,
            "ge": a / 2 >= b,
        }[operation]
        assert evaluate_node(value._node, [a, b]) == int(actual)
        compiled = compile_model(m._data())
        compiled.model.add(compiled.variables[0] == a)
        compiled.model.add(compiled.variables[1] == b)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        assert solver.solve(compiled.model) == cp_model.OPTIMAL
        assert solver.value(compiled.objective.expression) == int(actual)
    with pytest.raises(ConfigurationError):
        m.indicator(True)
    other = Model()
    z = other.int_var(0, 1, name="z")
    with pytest.raises(ConfigurationError):
        m.indicator(z == 1)


def test_stop_callback_is_validated_and_does_not_manufacture_global_proof():
    m = Model()
    x = m.int_var(3, 3, name="x")
    m.minimize(x)
    result = m.solve(seconds=1, stop_when=lambda elapsed, values, obj: obj == 3)
    assert result.raw.stop_reason == "target_reached" and result.objective == 3
    assert result.raw.proof_scope != "global"
    bad = m.solve(seconds=0.3, stop_when=lambda *args: "yes")
    assert bad.errors and bad.raw.proof_scope != "global"
    with pytest.raises(ConfigurationError):
        m.solve(stop_when=1)


def test_positive_original_bounds_allow_validated_early_exit():
    instance = CarSequencing(counts=(3,), options=((1,),), limits=(0,), windows=(2,))
    assert instance.lower_bound() == 4
    result = instance.solve(2, generation="algebraic")
    assert result.objective == 4 and result.proof_scope == "global"
    assert result.raw.bound == result.raw.objective.value == -4
    assert result.raw.stop_reason == "target_reached"

    def fail(*args):
        raise ValueError("consumer failure")

    failed = instance.solve(0.5, generation="algebraic", on_incumbent=fail)
    assert failed.errors and failed.proof_scope != "global"


@pytest.mark.parametrize(
    "instance",
    [
        FacilityLocation(distance=((2, 1, 7), (8, 3, 2), (6, 2, 4)), p=1),
        CarSequencing(counts=(2, 2), options=((0,), (1,)), limits=(1,), windows=(2,)),
        SocialGolfer(groups=2, group_size=2, weeks=2),
    ],
)
def test_native_protocol_matches_independent_original_score_and_warm_bound(instance, discrete_binary):
    warm = instance.initial()
    raw = subprocess.run(
        [discrete_binary],
        input=json.dumps(request(instance, warm)),
        text=True,
        capture_output=True,
        check=True,
    )
    result = json.loads(raw.stdout)
    solution = result["solution"] if instance.family == "social" else result["solution"][0]
    assert result["objective"] == instance.evaluate(solution) <= instance.evaluate(warm)
    assert result["proof_scope"] == "none" and result["workers"] == 2
    if instance.family == "flp":
        assert result["objective"] == min(instance.evaluate([i]) for i in range(len(instance.distance)))
    else:
        assert result["objective"] == 0


def test_zero_time_and_invalid_requests_are_safe(discrete_binary):
    instance = FacilityLocation(distance=((0, 3), (3, 0)), p=1)
    wire = request(instance, [0], ms=0)
    out = subprocess.run(
        [discrete_binary], input=json.dumps(wire), capture_output=True, text=True, check=True
    )
    assert json.loads(out.stdout)["solution"] == [[0]]
    for corrupt in [
        dict(wire, workers=0),
        dict(wire, solution=[[0, 0]]),
        dict(wire, unexpected=True),
        dict(wire, schema_version=True),
    ]:
        p = subprocess.run([discrete_binary], input=json.dumps(corrupt), capture_output=True, text=True)
        assert p.returncode != 0


def test_native_checkpoint_binds_binary_instance_and_slice(discrete_binary):
    instance = FacilityLocation(distance=((0, 3), (3, 0)), p=1)
    built = instance.build()
    generator = NativeDiscreteGenerator(instance, built, [0], discrete_binary)
    state = generator.checkpoint_state()
    generator.restore_state(state)
    for corrupt in [
        dict(state, binary="wrong"),
        dict(state, calls=True),
        dict(state, slice_s=1),
        dict(state, best_native_objective=-1),
    ]:
        with pytest.raises(ConfigurationError):
            generator.restore_state(corrupt)
    assert generator.checkpoint_state() == state


def test_native_outputs_are_validated_and_cannot_claim_proof(monkeypatch, discrete_binary):
    import pathopt.discrete_native as module

    instance = FacilityLocation(distance=((0, 3), (3, 0)), p=1)
    response = dict(
        schema_version=1,
        solution=[[0]],
        objective=3,
        workers=1,
        moves=0,
        restarts=0,
        tie_updates=0,
        elapsed_ms=0,
        proof_scope="global",
    )
    monkeypatch.setattr(module, "json_request", lambda *args: response)
    result = instance.solve(0.5, generation="native", executable=discrete_binary)
    assert result.errors and result.objective == 3 and result.proof_scope != "global"
    response["proof_scope"] = "none"
    response["objective"] = 0
    result = instance.solve(0.5, generation="native", executable=discrete_binary)
    assert result.errors and result.proof_scope != "global"


def test_native_sdk_uses_bank_and_preserves_original_validation(discrete_binary):
    instance = SocialGolfer(groups=2, group_size=2, weeks=2)
    result = instance.solve(1, workers=2, generation="native", executable=discrete_binary)
    assert not result.errors and result.solution and instance.evaluate(result.solution) == 0
    assert result.raw.selected and result.proof_scope == "global"
    assert result.raw.diagnostics["native_discrete"]["calls"] >= 1
    assert result.raw.diagnostics["native_discrete"]["best_native_objective"] == 0


def test_compact_social_representation_expands_supported_geometry():
    instance = SocialGolfer(groups=20, group_size=4, weeks=10)
    built = instance.build()
    data = built.model._data()
    assert len(data["variables"]) == 800
    assert "indicator" in json.dumps(data)


def test_strengthened_pmedian_assignment_baseline_matches_tiny_oracle():
    from examples.sdk.hexaly_study.discrete_campaign import Trace, solve_cpsat

    instance = FacilityLocation(distance=((0, 4, 2), (3, 0, 5), (2, 6, 0)), p=2)
    started = time.monotonic()
    trace = Trace(instance, started)
    status, proof = solve_cpsat(instance, Budget.seconds(1), instance.initial(), trace, 0)
    target = min(
        instance.evaluate(list(s)) for size in (1, 2) for s in itertools.combinations(range(3), size)
    )
    assert trace.best == target and status == "OPTIMAL" and proof == "global"


@pytest.mark.parametrize("window", range(1, 7))
def test_native_car_overlapping_full_and_boundary_windows_match_original(window, discrete_binary):
    instance = CarSequencing(counts=(2, 2, 2), options=((0,), (1,), (1,)), limits=(1,), windows=(window,))
    warm = instance.initial()
    out = subprocess.run(
        [discrete_binary],
        input=json.dumps(request(instance, warm, ms=20)),
        text=True,
        capture_output=True,
        check=True,
    )
    result = json.loads(out.stdout)
    assert instance.evaluate(result["solution"][0]) == result["objective"] <= instance.evaluate(warm)


def test_adaptive_slices_preserve_budget_and_checkpoint_policy(discrete_binary):
    i = CarSequencing(counts=(2, 2), options=((0,), (1,)), limits=(1,), windows=(2,))
    adaptive = NativeDiscreteGenerator(i, i.build(), i.initial(), discrete_binary)
    fixed = NativeDiscreteGenerator(i, i.build(), i.initial(), discrete_binary, slice_s=0.15)
    assert adaptive.slice_milliseconds(0.8) == 150
    adaptive.calls = 2
    assert adaptive.slice_milliseconds(0.8) == 520
    assert adaptive.slice_milliseconds(4) == 1000
    assert fixed.slice_milliseconds(0.8) == 150
    assert fixed.slice_milliseconds(0.1) == 65
    state = adaptive.checkpoint_state()
    adaptive.restore_state(state)
    missing = dict(state)
    missing.pop("slice_s")
    for invalid in [missing, dict(state, schema_version=True), dict(state, slice_s=0.15)]:
        with pytest.raises(ConfigurationError):
            adaptive.restore_state(invalid)
    with pytest.raises(ConfigurationError):
        fixed.restore_state(state)
    assert adaptive.diagnostics["slice_policy"] == "budget_fraction"
