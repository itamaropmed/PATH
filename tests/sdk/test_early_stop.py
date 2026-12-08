import itertools
import os
import threading
import time
from pathlib import Path

import pytest

from pathopt import (
    Activity,
    ExecutionMode,
    KPISpec,
    ModeScheduleModel,
    ModeTask,
    ObjectivePhase,
    ObjectiveSpec,
    Optimizer,
    PathCandidate,
    PluginSpec,
    ProblemSpec,
    ProjectModel,
    SolutionProposal,
    SolveConfig,
    Status,
    default_registry,
)
from pathopt.errors import ConfigurationError
from pathopt.selectors import EnumeratingSelector


class Proposals:
    cooperative = True
    stateless = True

    def __init__(self, marker):
        self.marker = marker

    def generate(self, ctx, budget):
        try:
            for path in ctx.adapter.catalog(ctx.problem):
                yield SolutionProposal(paths=(path,))
        finally:
            Path(self.marker).write_text("closed")


def setup(tmp_path, *, scheduler="checkpointed", objective=None):
    paths = [
        PathCandidate(partition="p", metrics={"gain": g, "cost": c}, payload={"x": g})
        for g, c in [(5, 4), (9, 0)]
    ]
    problem = ProblemSpec(
        id="targets",
        family="test",
        partitions=("p",),
        objective=objective or ObjectiveSpec(kpis=(KPISpec(id="gain"),)),
        data={"candidates": [p.model_dump() for p in paths]},
    )
    registry = default_registry()
    registry.register("generator", "proposals", Proposals)
    config = SolveConfig(
        time_limit_s=2,
        workers=4 if scheduler == "asynchronous" else 1,
        alpha=2,
        checkpoint_interval_s=0.2,
        scheduler=scheduler,
        generators=(PluginSpec(name="proposals", parameters={"marker": str(tmp_path / "closed")}),),
        selector=PluginSpec(name="enumerate"),
    )
    return problem, registry, config


@pytest.mark.parametrize("scheduler", ["checkpointed", "asynchronous"])
def test_normal_target_closes_generator_and_never_manufactures_global_proof(tmp_path, scheduler):
    problem, registry, config = setup(tmp_path, scheduler=scheduler)
    progress = []

    def target(elapsed, paths, report):
        assert elapsed >= 0 and report.raw["gain"] == 5
        # Callback inputs are owned copies; mutations cannot rewrite retained decisions/KPIs.
        paths[0].payload["x"] = 999
        report.raw["gain"] = 999
        return True

    result = Optimizer(registry).solve(
        problem, config, stop_when=target, on_progress=progress.append, full_budget=True
    )
    assert not result.errors and result.status == Status.FEASIBLE
    assert result.objective.raw == {"gain": 5} and result.selected[0].payload == {"x": 5}
    assert result.stop_reason == "target_reached" and result.proof_scope == "none"
    assert result.bound is None and result.phase_optimal == ()
    assert progress and progress[-1].selector_status == "TARGET_REACHED"
    assert (tmp_path / "closed").read_text() == "closed"


def test_user_target_preserves_lexicographic_phases_and_objective_constant(tmp_path):
    objective = ObjectiveSpec(
        kpis=(KPISpec(id="gain"), KPISpec(id="cost", role="penalty")),
        phases=(ObjectivePhase(id="gain_first", weights={"gain": 1}),),
        weights={"cost": 1},
        constant=7,
    )
    problem, registry, config = setup(tmp_path, objective=objective)
    result = Optimizer(registry).solve(problem, config, stop_when=lambda *args: True)
    assert result.objective.raw == {"gain": 5, "cost": 4}
    assert result.objective.value == 3 and result.objective.phase_values == (5, -4)
    assert result.objective.constant == 7 and result.proof_scope == "none"


@pytest.mark.parametrize("value", [1, None, "yes"])
def test_invalid_predicate_return_preserves_valid_incumbent_without_proof(tmp_path, value):
    problem, registry, config = setup(tmp_path)
    result = Optimizer(registry).solve(problem, config, stop_when=lambda *args: value)
    assert result.errors and "boolean" in result.errors[0]
    assert result.selected and result.objective.value == 5
    assert result.status == Status.ERROR and result.proof_scope == "none"
    assert (tmp_path / "closed").exists()


def test_cancellation_precedes_normal_target_and_does_not_leave_proof(tmp_path):
    problem, registry, config = setup(tmp_path)
    cancel = threading.Event()

    def target(*_):
        cancel.set()
        return True

    result = Optimizer(registry).solve(problem, config, cancel=cancel, stop_when=target)
    assert result.status == Status.CANCELLED and result.stop_reason == "cancelled"
    assert result.selected and result.proof_scope == "none" and result.bound is None
    with pytest.raises(ConfigurationError, match="callable"):
        Optimizer(registry).solve(problem, config, stop_when=True)


