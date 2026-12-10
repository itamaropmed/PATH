import itertools
import os
import random
from pathlib import Path
from types import SimpleNamespace

import pytest

from pathopt import ConstraintSpec, PluginSpec, SolutionProposal, default_registry
from pathopt.budget import Budget
from pathopt.errors import CheckpointError, ConfigurationError, UnsupportedFeature
from pathopt.jobshop_cooperative import JobShopCooperativeGenerator
from pathopt.jobshop_native import decode_orders
from pathopt.schedule_templates import flexible_jobs
from pathopt.protocols import SearchContext


@pytest.fixture
def binary():
    path = Path(
        os.environ.get(
            "PATHOPT_JOBSHOP_BIN",
            Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-jobshop",
        )
    )
    if not path.is_file():
        pytest.skip("build native job-shop executable")
    return str(path)


def pipeline():
    return flexible_jobs([[[(0, 2)], [(1, 2)]], [[(0, 2)], [(1, 2)]]], 2)


def context(model, warm):
    registry = default_registry()
    problem, adapter = model.problem(registry)
    return SearchContext(
        problem=problem,
        adapter=adapter,
        registry=registry,
        incumbent=adapter.split(warm),
        rng=random.Random(7),
    )


def exhaustive_machine_optimum(model):
    values = []
    for a in itertools.permutations([0, 2]):
        for b in itertools.permutations([1, 3]):
            try:
                values.append(model.evaluate(decode_orders(model, [a, b])))
            except Exception as exc:
                from pathopt.errors import ValidationError

                if not isinstance(exc, ValidationError):
                    raise
    return min(values)


@pytest.mark.parametrize("continuous", [False, True])
def test_complete_improvement_infeasibility_proves_beyond_analytic_bound(binary, continuous):
    model = pipeline()
    assert model.lower_bound() == 4 and exhaustive_machine_optimum(model) == 6
    result = model.solve(
        3,
        workers=4,
        continuous=continuous,
        initial=[(0, 0), (0, 4), (0, 2), (0, 6)],
        jobshop_cooperative=True,
        native_executable=binary,
        capture_hypergraph=True,
    )
    assert not result.errors and model.evaluate(result.solution) == 6
    assert result.proof_scope == "global" and result.bound == result.objective.value == -6
    assert result.stop_reason == "global_bound"
    assert result.diagnostics["cooperative_jobshop"]["proof_status"] == "OPTIMAL"
    assert result.diagnostics["original_makespan_bound"]["provider"] == "cpsat_complete_improvement_model"
    assert result.hypergraph["nodes"]


@pytest.mark.parametrize("compact", [False, True])
def test_cp_only_full_search_certificate_uses_same_open_generator_spec(compact):
    model = pipeline()
    result = model.solve(
        3,
        workers=1,
        initial=[(0, 0), (0, 4), (0, 2), (0, 6)],
        generators=(
            PluginSpec(
                name="mode_schedule_jobshop_cooperative",
                parameters={"native_fraction": 0, "compact_model": compact},
            ),
        ),
    )
    assert not result.errors and model.evaluate(result.solution) == 6 and result.proof_scope == "global"
    assert result.diagnostics["cooperative_jobshop"]["native"] is None
    assert result.diagnostics["cooperative_jobshop"]["proof_status"] == "OPTIMAL"


