import copy

import pytest

from pathopt import (
    AdapterFunctions,
    CalibrationConfig,
    DataContract,
    DecompositionSpec,
    FieldMap,
    Optimizer,
    PluginSpec,
    Reference,
    SolveConfig,
    TableMap,
    explore,
    register_generator_function,
    run_for,
    suggest_generators,
)
from pathopt.budget import Budget
from pathopt.errors import ConfigurationError, UnsupportedFeature
from pathopt.search import PortfolioGenerator, TabuGenerator
from pathopt.templates import build


def contract(patient_column):
    return DataContract(
        tables={
            "patients": TableMap(source="people", fields={"id": FieldMap(source=patient_column)}),
            "requests": TableMap(
                source="care",
                key=("id",),
                fields={
                    "id": FieldMap(source="request_id"),
                    "patient": FieldMap(source=patient_column),
                    "day": FieldMap(source="day", kind="integer"),
                    "duration": FieldMap(source="minutes", kind="integer"),
                },
                references={"patient": Reference(table="patients")},
            ),
        }
    )


@pytest.mark.parametrize("client_column", ["patient_id", "PatientNumber"])
def test_two_clients_reuse_contract_and_decomposition(client_column):
    raw = {
        "people": [{client_column: "p1"}],
        "care": [
            {"request_id": "a", client_column: "p1", "day": "0", "minutes": 45},
            {"request_id": "b", client_column: "p1", "day": "1", "minutes": 30},
        ],
    }
    before = copy.deepcopy(raw)
    data = contract(client_column).map(raw).require_valid()
    assert len(DecompositionSpec(keys=("patient", "day")).partition(data["requests"])) == 2
    assert len(DecompositionSpec(keys=("patient",)).partition(data["requests"])) == 1
    assert raw == before


@pytest.mark.parametrize(
    "change,code",
    [
        ("extra", "unknown_column"),
        ("reference", "missing_reference"),
        ("duplicate", "duplicate_key"),
        ("fraction", "invalid_value"),
        ("missing", "invalid_value"),
    ],
)
def test_bad_input_is_reported_without_values(change, code):
    raw = {
        "people": [{"patient_id": "PRIVATE-ID"}],
        "care": [{"request_id": "a", "patient_id": "PRIVATE-ID", "day": 0, "minutes": 45}],
    }
    row = raw["care"][0]
    if change == "extra":
        row["not_mapped"] = "PRIVATE-VALUE"
    if change == "reference":
        row["patient_id"] = "MISSING-PRIVATE-ID"
    if change == "duplicate":
        raw["care"].append(dict(row))
    if change == "fraction":
        row["minutes"] = 1.5
    if change == "missing":
        del row["minutes"]
    result = contract("patient_id").map(raw)
    assert code in {i.code for i in result.issues}
    assert "PRIVATE" not in str(result.issues)
    with pytest.raises(ConfigurationError, match="input contract failed"):
        result.require_valid()


def test_partition_keys_do_not_collide():
    rows = [{"p": "a@1", "d": 2}, {"p": "a", "d": "1@2"}]
    assert len(DecompositionSpec(keys=("p", "d")).partition(rows)) == 2


def test_function_based_adapter_and_generator(knapsack, registry):
    native = registry.get("adapter", "finite")
    funcs = AdapterFunctions(
        validate_problem=native.validate_problem,
        validate_candidate=native.validate_candidate,
        validate_solution=native.validate_solution,
        reconstruct=native.reconstruct,
        random_candidate=native.random_candidate,
        mutate=native.mutate,
        repair=native.repair,
    )
    registry.register("adapter", "client", funcs)
    register_generator_function(
        registry,
        "client_paths",
        lambda ctx, budget: native.catalog(ctx.problem),
        cooperative=True,
        stateless=True,
    )
    p = knapsack.model_copy(update={"adapter": "client"})
    result = Optimizer(registry).solve(
        p, SolveConfig(time_limit_s=0.5, alpha=6, generators=(PluginSpec(name="client_paths"),))
    )
    assert not result.errors and result.objective.raw["value"] == 9
    assert "tabu" in suggest_generators(funcs) and "ga" not in suggest_generators(funcs)
    with pytest.raises(UnsupportedFeature, match="crossover"):
        funcs.require("crossover")


