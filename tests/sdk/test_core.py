import threading
import time
import pytest
from pydantic import ValidationError
from pathopt import (
    ConstraintSpec,
    KPISpec,
    ObjectivePhase,
    ObjectiveSpec,
    Optimizer,
    PathBank,
    PathCandidate,
    PluginSpec,
    ProblemSpec,
    SolveConfig,
    Status,
)
from pathopt.budget import Budget
from pathopt.errors import ConfigurationError, UnsupportedFeature
from pathopt.evaluation import evaluate
from pathopt.selectors import CPSATSelector, EnumeratingSelector
from pathopt.milp import MILPSelector


def test_cp_matches_exhaustive_knapsack(knapsack, context):
    ctx = context(knapsack)
    bank = tuple(ctx.adapter.catalog(knapsack))
    cp = CPSATSelector().solve(ctx, bank, Budget.seconds(2))
    exact = EnumeratingSelector().solve(ctx, bank, Budget.seconds(2))
    assert evaluate(knapsack, cp.selected, ctx.registry).value == 9
    assert evaluate(knapsack, cp.selected, ctx.registry) == evaluate(knapsack, exact.selected, ctx.registry)
    assert cp.proof_scope == "bank"


@pytest.mark.parametrize("selector", [CPSATSelector, MILPSelector])
def test_lambda_vector_scalar_and_lexicographic(context, selector):
    with pytest.raises(ValidationError):
        ObjectiveSpec(kpis=(KPISpec(id="a"), KPISpec(id="b")), weights=2)
    with pytest.raises(ValidationError):
        ObjectiveSpec(kpis=(KPISpec(id="a"),), weights={"a": float("nan")})
    paths = [PathCandidate(partition="p", metrics={"gain": g, "cost": c}) for g, c in [(10, 100), (9, 0)]]
    # Distinct decisions must have distinct signatures; raw scores alone never identify a path.
    paths = [p.model_copy(update={"payload": {"option": i}}) for i, p in enumerate(paths)]
    p = ProblemSpec(
        id="lex",
        family="lex",
        partitions=("p",),
        objective=ObjectiveSpec(
            kpis=(KPISpec(id="gain"), KPISpec(id="cost", role="penalty")),
            phases=(ObjectivePhase(id="fulfil", weights={"gain": 1}),),
            weights={"cost": 1},
            constant=7,
        ),
        data={"candidates": [x.model_dump() for x in paths]},
    )
    ctx = context(p)
    r = selector().solve(ctx, tuple(paths), Budget.seconds(2))
    report = evaluate(p, r.selected, ctx.registry)
    assert report.raw == {"gain": 10, "cost": 100}
    assert report.value == -93 and report.phase_values == (10, -100)
    assert r.phase_optimal == (True, True)


def test_bank_dedup_eviction_and_protection(knapsack, context):
    ctx = context(knapsack)
    options = list(ctx.adapter.catalog(knapsack))
    bank = PathBank(knapsack.partitions, 4, 2)
    for p in options[::2]:
        bank.admit(p, lambda p: True, lambda p: p.metrics["value"])
    bank.protect(options[::2])
    for p in options:
        bank.admit(p, lambda p: True, lambda p: p.metrics["value"])
    assert bank.active <= 4
    assert set(p.partition for p in bank.candidates) == set(knapsack.partitions)
    assert {p.id for p in options[::2]} <= {p.id for p in bank.candidates}
    assert bank.counts["duplicate"] >= 3
    borrowed = bank.candidates[0]
    borrowed.metrics["value"] = 999
    assert all(p.metrics["value"] != 999 for p in bank.candidates)
    with pytest.raises(ConfigurationError):
        PathBank(knapsack.partitions, 2)


@pytest.mark.parametrize("generator", ["cpsat_lns", "ga", "sa"])
def test_generators_end_to_end(generator, knapsack):
    r = Optimizer().solve(
        knapsack, SolveConfig(time_limit_s=0.7, alpha=6, seed=5, generators=(PluginSpec(name=generator),))
    )
    assert r.status == Status.FEASIBLE, r.errors
    assert r.objective.raw["value"] == 9
    assert len(r.selected) == 3


def test_nonadditive_pair_and_soft_constraint(context):
    paths = [
        PathCandidate(
            partition=k, tasks=(k,) if v else (), usage={"r": v}, metrics={"value": 3 * v}, payload={"v": v}
        )
        for k in ["a", "b"]
        for v in (0, 1)
    ]
    p = ProblemSpec(
        id="global",
        family="global",
        partitions=("a", "b"),
        objective=ObjectiveSpec(
            kpis=(
                KPISpec(id="value"),
                KPISpec(
                    id="pair",
                    scope="global",
                    plugin="pair",
                    role="penalty",
                    parameters={"left": ["a"], "right": ["b"], "value": 10},
                ),
                KPISpec(id="overflow", scope="global", role="penalty"),
            ),
            weights={"value": 1, "pair": 1, "overflow": 2},
        ),
        constraints=(
            ConstraintSpec(
                id="softcap",
                plugin="capacity",
                kind="soft",
                metric="overflow",
                parameters={"key": "r", "capacity": 1},
            ),
        ),
        data={"candidates": [x.model_dump() for x in paths]},
    )
    ctx = context(p)
    for selector in [CPSATSelector(), EnumeratingSelector(), MILPSelector()]:
        r = selector.solve(ctx, tuple(paths), Budget.seconds(2))
        report = evaluate(p, r.selected, ctx.registry)
        assert report.value == 3 and report.raw["pair"] == 0


