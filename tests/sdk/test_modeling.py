import itertools
from fractions import Fraction

import pytest
from ortools.sat.python import cp_model

from pathopt import Model, PluginSpec, SolutionProposal, default_registry
from pathopt.errors import ConfigurationError, UnsupportedFeature
from pathopt.modeling import check_schedule, compile_model, evaluate_node


def oracle(model):
    data = model._data()
    feasible = []
    for point in itertools.product(*(range(v["lower"], v["upper"] + 1) for v in data["variables"])):
        if check_schedule(data, point):
            feasible.append((evaluate_node(data["objective"], point), point))
    return (max(feasible) if data["sense"] == 1 else min(feasible)) if feasible else None


def test_integer_declarations_hard_constraints_and_weighted_objective():
    m = Model("production")
    x = m.int_var(0, 5, name="x")
    y = m.int_var(0, 5, name="y")
    m.constraint(x + y <= 6)
    m.constraint(x >= 1)
    m.maximize(3 * x + 2 * y)
    result = m.solve(seconds=0.5)
    assert not result.errors and result.objective == oracle(m)[0] == 17
    assert result.value(x) == 5 and result.value(y) == 1
    assert result.raw.proof_scope != "global"


def test_exact_fractional_coefficients_and_negative_minimization():
    m = Model()
    x = m.int_var(-2, 3, name="x")
    y = m.int_var(0, 3, name="y")
    m.constraint(Fraction(1, 2) * x + 0.25 * y <= 1.25)
    m.minimize(-1.5 * x + 0.25 * abs(y - 2) + 7)
    result = m.solve(seconds=0.5)
    assert result.objective == float(oracle(m)[0]) and not result.errors
    assert result.value(0.25 * y) == result.value(y) / 4


def test_soft_constraints_are_explicitly_priced_and_not_hard_rules():
    m = Model()
    x = m.int_var(0, 5, name="x")
    late = m.soft_constraint(x <= 2, name="overtime")
    m.maximize(4 * x - 2 * late)
    r = m.solve(seconds=0.5)
    assert r.value(x) == 5 and r.value(late) == 3 and r.objective == 14
    assert not m._data()["rules"]


def test_fixed_intervals_cumulative_and_precedence_match_exhaustive():
    m = Model()
    prepare = m.interval(name="prepare", duration=2, horizon=9)
    inspect = m.interval(name="inspect", duration=3, horizon=9)
    assemble = m.interval(name="assemble", duration=4, horizon=9)
    m.constraint(prepare.end <= assemble.start)
    m.constraint(inspect.end <= assemble.start)
    m.cumulative([prepare, inspect, assemble], [1, 1, 2], 2)
    m.minimize(m.max([prepare.end, inspect.end, assemble.end]))
    r = m.solve(seconds=0.5)
    assert not r.errors and r.objective == oracle(m)[0] == 7
    assert r.value(assemble.start) == 3


def test_joint_cumulative_capacity_is_not_only_pairwise():
    m = Model()
    tasks = [m.interval(name=str(i), duration=2, horizon=6) for i in range(3)]
    m.cumulative(tasks, [1, 1, 1], 2)
    m.minimize(m.max([t.end for t in tasks]))
    r = m.solve(seconds=0.5)
    assert r.objective == 4 and not r.errors
    assert not check_schedule(m._data(), [0, 0, 0])


def test_all_different_strict_comparisons_and_max_abs():
    m = Model()
    a = m.int_var(0, 3, name="a")
    b = m.int_var(0, 3, name="b")
    m.all_different([a, b])
    m.constraint(a < b)
    m.minimize(m.max([abs(a - 2), abs(b - 2)]))
    r = m.solve(seconds=0.5)
    assert not r.errors and r.objective == float(oracle(m)[0]) == 1


def test_master_preserves_correlations_inside_user_defined_path_blocks():
    m = Model()
    x = m.int_var(0, 1, name="x")
    y = m.int_var(0, 1, name="y")
    m.path_block("whole", [x, y])
    m.maximize(x + y)
    reg = default_registry()
    problem, adapter = m.problem(reg)
    bank = (adapter.split([0, 1])[0], adapter.split([1, 0])[0])
    compiler = compile_model(adapter.data, bank)
    solver = cp_model.CpSolver()
    assert solver.solve(compiler.model) == cp_model.OPTIMAL
    assert sum(solver.value(v) for v in compiler.variables) == 1
    with pytest.raises(ConfigurationError):
        m.path_block("overlap", [x])