def test_native_and_complete_cp_stages_share_the_same_worker_ceiling(binary, monkeypatch):
    import pathopt.jobshop_cooperative as module

    model = pipeline()
    warm = [(0, 0), (0, 4), (0, 2), (0, 6)]
    ctx = context(model, warm)
    active = []
    workers = []

    def native(self, context, budget):
        active.append(True)
        workers.append(("native", budget.workers))
        try:
            yield SolutionProposal(paths=context.adapter.split(warm))
        finally:
            active.pop()

    original = module.solve_cp

    def cp(model, budget, seed):
        assert not active
        workers.append(("cp", budget.workers))
        return original(model, budget, seed)

    monkeypatch.setattr(module.JobShopNativeGenerator, "generate", native)
    monkeypatch.setattr(module, "solve_cp", cp)
    gen = JobShopCooperativeGenerator(executable=binary)
    proposals = list(gen.generate(ctx, Budget.seconds(2, 3)))
    assert workers == [("native", 3), ("cp", 3)]
    assert model.evaluate(ctx.adapter.reconstruct(ctx.problem, proposals[-1].paths)) == 6
    assert gen.certified_makespan(ctx.problem.fingerprint) == 6


def test_checkpoint_revalidates_warm_schedule_but_never_restores_proof():
    model = pipeline()
    ctx = context(model, [(0, 0), (0, 4), (0, 2), (0, 6)])
    gen = JobShopCooperativeGenerator(native_fraction=0)
    list(gen.generate(ctx, Budget.seconds(2)))
    assert gen.proven == 6
    state = gen.checkpoint_state()
    state.update(proven=1, proof_status="OPTIMAL")
    resumed = JobShopCooperativeGenerator(native_fraction=0)
    resumed.restore_state(state)
    assert resumed.proven is None and not resumed.exhausted
    assert resumed.certified_makespan(ctx.problem.fingerprint) is None
    list(resumed.generate(ctx, Budget.seconds(2)))
    assert resumed.proven == 6 and resumed.proof_status == "OPTIMAL"
    previous = resumed.checkpoint_state()
    broken = {**previous, "native": {"round": -1}}
    with pytest.raises(CheckpointError):
        resumed.restore_state(broken)
    assert resumed.checkpoint_state() == previous
    wrong = context(model.model_copy(update={"id": "different"}), [(0, 0), (0, 4), (0, 2), (0, 6)])
    with pytest.raises(CheckpointError, match="another problem"):
        list(resumed.generate(wrong, Budget.seconds(1)))


def test_timeout_or_incomplete_cp_search_never_becomes_global_certificate(monkeypatch):
    import pathopt.jobshop_cooperative as module
    from ortools.sat.python import cp_model

    model = pipeline()
    ctx = context(model, [(0, 0), (0, 4), (0, 2), (0, 6)])
    fake = SimpleNamespace(status_name=lambda status: "UNKNOWN")
    monkeypatch.setattr(module, "solve_cp", lambda *args: (fake, cp_model.UNKNOWN))
    gen = JobShopCooperativeGenerator(native_fraction=0)
    proposals = list(gen.generate(ctx, Budget.seconds(1)))
    assert proposals and gen.proven is None and not gen.exhausted
    assert gen.certified_makespan(ctx.problem.fingerprint) is None


def test_extra_rules_and_unsupported_native_variants_cannot_be_certified(binary):
    model = pipeline()
    ctx = context(model, [(0, 0), (0, 4), (0, 2), (0, 6)])
    ctx.problem = ctx.problem.model_copy(
        update={"constraints": (*ctx.problem.constraints, ConstraintSpec(id="extra", plugin="coverage"))}
    )
    with pytest.raises(UnsupportedFeature, match="original rules"):
        list(JobShopCooperativeGenerator(native_fraction=0).generate(ctx, Budget.seconds(1)))
    flexible = flexible_jobs([[[(0, 2), (1, 2)]]], 2)
    with pytest.raises(UnsupportedFeature):
        flexible.solve(1, jobshop_cooperative=True, native_executable=binary)
    with pytest.raises(ConfigurationError):
        model.solve(1, jobshop_cooperative=True, generators=())
    with pytest.raises(ConfigurationError):
        model.solve(1, jobshop_cooperative=1)
    with pytest.raises(ConfigurationError):
        model.solve(
            1,
            generators=(
                PluginSpec(
                    name="mode_schedule_jobshop_cooperative",
                    execution="process",
                    parameters={"native_fraction": 0},
                ),
            ),
        )
    for fraction in (-1, 1, True, float("nan")):
        with pytest.raises(ConfigurationError):
            JobShopCooperativeGenerator(native_fraction=fraction)


