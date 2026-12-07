import itertools
import os
import random

import pytest
from ortools.sat.python import cp_model

from examples.sdk.hexaly_study.rcpsp import load_patterson
from pathopt import (
    Activity,
    KPISpec,
    ObjectiveSpec,
    ParallelGenerator,
    PathCandidate,
    ProblemSpec,
    ProjectModel,
    SearchContext,
    SolutionProposal,
    default_registry,
)
from pathopt.budget import Budget
from pathopt.project import project_cp_model, serial_schedule
from pathopt.search import PortfolioGenerator


def tiny():
    return ProjectModel(
        activities=(
            Activity(id="a", duration=2, demands={"r": 1}),
            Activity(id="b", duration=2, demands={"r": 1}),
            Activity(id="c", duration=1, demands={"r": 2}),
        ),
        capacities={"r": 2},
        precedence=(("a", "c"), ("b", "c")),
    )


def test_project_cp_and_default_seed_match_exhaustive_oracle():
    project = tiny()
    values = []
    for starts in itertools.product(range(6), repeat=3):
        try:
            values.append(project.evaluate(starts))
        except ValueError:
            pass
    seed = serial_schedule(project)
    model, starts, _ = project_cp_model(project, Budget.seconds(2), seed)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    assert solver.solve(model) == cp_model.OPTIMAL
    assert project.evaluate([solver.value(t) for t in starts]) == min(values) == 3
    assert project.evaluate(seed) == 3
    with pytest.raises(ValueError):
        project.evaluate([0, 0, 1])


def test_resource_capacity_is_not_replaced_by_pairwise_conflicts():
    p = ProjectModel(
        activities=tuple(Activity(id=str(i), duration=2, demands={"r": 1}) for i in range(3)),
        capacities={"r": 2},
    )
    assert p.evaluate([0, 0, 2]) == 4
    with pytest.raises(ValueError):
        p.evaluate([0, 0, 0])
    # End/start events at the same instant do not consume capacity twice.
    assert p.evaluate([0, 2, 4]) == 6


@pytest.mark.parametrize(
    "change",
    [
        {"precedence": (("a", "b"), ("b", "a"))},
        {"capacities": {"r": 0}},
        {"activities": (Activity(id="a", duration=1, demands={"unknown": 1}),)},
    ],
)
def test_invalid_project_rules_fail_before_search(change):
    data = tiny().model_dump()
    data.update(change)
    with pytest.raises(ValueError):
        ProjectModel.model_validate(data)


def test_patterson_reader_handles_wrapped_rows_and_rejects_trailing_tokens(tmp_path):
    f = tmp_path / "tiny.rcp"
    f.write_text("3 1\n2\n0 0 2\n 2 3\n2 1 0\n3 1 0\n")
    p = load_patterson(f)
    assert len(p.activities) == 3 and p.evaluate([0, 0, 0]) == 3
    f.write_text(f.read_text() + " 99")
    with pytest.raises(ValueError):
        load_patterson(f)


def test_zero_duration_dummy_activities():
    p = ProjectModel(
        activities=(Activity(id="s", duration=0), Activity(id="t", duration=0)),
        capacities={},
        precedence=(("s", "t"),),
    )
    seed = serial_schedule(p)
    assert seed == [0, 0] and p.evaluate(seed) == 0
    model, _, _ = project_cp_model(p, Budget.seconds(1), seed)
    assert cp_model.CpSolver().solve(model) == cp_model.OPTIMAL


class BudgetReporter:
    stateless = True

    def generate(self, ctx, budget):
        yield PathCandidate(
            partition="a",
            metrics={"g": 1},
            payload={"workers": budget.workers, "pid": os.getpid(), "random": ctx.rng.random()},
        )


def context():
    registry = default_registry()
    registry.register("generator", "budget_report", BudgetReporter)
    problem = ProblemSpec(
        id="test",
        family="test",
        partitions=("a",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="g"),)),
        data={"candidates": [PathCandidate(partition="a", metrics={"g": 1}).model_dump()]},
    )
    return SearchContext(problem, registry.get("adapter", "finite"), registry, random.Random(4))


def test_parallel_worker_budget_isolation_and_resumable_random_state():
    ctx = context()
    specs = [{"name": "budget_report"}] * 2
    generator = ParallelGenerator(specs)
    paths = list(generator.generate(ctx, Budget.seconds(6, 5)))
    assert len(paths) == 2
    assert sum(p.payload["workers"] for p in paths) == 5
    assert all(p.payload["pid"] != os.getpid() for p in paths)
    state = generator.checkpoint_state()
    resumed = ParallelGenerator(specs)
    resumed.restore_state(state)
    a = list(generator.generate(ctx, Budget.seconds(6, 5)))
    b = list(resumed.generate(context(), Budget.seconds(6, 5)))
    assert sorted(p.payload["random"] for p in a) == sorted(p.payload["random"] for p in b)