def test_algebraic_adapter_rejects_forged_payload_and_metrics():
    m = Model()
    x = m.int_var(0, 3, name="x")
    m.minimize(x)
    problem, adapter = m.problem(default_registry())
    path = adapter.split([1])[0]
    assert not adapter.validate_candidate(problem, path)
    assert adapter.validate_candidate(problem, path.model_copy(update={"metrics": {"bonus": 100}}))
    assert adapter.validate_candidate(problem, path.model_copy(update={"payload": {"values": [True]}}))


def test_unsupported_rules_and_cross_model_expressions_fail_explicitly():
    m = Model()
    x = m.int_var(0, 2, name="x")
    other = Model()
    y = other.int_var(0, 2, name="y")
    with pytest.raises(ConfigurationError):
        m.constraint(x <= y)
    with pytest.raises(UnsupportedFeature):
        m.minimize(x * x)
    with pytest.raises(ConfigurationError):
        bool(x <= 1)
    with pytest.raises(ConfigurationError):
        m.constraint(True)
    with pytest.raises(ConfigurationError):
        m.int_var(0, 1, name="x")
    with pytest.raises(ConfigurationError):
        m.int_var(0.1, 1, name="fractional")
    with pytest.raises(UnsupportedFeature):
        m.soft_constraint(x != 1, name="neq")


def test_backend_precision_and_numeric_limits_fail_before_search():
    m = Model()
    x = m.int_var(0, 2**55, name="x")
    m.maximize(x)
    with pytest.raises(ConfigurationError, match="magnitude"):
        m.solve(seconds=1)
    m = Model()
    x = m.int_var(0, 2, name="x")
    with pytest.raises(ConfigurationError):
        m.maximize(0.0000001 * x)
    with pytest.raises(ConfigurationError):
        m.maximize(float("nan") * x)


def test_custom_generator_registration_needs_no_sdk_edits():
    m = Model()
    x = m.int_var(0, 3, name="x")
    y = m.int_var(0, 3, name="y")
    m.constraint(x + y <= 3)
    m.maximize(x + 2 * y)

    def custom(ctx, budget):
        yield SolutionProposal(paths=ctx.adapter.split([0, 3]))

    m.register_generator("mine", custom, cooperative=True, stateless=True)
    r = m.solve(seconds=0.2, generators=["mine"])
    assert r.objective == 6 and not r.errors


@pytest.mark.parametrize("method", ["ga", "sa", "tabu"])
def test_user_can_choose_existing_search_algorithms(method):
    m = Model()
    x = m.int_var(0, 2, name="x")
    y = m.int_var(0, 2, name="y")
    m.constraint(x + y <= 2)
    m.maximize(x + 2 * y)
    r = m.solve(seconds=0.5, generators=[method], seed=7)
    assert not r.errors and r.values
    assert check_schedule(m._data(), [r.value(x), r.value(y)])


def test_infeasible_model_does_not_return_unvalidated_assignments():
    m = Model()
    x = m.int_var(0, 1, name="x")
    m.constraint(x > 2)
    m.maximize(x)
    r = m.solve(seconds=0.1)
    assert not r.values and r.objective is None and not r.errors
    with pytest.raises(ConfigurationError, match="no feasible"):
        r.value(x)


def test_old_result_cannot_evaluate_later_decisions():
    m = Model()
    x = m.int_var(0, 1, name="x")
    m.maximize(x)
    r = m.solve(seconds=0.1)
    later = m.int_var(0, 1, name="later")
    with pytest.raises(ConfigurationError):
        r.value(later)


def test_model_checkpoint_resume_and_cancellation(tmp_path):
    import threading

    m = Model()
    x = m.int_var(0, 3, name="x")
    m.maximize(x)
    checkpoint = str(tmp_path / "model.json")
    first = m.solve(seconds=0.2, checkpoint_path=checkpoint)
    second = m.solve(seconds=0.2, resume_from=checkpoint)
    assert first.value(x) == second.value(x) == 3 and not second.errors
    signal = threading.Event()
    signal.set()
    cancelled = m.solve(seconds=1, cancel=signal)
    assert str(cancelled.status) == "CANCELLED" and not cancelled.values