@pytest.mark.parametrize("method", ["tabu", "random_restart", "portfolio", "milp"])
def test_added_searches_are_feasible_and_checkpointable(method, knapsack, registry, tmp_path):
    parameters = {"batch_size": 32} if method != "portfolio" else {}
    config = SolveConfig(
        time_limit_s=0.35,
        checkpoint_interval_s=0.05,
        alpha=6,
        checkpoint_path=str(tmp_path / "bank.json"),
        generators=(PluginSpec(name=method, parameters=parameters),),
    )
    result = run_for(knapsack, 0.35, config=config, optimizer=Optimizer(registry))
    assert result.selected and not result.errors, result.errors
    assert result.objective.raw["value"] == 9
    resumed = Optimizer(registry).solve(knapsack, config, resume_from=config.checkpoint_path)
    assert resumed.selected and not resumed.errors, resumed.errors


def test_tabu_state_roundtrip_and_budget(knapsack, context):
    ctx = context(knapsack)
    g = TabuGenerator(tenure=3, neighbors=2, batch_size=8)
    assert list(g.generate(ctx, Budget.seconds(0.1)))
    state = g.checkpoint_state()
    restored = TabuGenerator(tenure=3, neighbors=2, batch_size=8)
    restored.restore_state(state)
    assert restored.checkpoint_state() == state
    assert not list(restored.generate(ctx, Budget.seconds(0)))


def test_portfolio_tries_each_strategy_and_bounds_history(knapsack, context):
    ctx = context(knapsack)
    g = PortfolioGenerator(
        strategies=[
            {"name": "random_restart", "parameters": {"batch_size": 4}},
            {"name": "tabu", "parameters": {"batch_size": 2}},
        ],
        recent_limit=3,
    )
    for _ in range(4):
        list(g.generate(ctx, Budget.seconds(0.1)))
    assert all(n > 0 for n in g.trials) and len(g.recent) <= 3
    state = g.checkpoint_state()
    restored = PortfolioGenerator(
        strategies=[
            {"name": "random_restart", "parameters": {"batch_size": 4}},
            {"name": "tabu", "parameters": {"batch_size": 2}},
        ],
        recent_limit=3,
    )
    restored.restore_state(state)
    list(restored.generate(ctx, Budget.seconds(0.1)))
    assert sum(restored.trials) == sum(g.trials) + 1


def test_explore_does_not_manufacture_plateau(knapsack):
    result = explore(
        knapsack, config=SolveConfig(alpha=6), exploration=CalibrationConfig(time_limit_s=0.3, checkpoints=6)
    )
    assert result.status == "inconclusive" and result.profile is None


@pytest.mark.parametrize(
    "name,data",
    [
        (
            "knapsack",
            {
                "capacity": 5,
                "items": [{"id": "a", "weight": 2, "value": 4}, {"id": "b", "weight": 3, "value": 5}],
            },
        ),
        (
            "assignment",
            {
                "jobs": [{"id": "a", "costs": {"r": 2}}, {"id": "b", "costs": {"r": 3}}],
                "agents": [{"id": "r", "capacity": 2}],
            },
        ),
        (
            "scheduling",
            {
                "horizon": 4,
                "resources": [{"id": "r"}],
                "tasks": [{"id": "a", "duration": 2, "value": 4}, {"id": "b", "duration": 2, "value": 5}],
            },
        ),
    ],
)
def test_scip_milp_matches_exhaustive_oracle(name, data):
    p = build(name, data)
    config = SolveConfig(time_limit_s=1, alpha=100, checkpoint_interval_s=0.5)
    exact = Optimizer().solve(p, config.model_copy(update={"selector": PluginSpec(name="enumerate")}))
    milp = Optimizer().solve(p, config.model_copy(update={"selector": PluginSpec(name="milp")}))
    assert milp.selected and not milp.errors, milp.errors
    assert milp.objective.phase_values == exact.objective.phase_values
    assert milp.proof_scope == "bank"