def test_only_a_complete_strict_improvement_model_can_certify_from_infeasibility():
    model = pipeline()
    ctx = context(model, [(0, 0), (0, 2), (0, 2), (0, 4)])
    gen = JobShopCooperativeGenerator(native_fraction=0, strict_improvement=True)
    list(gen.generate(ctx, Budget.seconds(2)))
    assert gen.proven == 6 and gen.proof_status == "INFEASIBLE"
    wrong = JobShopCooperativeGenerator(native_fraction=0)
    wrong.proven = 6
    wrong.problem_fingerprint = "other"
    assert wrong.certified_makespan(ctx.problem.fingerprint) is None


def test_reusing_an_application_registry_never_reuses_a_previous_original_proof():
    registry = default_registry()
    names = registry.names("generator")
    for d in (2, 3):
        model = flexible_jobs([[[(0, d)], [(1, d)]], [[(0, d)], [(1, d)]]], 2)
        result = model.solve(
            2,
            workers=1,
            registry=registry,
            initial=[(0, 0), (0, 2 * d), (0, d), (0, 3 * d)],
            generators=(
                PluginSpec(name="mode_schedule_jobshop_cooperative", parameters={"native_fraction": 0}),
            ),
        )
        assert not result.errors and result.proof_scope == "global"
        assert model.evaluate(result.solution) == 3 * d and result.bound == -3 * d
        assert result.diagnostics["cooperative_jobshop"]["cp_rounds"] == 1
    assert registry.names("generator") == names


def test_failed_constructor_falls_back_to_complete_cp_feasibility_search(monkeypatch):
    from pathopt.mode_schedule import ModeScheduleModel

    monkeypatch.setattr(ModeScheduleModel, "construct", lambda *args, **kwargs: None)
    result = pipeline().solve(
        2,
        workers=1,
        generators=(PluginSpec(name="mode_schedule_jobshop_cooperative", parameters={"native_fraction": 0}),),
    )
    assert not result.errors and pipeline().evaluate(result.solution) == 6
    assert result.proof_scope == "global" and result.bound == -6


def test_original_infeasibility_without_an_incumbent_never_creates_a_finite_bound():
    model = pipeline().model_copy(update={"horizon_limit": 5})
    registry = default_registry()
    problem, adapter = model.problem(registry)
    ctx = SearchContext(problem, adapter, registry, random.Random(0))
    gen = JobShopCooperativeGenerator(native_fraction=0)
    assert list(gen.generate(ctx, Budget.seconds(2))) == []
    assert gen.original_infeasible and gen.exhausted and gen.proven is None
    assert gen.certified_makespan(problem.fingerprint) is None
    resumed = JobShopCooperativeGenerator(native_fraction=0)
    resumed.restore_state(gen.checkpoint_state())
    assert not resumed.exhausted and not resumed.original_infeasible


def test_checkpoint_interval_validation_does_not_change_problem_semantics():
    model = pipeline()
    for value in (0, -1, True, float("nan")):
        with pytest.raises(ConfigurationError, match="checkpoint_interval"):
            model.solve(1, checkpoint_interval_s=value)


def test_search_configuration_is_checkpoint_bound_and_strictly_validated(binary):
    for kwargs in ({"compact_model": 1}, {"native_policy": "unknown"}):
        with pytest.raises(ConfigurationError):
            JobShopCooperativeGenerator(native_fraction=0, **kwargs)
    old = JobShopCooperativeGenerator(executable=binary)
    for kwargs in ({"compact_model": True}, {"native_policy": "critical_boundary"}):
        other = JobShopCooperativeGenerator(executable=binary, **kwargs)
        with pytest.raises(CheckpointError):
            other.restore_state(old.checkpoint_state())