def test_parallel_single_worker_rotates_children():
    generator = ParallelGenerator([{"name": "budget_report"}] * 2)
    paths = list(generator.generate(context(), Budget.seconds(4, 1)))
    assert len(paths) == 1 and paths[0].payload["workers"] == 1 and generator.cursor == 1


def test_portfolio_accepts_coordinated_proposals():
    ctx = context()

    class Complete:
        cooperative = True
        stateless = True

        def generate(self, ctx, budget):
            yield SolutionProposal(paths=(PathCandidate(partition="a", metrics={"g": 1}),))

    ctx.registry.register("generator", "complete_test", Complete)
    result = list(PortfolioGenerator([{"name": "complete_test"}]).generate(ctx, Budget.seconds(1)))
    assert len(result) == 1 and isinstance(result[0], SolutionProposal)


def test_project_default_parallel_search_returns_independently_validated_solution():
    p = tiny()
    result = p.solve(8, workers=2, seed=3)
    assert result.selected and not result.errors
    times = {path.partition: path.payload["start"] for path in result.selected}
    assert p.evaluate([times[a.id] for a in p.activities]) == 3


def test_parallel_weighted_allocation_preserves_total_cpu_budget():
    generator = ParallelGenerator([{"name": "budget_report"}] * 2, worker_weights=[1, 7])
    paths = list(generator.generate(context(), Budget.seconds(5, 8)))
    assert sorted(p.payload["workers"] for p in paths) == [1, 7]


def test_parallel_does_not_spawn_when_startup_budget_is_insufficient():
    generator = ParallelGenerator([{"name": "budget_report"}])
    assert list(generator.generate(context(), Budget.seconds(0.01))) == []
    assert generator.children is None


def test_bidirectional_justification_preserves_precedence_capacity_and_score():
    from pathopt.project import justify_schedule

    for seed in range(10):
        p = tiny()
        rng = random.Random(seed)
        schedule = serial_schedule(p, [rng.random() for _ in p.activities])
        improved = justify_schedule(p, schedule, Budget.seconds(1))
        assert p.evaluate(improved) <= p.evaluate(schedule)


class FailingGenerator:
    stateless = True

    def generate(self, ctx, budget):
        raise ValueError("intentional worker failure")
        yield


@pytest.mark.parametrize("policy", ["error", "continue"])
def test_parallel_worker_failure_is_reported_without_discarding_successful_siblings(policy):
    ctx = context()
    ctx.registry.register("generator", "failing_test", FailingGenerator)
    stream = ParallelGenerator(
        [{"name": "budget_report"}, {"name": "failing_test"}], timeout_policy=policy
    ).generate(ctx, Budget.seconds(5, 2))
    successes = []
    with pytest.raises(RuntimeError, match="intentional worker failure"):
        successes.extend(stream)
    assert len(successes) == 1


def test_project_selector_rejects_unencoded_objective_extensions():
    from pathopt.errors import UnsupportedFeature
    from pathopt.project import ProjectSelector

    registry = default_registry()
    problem, _ = tiny().problem(registry)
    changed = problem.model_copy(update={"objective": ObjectiveSpec(kpis=(KPISpec(id="other"),))})
    with pytest.raises(UnsupportedFeature):
        ProjectSelector().validate_capabilities(changed, registry)


def test_short_project_budget_uses_inline_seed_generation():
    result = tiny().solve(0.5, workers=1)
    assert result.selected and not result.errors


def test_report_does_not_hide_target_misses_or_claim_bank_proofs_are_global():
    from examples.sdk.hexaly_study.report_rcpsp import summarize

    rows = [
        {
            "instance": "x",
            "method": "PATH",
            "objective": 10,
            "errors": [],
            "trace": [{"seconds": 1, "objective": 10}],
            "proof_scope": "bank",
            "proof_time_s": 1,
        },
        {
            "instance": "x",
            "method": "PATH",
            "objective": 12,
            "errors": [],
            "trace": [{"seconds": 2, "objective": 12}],
            "proof_scope": "bank",
            "proof_time_s": 2,
        },
    ]
    result = summarize(rows)[0]
    assert result["target_hits"] == 1 and result["median_target_seconds_all_trials"] is None
    assert result["median_target_seconds_successes_only"] == 1 and result["global_proofs"] == 0


def test_restoring_parallel_children_does_not_advance_the_master_rng():
    ctx = context()
    specs = [{"name": "budget_report"}]
    generator = ParallelGenerator(specs)
    list(generator.generate(ctx, Budget.seconds(4, 1)))
    saved = generator.checkpoint_state()
    replay = context()
    replay.rng.setstate(ctx.rng.getstate())
    before = replay.rng.getstate()
    restored = ParallelGenerator(specs)
    restored.restore_state(saved)
    list(restored.generate(replay, Budget.seconds(4, 1)))
    assert replay.rng.getstate() == before