def test_normal_python_sum_builds_a_shallow_large_expression():
    m = Model()
    variables = [m.int_var(0, 1, name=str(i)) for i in range(1100)]
    expression = sum(variables)
    m.maximize(expression)
    assert len(expression._node["args"]) == 1101
    compiler = compile_model(m._data())
    assert len(compiler.variables) == 1100


def test_explicit_parallel_generator_settings_end_to_end():
    m = Model()
    x = m.int_var(0, 3, name="x")
    y = m.int_var(0, 3, name="y")
    m.constraint(x + y <= 3)
    m.maximize(x + 2 * y)
    result = m.solve(
        seconds=6,
        workers=2,
        parallel=True,
        generators=[
            PluginSpec(name="cpsat_lns", parameters={"relax_fraction": 0.5}),
            PluginSpec(name="ga", parameters={"population_size": 4, "batch_size": 8}),
        ],
    )
    assert not result.errors and result.objective == 6


def test_invalid_model_preflight_does_not_partially_mutate_the_registry():
    m = Model()
    x = m.int_var(0, 2**55, name="x")
    m.maximize(x)
    registry = default_registry()
    before = {
        kind: registry.names(kind) for kind in ["adapter", "generator", "selector", "metric", "constraint"]
    }
    with pytest.raises(ConfigurationError):
        m.problem(registry)
    assert before == {kind: registry.names(kind) for kind in before}


def test_unknown_ir_version_and_float_assignment_fail_clearly():
    m = Model()
    x = m.int_var(0, 2, name="x")
    m.maximize(x)
    problem, adapter = m.problem(default_registry())
    data = m._data()
    data["ir_version"] = "future"
    with pytest.raises(UnsupportedFeature):
        compile_model(data)
    with pytest.raises(ConfigurationError):
        adapter.split([1.9])


def test_registered_custom_function_can_generate_in_a_spawned_process():
    m = Model()
    x = m.int_var(0, 2, name="x")
    m.maximize(x)

    def custom(ctx, budget):
        yield SolutionProposal(paths=ctx.adapter.split([2]))

    m.register_generator("external", custom, stateless=True)
    result = m.solve(seconds=3, generators=["external"], checkpoint_interval_s=2)
    assert result.objective == 2 and not result.errors


def test_generator_keeps_solution_when_solver_uses_its_inner_time_budget(monkeypatch):
    import random
    import time

    from pathopt.budget import Budget
    from pathopt.modeling import ModelCPGenerator
    from pathopt.protocols import SearchContext

    m = Model()
    x = m.int_var(0, 3, name="x")
    m.maximize(x)
    registry = default_registry()
    problem, adapter = m.problem(registry)
    original = cp_model.CpSolver.solve

    def solver_using_whole_budget(solver, *args, **kwargs):
        began = time.monotonic()
        allowed = solver.parameters.max_time_in_seconds
        status = original(solver, *args, **kwargs)
        time.sleep(max(0, allowed - (time.monotonic() - began) + 0.01))
        return status

    monkeypatch.setattr(cp_model.CpSolver, "solve", solver_using_whole_budget)
    ctx = SearchContext(problem, adapter, registry, random.Random(7))
    proposals = list(ModelCPGenerator().generate(ctx, Budget.seconds(0.5)))
    assert proposals
    assert adapter.reconstruct(problem, proposals[-1].paths) == [3]


def test_mutating_generator_cannot_rewrite_original_rules_or_reported_incumbent():
    m = Model()
    x = m.int_var(0, 2, name="x")
    m.constraint(x <= 1)
    m.maximize(x)

    def custom(ctx, budget):
        if ctx.incumbent:
            ctx.adapter.data["rules"] = []
            ctx.adapter.data["objective"] = {"op": "constant", "numerator": 999, "denominator": 1}
            yield SolutionProposal(paths=ctx.adapter.split([2]))
        else:
            yield SolutionProposal(paths=ctx.adapter.split([1]))

    m.register_generator("mutating", custom, cooperative=True, stateless=True)
    result = m.solve(seconds=0.5, generators=["mutating"])
    assert result.value(x) == 1 and result.objective == 1 and result.errors