@pytest.mark.parametrize("selector", [CPSATSelector, MILPSelector])
def test_conditional_groups_charge_shared_leader_once(context, selector):
    paths = []
    for k in ["a", "b", "c"]:
        paths.append(PathCandidate(partition=k, payload={"v": 0}, metrics={"gain": 0}))
        paths.append(
            PathCandidate(
                partition=k,
                tasks=(k,),
                payload={"v": 1},
                usage={"group": 1} if k != "c" else {"leader": 1},
                metrics={"gain": 5 if k != "c" else 3},
            )
        )
    p = ProblemSpec(
        id="group",
        family="group",
        partitions=("a", "b", "c"),
        objective=ObjectiveSpec(kpis=(KPISpec(id="gain"),)),
        constraints=(
            ConstraintSpec(
                id="group", plugin="activation", parameters={"key": "group", "minimum": 2, "maximum": 3}
            ),
            ConstraintSpec(
                id="leader",
                plugin="capacity",
                parameters={"key": "leader", "capacity": 1, "activations": [{"key": "group", "amount": 1}]},
            ),
        ),
        data={"candidates": [p.model_dump() for p in paths]},
    )
    ctx = context(p)
    r = selector().solve(ctx, tuple(paths), Budget.seconds(2))
    assert evaluate(p, r.selected, ctx.registry).value == 10


def test_infeasible_bank_is_not_global_infeasibility(knapsack):
    data = knapsack.model_dump()
    data["data"]["candidates"] = [p for p in data["data"]["candidates"] if p["payload"]["take"]]
    p = ProblemSpec.model_validate(data)
    r = Optimizer().solve(p, SolveConfig(time_limit_s=0.5, alpha=3))
    assert r.status == Status.INFEASIBLE_RESTRICTED_BANK and r.proof_scope == "none"


def test_cancel_and_tiny_budget(knapsack):
    event = threading.Event()
    event.set()
    r = Optimizer().solve(knapsack, SolveConfig(time_limit_s=0.1, alpha=6), cancel=event)
    assert r.status == Status.CANCELLED and not r.selected
    start = time.monotonic()
    r = Optimizer().solve(knapsack, SolveConfig(time_limit_s=0.001, alpha=6))
    assert time.monotonic() - start < 0.5


def test_unknown_plugins_and_unencodable_objective_fail(context, registry):
    class NumericOnly:
        def evaluate(self, p, s, params):
            return 0

    registry.register("metric", "numeric", NumericOnly())
    p = ProblemSpec(
        id="x",
        family="x",
        partitions=("a",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="x", scope="global", plugin="numeric"),)),
        data={"candidates": [{"partition": "a"}]},
    )
    with pytest.raises(UnsupportedFeature):
        CPSATSelector().validate_capabilities(p, registry)
    assert (
        EnumeratingSelector()
        .solve(context(p), tuple(context(p).adapter.catalog(p)), Budget.seconds(1))
        .selected
    )


def test_backend_encoding_mismatch_cannot_claim_optimal(context, registry):
    class Wrong:
        def evaluate(self, p, s, params):
            return 10

        def encode(self, c, params):
            return 0

    registry.register("metric", "wrong", Wrong())
    p = ProblemSpec(
        id="bad-encoding",
        family="bad",
        partitions=("p",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="x", scope="global", plugin="wrong"),)),
        data={"candidates": [{"partition": "p", "payload": {"v": 1}}]},
    )
    from pathopt.errors import ValidationError as SDKValidationError

    with pytest.raises(SDKValidationError, match="encoding disagrees"):
        CPSATSelector().solve(context(p), tuple(context(p).adapter.catalog(p)), Budget.seconds(1))


def test_lexicographic_bank_eviction_respects_first_phase():
    bank = PathBank(["p"], 1)
    high = PathCandidate(partition="p", payload={"choice": 1})
    cheap = PathCandidate(partition="p", payload={"choice": 2})
    bank.admit(high, lambda p: True, lambda p: (10, -100))
    bank.admit(cheap, lambda p: True, lambda p: (9, 0))
    assert bank.candidates[0].id == high.id


def test_reporting_only_numeric_kpi_needs_no_solver_encoding(context, registry):
    class ReportOnly:
        def evaluate(self, p, selected, params):
            return len(selected) * 17

    registry.register("metric", "report_only", ReportOnly())
    p = ProblemSpec(
        id="report",
        family="report",
        partitions=("p",),
        objective=ObjectiveSpec(
            kpis=(
                KPISpec(id="gain"),
                KPISpec(id="diagnostic", scope="global", role="report", plugin="report_only"),
            )
        ),
        data={"candidates": [{"partition": "p", "metrics": {"gain": 1}}]},
    )
    ctx = context(p)
    r = CPSATSelector().solve(ctx, tuple(ctx.adapter.catalog(p)), Budget.seconds(1))
    assert evaluate(p, r.selected, registry).raw["diagnostic"] == 17