def test_project_rejects_resource_arithmetic_that_would_overflow_native_backends():
    with pytest.raises(ValueError, match="integer range"):
        ProjectModel(activities=(Activity(id="a", duration=2),), capacities={"r": 2**63})


class ExpiringGenerator:
    stateless = True

    def generate(self, ctx, budget):
        from pathopt.errors import BudgetExpired

        raise BudgetExpired("allocated slice finished")
        yield


class CatalogueGenerator:
    stateless = True

    def generate(self, ctx, budget):
        yield from ctx.adapter.catalog(ctx.problem)


def test_parallel_deadline_can_continue_with_visible_diagnostics_and_a_valid_incumbent(knapsack, registry):
    from pathopt import Optimizer, PluginSpec, SolveConfig, Status

    registry.register("generator", "catalogue_test", CatalogueGenerator)
    registry.register("generator", "expiry_test", ExpiringGenerator)
    result = Optimizer(registry).solve(
        knapsack,
        SolveConfig(
            time_limit_s=4,
            checkpoint_interval_s=3,
            alpha=6,
            workers=2,
            generators=(
                PluginSpec(
                    name="parallel",
                    parameters={
                        "strategies": [{"name": "catalogue_test"}, {"name": "expiry_test"}],
                        "timeout_policy": "continue",
                    },
                ),
            ),
        ),
    )
    assert result.status == Status.FEASIBLE and result.selected and not result.errors
    assert result.diagnostics["0"]["worker_timeouts"] >= 1
    assert result.objective.raw["value"] == 9


def test_parallel_strict_deadline_policy_reports_a_failure():
    ctx = context()
    ctx.registry.register("generator", "expiry_test", ExpiringGenerator)
    generator = ParallelGenerator([{"name": "expiry_test"}])
    with pytest.raises(RuntimeError, match="slice"):
        list(generator.generate(ctx, Budget.seconds(3, 1)))
    assert generator.diagnostics["worker_timeouts"] == 1


def test_report_excludes_late_scores_and_keeps_errors_and_missing_observations():
    from examples.sdk.hexaly_study.report_rcpsp import summarize

    rows = [
        dict(
            instance="x",
            method="PATH",
            objective=1,
            errors=[],
            budget_s=5,
            elapsed_s=6,
            trace=[dict(seconds=1, objective=10), dict(seconds=6, objective=1)],
            proof_scope="global",
            proof_time_s=6,
        ),
        dict(
            instance="x",
            method="CP-SAT",
            objective=3,
            errors=[],
            budget_s=5,
            elapsed_s=7,
            trace=[dict(seconds=7, objective=3)],
            proof_scope="none",
        ),
        dict(
            instance="x",
            method="Hexaly",
            objective=2,
            errors=["failure"],
            budget_s=5,
            trace=[dict(seconds=1, objective=2)],
            proof_scope="none",
        ),
    ]
    result = {r["method"]: r for r in summarize(rows)}
    assert result["PATH"]["median_objective"] == 10
    assert result["PATH"]["best_observed_target"] == 10
    assert result["PATH"]["global_proofs"] == 0
    assert result["PATH"]["max_overrun_s"] == 1
    assert result["CP-SAT"]["missing_at_budget"] == 1
    assert result["Hexaly"]["errors"] == 1 and result["Hexaly"]["target_hits"] == 0


def test_original_project_bounds_are_not_restricted_bank_bounds(tmp_path):
    from pathopt.project import read_patterson

    p = tmp_path / "tiny.rcp"
    p.write_text("3 1\n2\n2 1 1 3\n2 1 1 3\n1 2 0\n")
    model = read_patterson(p)
    assert model.lower_bound() == 3 and model.evaluate([0, 0, 2]) == 3
    # No precedence: renewable-resource work alone supplies the stronger bound.
    work = ProjectModel(
        activities=(
            Activity(id="a", duration=3, demands={"r": 2}),
            Activity(id="b", duration=3, demands={"r": 2}),
        ),
        capacities={"r": 2},
    )
    assert work.lower_bound() == 6
    for text in ("3 1", "1 0 1 1 2", "1 0 1 1 1", "1 0 1 0 99"):
        p.write_text(text)
        with pytest.raises(ValueError):
            read_patterson(p)


def test_project_setup_is_charged_to_public_budget(monkeypatch):
    import pathopt.project as module
    from pathopt.errors import BudgetExpired

    ticks = iter([1.0, 3.0])
    monkeypatch.setattr(module, "monotonic", lambda: next(ticks))
    with pytest.raises(BudgetExpired, match="setup"):
        tiny().solve(seconds=1)