def test_resume_can_stop_on_validated_checkpoint_incumbent_before_new_generation(tmp_path):
    problem, registry, config = setup(tmp_path)
    config = config.model_copy(update={"checkpoint_path": str(tmp_path / "checkpoint.json")})
    optimizer = Optimizer(registry)
    first = optimizer.solve(problem, config, stop_when=lambda *args: True)
    assert first.selected and Path(config.checkpoint_path).is_file()
    (tmp_path / "closed").unlink()
    second = optimizer.solve(
        problem, config, resume_from=config.checkpoint_path, stop_when=lambda *args: True
    )
    assert second.selected == first.selected and second.stop_reason == "target_reached"
    assert not (tmp_path / "closed").exists() and second.proof_scope == "none"


class MarkerSelector(EnumeratingSelector):
    def __init__(self, marker):
        self.marker = marker

    def solve(self, ctx, bank, budget, warm_start=()):
        Path(self.marker).write_text(str(os.getpid()))
        while not budget.expired:
            time.sleep(0.01)
        budget.check()


class WaitForMaster(Proposals):
    def __init__(self, marker, master):
        super().__init__(marker)
        self.master = master

    def generate(self, ctx, budget):
        try:
            paths = list(ctx.adapter.catalog(ctx.problem))
            yield SolutionProposal(paths=(paths[0],))
            while not Path(self.master).exists() and not budget.expired:
                time.sleep(0.01)
            if not Path(self.master).exists():
                raise RuntimeError("master did not start")
            yield SolutionProposal(paths=(paths[1],))
        finally:
            Path(self.marker).write_text("closed")