@pytest.mark.parametrize("method", ["cpsat_lns", "ga", "sa", "tabu", "random_restart", "milp"])
def test_generation_covers_missing_partitions_before_adding_alternatives(method, knapsack, context, registry):
    from dataclasses import replace
    from pathopt import PathBank

    ctx = context(knapsack)
    bank = PathBank(knapsack.partitions, 6)
    generator = registry.create("generator", PluginSpec(name=method, parameters={"batch_size": 1}))
    for _ in knapsack.partitions:
        ctx = replace(ctx, bank=bank.candidates)
        for p in generator.generate(ctx, Budget.seconds(0.2)):
            bank.admit(p, lambda p: True, ctx.rank)
    assert {p.partition for p in bank.candidates} == set(knapsack.partitions)


def test_milp_unknown_encoding_fails_clearly(context, registry):
    from pathopt import KPISpec, ObjectiveSpec, PathCandidate, ProblemSpec
    from pathopt.milp import MILPSelector

    class NumericalOnly:
        def evaluate(self, problem, selected, params):
            return 1

    registry.register("metric", "no_milp", NumericalOnly())
    p = ProblemSpec(
        id="no_milp",
        family="test",
        partitions=("p",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="global", scope="global", plugin="no_milp"),)),
        data={"candidates": [PathCandidate(partition="p").model_dump()]},
    )
    with pytest.raises(UnsupportedFeature, match="encode_milp"):
        MILPSelector().validate_capabilities(p, registry)


def test_milp_rejects_incorrect_global_encoding(context, registry):
    from pathopt import KPISpec, ObjectiveSpec, PathCandidate, ProblemSpec
    from pathopt.errors import ValidationError
    from pathopt.milp import MILPSelector

    class Wrong:
        def evaluate(self, problem, selected, params):
            return 2

        def encode_milp(self, compilation, params):
            return 0

    registry.register("metric", "wrong_milp", Wrong())
    p = ProblemSpec(
        id="wrong",
        family="test",
        partitions=("p",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="global", scope="global", plugin="wrong_milp"),)),
        data={"candidates": [PathCandidate(partition="p").model_dump()]},
    )
    ctx = context(p)
    with pytest.raises(ValidationError, match="encoding disagrees"):
        MILPSelector().solve(ctx, tuple(ctx.adapter.catalog(p)), Budget.seconds(0.5))


def test_mapping_decomposition_and_policy_are_profile_compatibility_inputs(knapsack):
    from pathopt import CalibrationProfile
    from pathopt.calibration import search_fingerprint
    from pathopt.errors import ProfileMismatch

    mapping = contract("patient_id")
    daily = DecompositionSpec(keys=("patient", "day"))
    p = mapping.bind(knapsack, daily, policy_version="site-policy-1")
    config = SolveConfig()
    profile = CalibrationProfile(
        family=p.family,
        semantics=p.semantics,
        search_fingerprint=search_fingerprint(config),
        paths_per_partition=2,
    )
    profile.check(p, config)
    for other in [
        mapping.bind(knapsack, DecompositionSpec(keys=("patient",)), policy_version="site-policy-1"),
        mapping.bind(knapsack, daily, policy_version="site-policy-2"),
        contract("PatientNumber").bind(knapsack, daily, policy_version="site-policy-1"),
    ]:
        with pytest.raises(ProfileMismatch, match="decomposition changed"):
            profile.check(other, config)


def test_function_adapter_replans_when_refresh_hook_is_absent(knapsack, registry, tmp_path):
    native = registry.get("adapter", "finite")
    funcs = AdapterFunctions(
        validate_problem=native.validate_problem,
        validate_candidate=native.validate_candidate,
        validate_solution=native.validate_solution,
        reconstruct=native.reconstruct,
    )
    registry.register("adapter", "client", funcs)
    register_generator_function(
        registry,
        "client_paths",
        lambda ctx, budget: native.catalog(ctx.problem),
        cooperative=True,
        stateless=True,
    )
    config = SolveConfig(
        time_limit_s=0.4,
        alpha=6,
        checkpoint_path=str(tmp_path / "bank.json"),
        generators=(PluginSpec(name="client_paths"),),
    )
    p = knapsack.model_copy(update={"adapter": "client"})
    first = Optimizer(registry).solve(p, config)
    assert first.selected and not first.errors
    updated = p.model_copy(update={"id": "new-input"})
    result = Optimizer(registry).solve(updated, config, resume_from=config.checkpoint_path, replan=True)
    assert result.selected and not result.errors