@pytest.mark.skipif(os.name != "posix", reason="PID cleanup checks require POSIX")
def test_target_reaps_inflight_async_master_before_return(tmp_path):
    problem, registry, config = setup(tmp_path, scheduler="asynchronous")
    registry.register("generator", "wait", WaitForMaster)
    registry.register("selector", "marked", MarkerSelector)
    marker = str(tmp_path / "master")
    config = config.model_copy(
        update={
            "time_limit_s": 6,
            "checkpoint_interval_s": 3,
            "generators": (
                PluginSpec(name="wait", parameters={"marker": str(tmp_path / "closed"), "master": marker}),
            ),
            "selector": PluginSpec(name="marked", parameters={"marker": marker}),
        }
    )
    result = Optimizer(registry).solve(problem, config, stop_when=lambda _, p, r: r.value >= 9)
    assert not result.errors and result.objective.value == 9 and result.stop_reason == "target_reached"
    assert result.diagnostics["scheduler"]["cancelled_on_shutdown"] == 1
    pid = int(Path(marker).read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_multimode_bound_never_exceeds_exhaustive_feasible_original_optimum():
    model = ModeScheduleModel(
        tasks=(
            ModeTask(
                id="a",
                modes=(
                    ExecutionMode(duration=1, demands={"r": 1}, consumption={"b": 2}),
                    ExecutionMode(duration=3, demands={}, consumption={}),
                ),
            ),
            ModeTask(
                id="b",
                release=1,
                latest_end=5,
                modes=(
                    ExecutionMode(duration=2, demands={"r": 1}, consumption={"b": 1}),
                    ExecutionMode(duration=1, demands={"r": 2}, consumption={"b": 3}),
                ),
            ),
        ),
        capacities={"r": 2},
        budgets={"b": 3},
        precedence=(("a", "b"),),
        horizon_limit=6,
    )
    values = []
    for modes in itertools.product(range(2), repeat=2):
        for starts in itertools.product(range(7), repeat=2):
            try:
                values.append(model.evaluate(list(zip(modes, starts))))
            except ValueError:
                pass
    assert values and model.lower_bound() <= min(values)
    result = model.solve(1, workers=1)
    assert not result.errors and model.evaluate(result.solution) == min(values)
    if result.proof_scope == "global":
        assert model.evaluate(result.solution) == model.lower_bound()


@pytest.mark.parametrize("project", [False, True])
def test_bound_attainment_is_global_but_does_not_change_objective_sign(project):
    if project:
        model = ProjectModel(
            activities=(Activity(id="a", duration=3, demands={"r": 1}),), capacities={"r": 1}
        )
        result = model.solve(3, workers=1, capture_hypergraph=True)
    else:
        model = ModeScheduleModel(tasks=(ModeTask(id="a", release=2, modes=(ExecutionMode(duration=3),)),))
        result = model.solve(3, workers=1, initial=[(0, 2)], generators=(), capture_hypergraph=True)
    optimum = 3 if project else 5
    assert not result.errors and result.proof_scope == "global"
    assert result.stop_reason == "global_bound" and result.objective.raw["makespan"] == optimum
    assert result.objective.value == result.bound == -optimum and result.phase_optimal == (True,)
    assert result.hypergraph["nodes"] and not result.hypergraph["solve_completed_for_revision"]
    assert result.diagnostics["global_proof_time_s"] == result.elapsed_s


def test_mode_bound_certificate_owns_original_data_despite_caller_mutation():
    model = ModeScheduleModel(
        tasks=(ModeTask(id="a", modes=(ExecutionMode(duration=2, demands={"r": 1}),)),), capacities={"r": 1}
    )

    def mutate_caller(*_):
        model.capacities["r"] = 0

    result = model.solve(2, workers=1, initial=[(0, 0)], generators=(), on_incumbent=mutate_caller)
    assert not result.errors and result.proof_scope == "global" and result.objective.raw["makespan"] == 2
    assert result.solution == [(0, 0)] or result.solution == [[0, 0]]


def test_deadline_during_stop_callback_is_not_a_normal_target(tmp_path):
    problem, registry, config = setup(tmp_path)
    config = config.model_copy(update={"time_limit_s": 0.2})
    called = []

    def late(*args):
        called.append(True)
        time.sleep(0.25)
        return True

    result = Optimizer(registry).solve(problem, config, stop_when=late)
    assert called and result.selected and result.status == Status.FEASIBLE
    assert result.stop_reason == "deadline" and result.proof_scope == "none"
    assert (tmp_path / "closed").exists()


def test_explicit_full_budget_mode_keeps_exploring_after_bound_is_attained():
    calls = []

    class Probe:
        cooperative = True
        stateless = True

        def generate(self, ctx, budget):
            calls.append(1)
            return iter(())

    registry = default_registry()
    registry.register("generator", "probe", Probe)
    model = ModeScheduleModel(tasks=(ModeTask(id="a", modes=(ExecutionMode(duration=1),)),))
    result = model.solve(
        0.15,
        workers=1,
        initial=[(0, 0)],
        registry=registry,
        generators=(PluginSpec(name="probe"),),
        stop_when_proven=False,
    )
    assert calls and result.stop_reason != "global_bound"
    assert result.proof_scope == "global" and result.objective.value == result.bound == -1
    with pytest.raises(ConfigurationError, match="boolean"):
        model.solve(1, stop_when_proven=1)


class ExpiredSliceProposal:
    cooperative = True
    stateless = True
    exhausted = True

    def generate(self, ctx, budget):
        path = next(iter(ctx.adapter.catalog(ctx.problem)))
        budget.deadline = 0  # Deterministic slice expiry; the parent budget remains live.
        yield SolutionProposal(paths=(path,))


class ExpiredBufferedCatalog:
    cooperative = True
    stateless = True
    exhausted = True

    def generate(self, ctx, budget):
        paths = list(ctx.adapter.catalog(ctx.problem))
        budget.deadline = 0
        return paths


def test_already_produced_proposal_is_not_lost_at_slice_boundary(tmp_path):
    problem, registry, config = setup(tmp_path)
    registry.register("generator", "expired_proposal", ExpiredSliceProposal)
    config = config.model_copy(update={"generators": (PluginSpec(name="expired_proposal"),)})
    result = Optimizer(registry).solve(problem, config, stop_when=lambda *args: True)
    assert not result.errors and result.selected and result.objective.value == 5
    assert result.stop_reason == "target_reached" and result.proof_scope == "none"


def test_all_already_buffered_partitions_are_admitted_after_slice_expiry(knapsack, registry):
    registry.register("generator", "expired_buffer", ExpiredBufferedCatalog)
    result = Optimizer(registry).solve(
        knapsack,
        SolveConfig(
            time_limit_s=2,
            workers=1,
            alpha=6,
            generators=(PluginSpec(name="expired_buffer"),),
            selector=PluginSpec(name="enumerate"),
        ),
    )
    assert not result.errors and len(result.selected) == 3 and result.objective.value == 9
    assert result.bank_counts["active"] == 6 and result.proof_scope == "bank"
    assert result.stop_reason == "generator_exhausted"


def test_fast_seed_returns_unused_generation_allowance_in_the_same_checkpoint(tmp_path, monkeypatch):
    import time

    clock = [1000.0]
    observed = []
    problem, registry, config = setup(tmp_path)

    class Seed:
        cooperative = True
        exhausted = True

        def generate(self, ctx, budget):
            observed.append(("seed", budget.remaining))
            clock[0] += 2.0
            yield SolutionProposal(paths=(next(iter(ctx.adapter.catalog(ctx.problem))),))

    class Probe:
        cooperative = True
        exhausted = True

        def generate(self, ctx, budget):
            observed.append(("probe", budget.remaining))
            return iter(())

    registry.register("generator", "fast_seed", Seed)
    registry.register("generator", "remaining_probe", Probe)
    config = config.model_copy(
        update={
            "time_limit_s": 100,
            "checkpoint_interval_s": 20,
            "selection_fraction": 0.25,
            "generators": (PluginSpec(name="fast_seed"), PluginSpec(name="remaining_probe")),
        }
    )
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    result = Optimizer(registry).solve(problem, config)
    assert not result.errors and result.selected and result.stop_reason == "generator_exhausted"
    assert observed == [("seed", 7.5), ("probe", 13.0)]
